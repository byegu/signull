"""서버 1세션 보정(S15P31B104-240): 학습·게이트·저장소·엔진 교체·롤백·HTTP.

합성 데이터: 자리 4 × 센서 4, 자리·센서별 RSSI 평균이 뚜렷한 가우시안. 토큰은 시험용 고정 hex.
"""
from __future__ import annotations

import json
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from fakes import CaptureSink, FakeDetector, FakeSource, FakeTracker, StaticCtx  # noqa: E402

from glasspipe.app import Components, Engine, _default_locator, make_http_server  # noqa: E402
from glasspipe.calibrate import CalibrationStore, CalParams, CalRow, StoreError, Trial, train_fpmap  # noqa: E402
from glasspipe.calibrate.manager import CalibrationManager, CalibrationRequestError  # noqa: E402
from glasspipe.config import GlasspipeConfig  # noqa: E402
from glasspipe.contract import ClockSource, ConfigError, DataKind, Observation, RoomContext  # noqa: E402
from glasspipe.locate import fit_hmm  # noqa: E402
from glasspipe.locate.build import build_doc  # noqa: E402

T0 = 1_790_000_000_000
SENS = ["OBS-B01", "OBS-B02", "OBS-B04", "OBS-B05"]
SEATS = ["P1", "P2", "P3", "P4"]
MU = {"P1": [-55, -70, -75, -80], "P2": [-70, -55, -80, -75], "P3": [-75, -80, -55, -70], "P4": [-80, -75, -70, -55]}
GLASS, GLASS2, OTHER = "a1a1a1a1a1a1a1a1", "a2a2a2a2a2a2a2a2", "b0b0b0b0b0b0b0b0"
TOKEN = "calib-test-token-0123456789"


def make_session(n_per_seat=5, dur_s=30, gap_s=5, seed=1, skip_sensor=None, t0=T0):
    """(대상 관측 CalRow, 시행) — 시행마다 0.5 s 간격으로 무작위 센서 1개 관측."""
    rnd = random.Random(seed)
    rows, trials, t = [], [], t0
    order = [s for _ in range(n_per_seat) for s in SEATS]
    for i, seat in enumerate(order):
        trials.append(Trial(f"t{i:02d}", seat, t, t + dur_s * 1000))
        for k in range(dur_s * 2):
            j = rnd.randrange(4)
            if SENS[j] == skip_sensor:
                continue
            rows.append(CalRow(t + k * 500 + rnd.randrange(400), SENS[j], MU[seat][j] + rnd.gauss(0, 3)))
        t += (dur_s + gap_s) * 1000
    return rows, trials


def test_train_matches_build_doc_and_passes_gates():
    rows, trials = make_session()
    res = train_fpmap(rows, trials, seats=SEATS, sensors=SENS, seat_map={}, fpmap_id="cal-x", room_id="21",
                      layout_version=3, created_at="2026-11-20T00:00:00Z")
    assert res.passed, res.gates
    assert res.holdout["acc"] >= 0.9 and res.holdout["n"] == 20
    # 같은 코드 경로: 같은 샘플을 build_doc(= build_fpmap)에 넣은 결과와 mu·sigma 가 같다
    si, ki = {s: i for i, s in enumerate(SEATS)}, {s: i for i, s in enumerate(SENS)}
    samples = []
    for tr in sorted(trials, key=lambda x: x.t0_ms):
        for r in sorted(rows, key=lambda r: (r.t_ms, ki[r.receiver_id], r.rssi)):
            if tr.t0_ms <= r.t_ms < tr.t0_ms + 30_000:
                samples.append((si[tr.seat], ki[r.receiver_id], r.rssi))
    mu, sig, n = fit_hmm(samples, 4, 4)
    assert res.doc["mu"] == mu.tolist() and res.doc["sigma"] == sig.tolist() and res.doc["basis"]["n_obs"] == n
    assert res.doc["hmm"]["threshold"] == 0.95 and res.doc["hmm"]["tau_s"] == 30.0
    ref = build_doc(fpmap_id="cal-x", room_id="21", layout_version=3, data_status="real", seats=SEATS, sensors=SENS,
                    samples=samples, seat_map={}, hmm=CalParams().hmm(), basis={}, created_at="2026-11-20T00:00:00Z")
    assert ref["mu"] == res.doc["mu"]


def test_trial_window_rules():
    rows, trials = make_session(n_per_seat=3)
    short = Trial("short", "P1", T0 + 10_000_000, T0 + 10_000_000 + 19_000)   # 20 s 미만 → 제외
    long_ = Trial("long", "P2", T0 + 20_000_000, T0 + 20_000_000 + 60_000)    # 30 s 로 자름
    rows += [CalRow(T0 + 20_000_000 + 40_000, "OBS-B01", -40.0)]              # 30 s 뒤 관측 → 안 씀
    res = train_fpmap(rows, trials + [short, long_], seats=SEATS, sensors=SENS, seat_map={}, fpmap_id="cal-y",
                      room_id="21", layout_version=3)
    st = {t["trial_id"]: t["status"] for t in res.trials}
    assert st["short"] == "short" and st["long"] == "few_sensors"   # 30 s 안 관측 없음


def test_gates_fail_few_trials_and_missing_sensor():
    rows, trials = make_session(n_per_seat=2)
    res = train_fpmap(rows, trials, seats=SEATS, sensors=SENS, seat_map={}, fpmap_id="a", room_id="21",
                      layout_version=1)
    g = {x["name"]: x for x in res.gates}
    assert not res.passed and not g["trials_per_seat"]["passed"]
    rows, trials = make_session(skip_sensor="OBS-B05")
    res = train_fpmap(rows, trials, seats=SEATS, sensors=SENS, seat_map={}, fpmap_id="b", room_id="21",
                      layout_version=1)
    g = {x["name"]: x for x in res.gates}
    assert not res.passed and g["sensor_coverage"]["missing"] == ["OBS-B05"]


def test_holdout_gate_fails_on_shuffled_labels():
    rows, trials = make_session(seed=4)
    rnd = random.Random(0)
    seats = [t.seat for t in trials]
    rnd.shuffle(seats)
    bad = [Trial(t.trial_id, s, t.t0_ms, t.t1_ms) for t, s in zip(trials, seats)]
    res = train_fpmap(rows, bad, seats=SEATS, sensors=SENS, seat_map={}, fpmap_id="c", room_id="21", layout_version=1)
    g = {x["name"]: x for x in res.gates}
    assert not g["holdout"]["passed"] and not res.passed


def _doc(fid, room="21", lv=3, seed=1):
    rows, trials = make_session(seed=seed)
    return train_fpmap(rows, trials, seats=SEATS, sensors=SENS, seat_map={}, fpmap_id=fid, room_id=room,
                       layout_version=lv).doc


def test_store_activate_history_rollback(tmp_path):
    st = CalibrationStore(tmp_path)
    for fid in ("m1", "m2"):
        st.write_fpmap(_doc(fid))
    with pytest.raises(StoreError):
        st.write_fpmap(_doc("m1"))          # 불변
    st.write_fpmap(_doc("other-room", room="99"))
    with pytest.raises(StoreError):
        st.activate("21", 3, "other-room")  # 고사실 불일치
    with pytest.raises(StoreError):
        st.activate("21", 3, "nope")
    st.activate("21", 3, "m1")
    st.activate("21", 3, "m2")
    assert st.lookup("21", 3)["fpmap_id"] == "m2" and st.lookup("21", 4) is None and st.lookup("21", None) is None
    # 다시 읽어도 같다(파일 기록)
    st2 = CalibrationStore(tmp_path)
    assert st2.lookup("21", 3)["fpmap_id"] == "m2"
    assert st2.rollback("21", 3)["fpmap_id"] == "m1"
    assert st2.rollback("21", 3) is None    # 설정 맵으로 돌아감
    assert st2.lookup("21", 3) is None
    with pytest.raises(StoreError):
        st2.rollback("21", 3)
    assert not list(tmp_path.glob(".active.json.*"))   # 임시 파일 안 남음


def test_store_corrupt_active_file(tmp_path):
    (tmp_path / "active.json").write_text("{bad", encoding="utf-8")
    st = CalibrationStore(tmp_path)
    assert st.load_error and st.lookup("21", 3) is None


def test_config_requires_token(tmp_path):
    with pytest.raises(ConfigError):
        GlasspipeConfig(env="dev", state_dir=tmp_path, calib_enabled=True)
    c = GlasspipeConfig.from_env({"GLASSPIPE_ENV": "dev", "GLASSPIPE_STATE_DIR": str(tmp_path),
                                  "GLASSPIPE_CALIB_ENABLED": "true", "GLASSPIPE_CALIB_TOKEN": TOKEN,
                                  "GLASSPIPE_CALIB_TARGET_PATTERNS": "?P1, x01"})
    assert c.calib_root == tmp_path / "calibration" and c.calib_target_patterns == ("?P1", "x01")
    assert TOKEN not in repr(c) and c.redacted()["calib_token"] == "***"
    assert GlasspipeConfig(env="dev").calib_enabled is False


# ---------------------------------------------------------------- 엔진 끝에서 끝(가짜 수집·탐지, 실제 HmmLocator)

ROOM = RoomContext("101", "21", tuple(SENS), layout_version=3, data_kind=DataKind.LIVE)


def _obs(src, t, rx, rssi, name=None, room=ROOM):
    return Observation(receiver_id=rx, src_key=src, t_host_ms=t, t_obs_ms=t, t_server_ms=t + 800,
                       clock_source=ClockSource.ENVELOPE, gateway_id="gw-1", data_kind=DataKind.LIVE,
                       rssi_dbm=int(rssi), name_pattern_id=name, session_id=room.session_id, room_id=room.room_id)


def make_engine(tmp_path, **kw):
    cfg = GlasspipeConfig(env="dev", state_dir=tmp_path, calib_enabled=True, calib_token=TOKEN,
                          sink_update_interval_s=0.0, **kw)
    src, det, trk, sink = FakeSource(), FakeDetector(), FakeTracker(), CaptureSink()
    ctx = StaticCtx([ROOM])
    comp = Components(source=lambda c, x: src, detector=lambda c: det, tracker=lambda c, d: trk,
                      locator=_default_locator, sink=lambda c: sink, context=lambda c: ctx)
    return Engine(cfg, comp, exit_fn=lambda code: None), src, sink


def feed_session(eng, src, rows, trials, glass_tokens=(GLASS, GLASS2)):
    """시행 관측을 안경 토큰(주소 교체 흉내: 중간에 토큰 바뀜)·주변 기기와 함께 넣고 틱."""
    half = len(rows) // 2
    for i, r in enumerate(rows):
        tok = glass_tokens[0] if i < half else glass_tokens[1]
        name = "?P1" if i % 10 == 0 else None      # 이름 패턴은 가끔만(실제처럼)
        src.feed(_obs(tok, r.t_ms, r.receiver_id, r.rssi, name))
        src.feed(_obs(OTHER, r.t_ms + 7, r.receiver_id, -60))
        if i % 50 == 0:
            eng.tick()
    end = max(t.t1_ms for t in trials) + 5000
    src.feed(_obs(OTHER, end, "OBS-B01", -60))      # 워터마크를 마지막 시행 뒤로
    eng.tick()


def call(eng, method, path, body=None, token=TOKEN):
    return eng.calibration_request(method, path, body or {}, f"Bearer {token}" if token else None)


def wait_state(eng, cid, states, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        eng.tick()
        s = call(eng, "GET", f"/calibration/sessions/{cid}")[1]
        if s["state"] in states:
            return s
        time.sleep(0.05)
    raise AssertionError(s)


def test_engine_calibrate_activate_hot_swap_and_rollback(tmp_path):
    eng, src, sink = make_engine(tmp_path)
    src.feed(_obs(OTHER, T0 - 60_000, "OBS-B01", -60))
    eng.tick()
    assert eng._rooms[ROOM.room_session_id].locator.ready is False     # 맵 없음
    code, s = call(eng, "POST", "/calibration/sessions",
                   {"sessionId": "101", "roomId": "21",
                    "seats": [{"seatId": f"seat-{p}", "seatLabel": p} for p in SEATS]})
    assert code == 201, s
    cid = s["calib_id"]
    assert call(eng, "POST", "/calibration/sessions", {"sessionId": "101", "roomId": "21"})[0] == 409
    rows, trials = make_session(t0=T0)
    code, r = call(eng, "POST", f"/calibration/sessions/{cid}/trials",
                   {"clock": "obs", "trials": [{"trialId": t.trial_id, "seat": t.seat, "t0Ms": t.t0_ms,
                                                "t1Ms": t.t1_ms} for t in trials]})
    assert code == 200 and r["added"] == 20
    feed_session(eng, src, rows, trials)
    assert eng.calib.suppress_events(ROOM.room_session_id)
    code, _ = call(eng, "POST", f"/calibration/sessions/{cid}/finish")
    assert code == 202
    s = wait_state(eng, cid, ("ACTIVE", "REJECTED", "FAILED", "CANDIDATE"))
    assert s["state"] == "ACTIVE", s
    assert s["result"]["holdout"]["acc"] >= 0.9
    fid = s["fpmap_id"]
    # 토큰 원문이 기록 파일·보고에 없다
    sdir = tmp_path / "calibration" / "sessions" / cid
    blob = (sdir / "rows.csv").read_text() + (sdir / "report.json").read_text() + \
        (tmp_path / "calibration" / "fpmap" / f"{fid}.json").read_text()
    assert GLASS not in blob and GLASS2 not in blob and OTHER not in blob
    # 대상 송신원 2개(주소 교체)를 합쳤다
    assert json.loads((sdir / "report.json").read_text())["target_sources"] == 2
    # 다음 틱: 문맥 fpmap_id 교체 → reconfigure 로 맵 재로딩(재시작 없음)
    eng.tick()
    eng._run_control()
    st = eng._rooms[ROOM.room_session_id]
    assert st.room.fpmap_id == fid and st.locator.ready and st.locator.fpmap_id == fid
    loc = eng.status()["rooms"]["locators"][ROOM.room_session_id]
    assert loc["fpmap_id"] == fid and loc["ready"]
    assert eng.status()["calibration"]["store"]["rooms"]["21@3"]["active"]["fpmap_id"] == fid
    assert not eng.calib.suppress_events(ROOM.room_session_id)
    # 롤백 → 활성 없음 → 설정 맵(없음)으로
    code, r = call(eng, "POST", "/calibration/rooms/21/layouts/3/rollback")
    assert code == 200 and r["active"] is None
    eng.tick()
    eng._run_control()
    st = eng._rooms[ROOM.room_session_id]
    assert st.room.fpmap_id is None and not st.locator.ready
    # 다시 활성(수동)
    code, r = call(eng, "POST", "/calibration/rooms/21/layouts/3/activate", {"fpmapId": fid})
    assert code == 200 and r["active"]["fpmap_id"] == fid
    eng.tick()
    eng._run_control()
    assert eng._rooms[ROOM.room_session_id].locator.fpmap_id == fid


def test_engine_rejected_session_not_activated(tmp_path):
    eng, src, _ = make_engine(tmp_path)
    src.feed(_obs(OTHER, T0 - 60_000, "OBS-B01", -60))
    eng.tick()
    cid = call(eng, "POST", "/calibration/sessions", {"sessionId": "101", "roomId": "21"})[1]["calib_id"]
    rows, trials = make_session(n_per_seat=2, t0=T0)
    call(eng, "POST", f"/calibration/sessions/{cid}/trials",
         {"clock": "obs", "trials": [{"seat": t.seat, "t0Ms": t.t0_ms, "t1Ms": t.t1_ms} for t in trials]})
    feed_session(eng, src, rows, trials)
    call(eng, "POST", f"/calibration/sessions/{cid}/finish")
    s = wait_state(eng, cid, ("ACTIVE", "REJECTED", "FAILED", "CANDIDATE"))
    assert s["state"] == "REJECTED" and s["fpmap_id"]          # 후보 파일은 남김, 활성 안 함
    assert eng.calib.store.lookup("21", 3) is None


def test_label_clock_server_offset(tmp_path):
    m = CalibrationManager(tmp_path, train_inline=True)
    s = m.start(ROOM)
    cid = s["calib_id"]
    src = FakeSource()
    src.feed(_obs(OTHER, T0 - 1000, "OBS-B01", -60))
    m.drain(src, {ROOM.room_session_id})
    src.feed(_obs(OTHER, T0 + 1000, "OBS-B01", -60))
    m.drain(src, {ROOM.room_session_id})
    assert m.get(cid)["clock_offset_ms"] == 800        # t_server − t_obs
    m.trial(cid, "start", "P1", T0 + 10_800, clock="server")
    m.trial(cid, "end", None, T0 + 40_800, clock="server")
    sess = m._sessions[cid]
    assert sess.to_obs_ms(T0 + 10_800, "server") == T0 + 10_000
    # 끝내지 않은 시행이 있으면 새 시작이 그것을 취소
    m.trial(cid, "start", "P2", T0 + 50_000, clock="obs")
    m.trial(cid, "start", "P3", T0 + 60_000, clock="obs")
    assert [lb.status for lb in sess.labels] == ["done", "cancelled", "open"]
    with pytest.raises(CalibrationRequestError):
        m.finish(cid)                                    # 열린 시행
    m.trial(cid, "cancel")
    with pytest.raises(CalibrationRequestError):
        m.trial(cid, "end")
    assert m.abort(cid)["state"] == "ABORTED"


def test_start_requires_layout_version(tmp_path):
    m = CalibrationManager(tmp_path)
    with pytest.raises(CalibrationRequestError):
        m.start(RoomContext("101", "21", tuple(SENS), layout_version=None))


def test_http_auth_and_disabled(tmp_path):
    eng, src, _ = make_engine(tmp_path, http_port=8090)
    srv = make_http_server(eng, 0, host="127.0.0.1")
    import threading
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        def req(method, path, body=None, token=None):
            r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                       data=json.dumps(body).encode() if body is not None else None,
                                       headers={"Authorization": f"Bearer {token}"} if token else {})
            try:
                with urllib.request.urlopen(r, timeout=5) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        assert req("GET", "/calibration")[0] == 401
        assert req("POST", "/calibration/sessions", {}, token="wrong")[0] == 401
        assert req("GET", "/calibration", token=TOKEN)[0] == 200
        assert req("POST", "/calibration/sessions", {"sessionId": "x", "roomId": "y"}, token=TOKEN)[0] == 404
        code, body = req("GET", "/status")
        assert code == 200 and body["calibration"]["enabled"] is True and TOKEN not in json.dumps(body)
    finally:
        srv.shutdown()
        srv.server_close()
    eng2, _, _ = (lambda: (Engine(GlasspipeConfig(env="dev", state_dir=tmp_path / "x"), Components(
        source=lambda c, x: FakeSource(), detector=lambda c: FakeDetector(), tracker=lambda c, d: FakeTracker(),
        locator=_default_locator, sink=lambda c: CaptureSink(), context=lambda c: StaticCtx([ROOM]))), None, None))()
    assert eng2.calibration_request("GET", "/calibration", {}, f"Bearer {TOKEN}")[0] == 404
    assert eng2.status()["calibration"]["enabled"] is False
