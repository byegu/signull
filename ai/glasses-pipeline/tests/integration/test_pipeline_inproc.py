"""관측 → 탐지 → 트랙 → 위치 → 사건 PUT 기능 시험(같은 프로세스 조립, 01 §7.1 F1·F3–F9·F11–F14).

- 입력·맵은 합성(data_status=synthetic). 탐지기는 계약만 따르는 ScriptedDetector(토큰 앞 글자 'a' = 안경).
  → 파이프라인 배선(계약대로 움직이는가)만 본다. 탐지·위치 정확도의 근거가 아니다.
- 트랙(I2)·위치(I3)·sink(I4)·문맥(I4)·수집(I1)은 실제 구현을 쓴다.
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("glasspipe.app", reason="구현 모듈 없음: glasspipe.app")
pytest.importorskip("glasspipe.ingest", reason="구현 모듈 없음: glasspipe.ingest")

from fixtures import synth  # noqa: E402
from fixtures.backend_dto import backend_reject_field, check_contract_48  # noqa: E402
from fixtures.fake_service import FakeService  # noqa: E402
from fixtures.fakes import ScriptedDetector  # noqa: E402
from inproc import (FPMAP_ID, LAYOUT_VERSION, ROOM, SEATS, SENSOR_XY, SENSORS, SESSION, Rig,  # noqa: E402
                    rssi_at, room, scenario_batches, wait_sink_drained)

START = 1_800_000_000_000  # 고정 합성 시각(2027-01-15). backlog 판정은 끔(max_lag_s=0)
FPMAP = synth.synth_fpmap(FPMAP_ID, ROOM, LAYOUT_VERSION, SEATS, SENSOR_XY)
A1, A2 = synth.tok("a", 1), synth.tok("a", 2)
PHONES = [synth.phone_like(synth.tok("c", i), {s: -70.0 for s in SENSORS}) for i in range(1, 4)]
BEACON = synth.beacon_like(synth.tok("d", 1), rssi_at("P3"))


@pytest.fixture
def svc():
    with FakeService(sessions={"101": {"room_id": "27"}, "102": {"room_id": "28"}}) as s:
        yield s


@pytest.fixture
def make_rig(tmp_path, svc):
    rigs = []

    def mk(rooms=None, detector=None, fpmaps=None, sub="a", **kw):
        d = tmp_path / sub
        d.mkdir(exist_ok=True)
        r = Rig(d, svc.base_url, rooms or [room()], detector=detector or ScriptedDetector(),
                fpmaps={FPMAP_ID: FPMAP} if fpmaps is None else fpmaps, **kw)
        rigs.append(r)
        return r

    yield mk
    for r in rigs:
        r.close()


def finals(svc):
    """sourceEventId → 마지막(최고 revision) 본문."""
    out = {}
    for seid, reqs in svc.events_by_source().items():
        out[seid] = max(reqs, key=lambda r: r.body["revision"]).body
    return out


def assert_bodies_valid(svc, tokens=()):
    assert [r for r in svc.requests if r.status == 400] == [], \
        [(r.reject_field, r.body_text[:200]) for r in svc.requests if r.status == 400]
    for r in svc.ok_requests():
        assert check_contract_48(r.session_id, r.source_event_id, r.body) == [], r.body
        assert backend_reject_field(r.session_id, r.source_event_id, r.body) is None
        for t in tokens:
            assert t not in r.body_text, "사건에 토큰 원문"


def revisions_monotonic(svc):
    for seid, reqs in svc.events_by_source().items():
        revs = [r.body["revision"] for r in reqs]
        assert revs == sorted(revs) and len(set(revs)) == len(revs), f"{seid}: revision 단조 아님 {revs}"


def no_inference_errors(rig):
    p = rig.engine.status()["processing"]
    assert p["inference_errors"] == 0, p["last_inference_error"]


# ----------------------------------------------------------------------------- F1 정상 흐름

def test_f1_normal_flow_event_put(make_rig, svc):
    rig = make_rig()
    devs = [synth.glasses_like(A1, rssi_at("P2"))] + PHONES
    g, bs = scenario_batches(devs, START, 60)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    f = finals(svc)
    assert len(f) == 1, f"사건(트랙) 수 {len(f)} != 1: {list(f)}"
    body = next(iter(f.values()))
    seid = next(iter(f))
    assert body["signalKey"] == "ble:" + seid and body["roomId"] == ROOM
    assert all(r.session_id == SESSION for r in svc.ok_requests())
    assert_bodies_valid(svc, tokens=[A1] + [p.token for p in PHONES])
    revisions_monotonic(svc)
    revs = [r.body["revision"] for r in svc.events_by_source()[seid]]
    assert revs == list(range(revs[0], revs[0] + len(revs))), f"보낸 사건 revision 이 건너뜀(D-05): {revs}"
    states = [r.body["analysis"]["location"]["state"] for r in svc.events_by_source()[seid]]
    assert "CONFIRMED" in states, f"합성 자리 P2 에서 확정 상태가 한 번도 없음: {states}"
    conf = [r.body for r in svc.events_by_source()[seid] if r.body["analysis"]["location"]["state"] == "CONFIRMED"]
    assert conf[-1]["seatCandidates"][0]["seatId"] == "seat-p2"


# ----------------------------------------------------------------------------- F3 송신원 혼합 방지

def test_f3_same_token_two_rooms_not_mixed(make_rig, svc):
    """두 고사실·두 게이트웨이에 같은 토큰 → 고사실별 별도 트랙, 탐지 입력 혼합 0."""
    sensors2 = ["OBS-T1", "OBS-T2", "OBS-T3", "OBS-T4"]
    xy2 = dict(zip(sensors2, SENSOR_XY.values()))
    fp2 = synth.synth_fpmap("v1-synth-grid4-r28", "28", 1, SEATS, xy2)
    det = ScriptedDetector()
    rig = make_rig(rooms=[room(), room(session="102", room_id="28", sensors=sensors2, gateways=("GW-V2",),
                                       fpmap_id="v1-synth-grid4-r28")],
                   detector=det, fpmaps={FPMAP_ID: FPMAP, "v1-synth-grid4-r28": fp2})
    g1, b1 = scenario_batches([synth.glasses_like(A1, rssi_at("P1"))], START, 45, gw="GW-V1")
    g2, b2 = scenario_batches([synth.glasses_like(A1, synth.seat_rssi((3.0, 3.0), xy2))], START, 45, gw="GW-V2",
                              sensors=sensors2, rx_seed=2)
    rig.run_timeline({"GW-V1": b1, "GW-V2": b2})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)  # ScriptedDetector 는 다른 고사실 관측이 섞이면 예외를 낸다
    f = finals(svc)
    by_session = {}
    for r in svc.ok_requests():
        by_session.setdefault(r.session_id, set()).add(r.source_event_id)
    assert set(by_session) == {"101", "102"}, by_session
    assert by_session["101"].isdisjoint(by_session["102"])
    assert len(f) == 2
    seats = {b["roomId"]: [c["seatId"] for c in (b["seatCandidates"] or [])][:1] for b in f.values()}
    assert seats.get("27") in (["seat-p1"], []) and seats.get("28") in (["seat-p4"], []), seats
    assert_bodies_valid(svc, tokens=[A1])


# ----------------------------------------------------------------------------- F4 같은 기종 여러 대

def test_f4_two_glasses_two_tracks_separate_seats(make_rig, svc):
    rig = make_rig()
    devs = [synth.glasses_like(A1, rssi_at("P1")), synth.glasses_like(A2, rssi_at("P4"))] + PHONES
    g, bs = scenario_batches(devs, START, 60)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    f = finals(svc)
    assert len(f) == 2, f"트랙 2개 기대, {len(f)}"
    confirmed = set()
    for seid, reqs in svc.events_by_source().items():
        for r in reqs:
            if r.body["analysis"]["location"]["state"] == "CONFIRMED":
                confirmed.add((seid, r.body["seatCandidates"][0]["seatId"]))
    seats_by_track = {}
    for seid, seat in confirmed:
        seats_by_track.setdefault(seid, set()).add(seat)
    flat = sorted(next(iter(v)) for v in seats_by_track.values() if len(v) == 1)
    assert flat == ["seat-p1", "seat-p4"], f"두 트랙 확정 자리 {seats_by_track}(상대 토큰 관측이 섞이면 자리가 겹침)"
    assert_bodies_valid(svc, tokens=[A1, A2])


# ----------------------------------------------------------------------------- F5 일부 수신기 미관측

def test_f5_receivers_silent_hold_few_sensors_no_release(make_rig, svc):
    """확정 뒤 수신기 3대 침묵(1대만 수신) → HOLD(few_sensors), 경보 유지(같은 트랙, 연결 추정 아님)."""
    rig = make_rig()
    sil = {s: (35_000, 90_000) for s in ["OBS-S2", "OBS-S3", "OBS-S4"]}
    devs = [synth.glasses_like(A1, rssi_at("P1"), silent=sil)] + PHONES
    g, bs = scenario_batches(devs, START, 80)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    f = finals(svc)
    assert len(f) == 1, list(f)
    seq = [(r.body["analysis"]["location"]["state"], r.body["analysis"]["location"].get("holdReason"))
           for r in next(iter(svc.events_by_source().values()))]
    assert ("CONFIRMED", None) in seq, seq
    assert ("HOLD", "few_sensors") in seq, f"센서 1대만 남았는데 HOLD(few_sensors) 없음: {seq}"
    assert seq[-1][0] != "PRESUMED_CONNECTED", seq


# ----------------------------------------------------------------------------- F7 지연·중복·역순

def test_f7_duplicate_and_reordered_batches(make_rig, tmp_path):
    with FakeService(sessions={"101": {"room_id": "27"}}) as s1, FakeService(sessions={"101": {"room_id": "27"}}) as s2:
        (tmp_path / "o1").mkdir()
        (tmp_path / "o2").mkdir()
        r1 = Rig(tmp_path / "o1", s1.base_url, [room()], detector=ScriptedDetector(), fpmaps={FPMAP_ID: FPMAP})
        r2 = Rig(tmp_path / "o2", s2.base_url, [room()], detector=ScriptedDetector(), fpmaps={FPMAP_ID: FPMAP})
        try:
            devs = [synth.glasses_like(A1, rssi_at("P3"))] + PHONES
            g, bs = scenario_batches(devs, START, 50)
            r1.run_timeline({g.gateway_id: bs})

            # 같은 묶음 2회 + 인접 묶음 역순(t_publish 를 맞바꿔 도착 순서만 바꿈) + seq 건너뜀(1개 빠뜨림 X: 내용 보존)
            mutated = []
            for i, p in enumerate(bs):
                mutated.append(dict(p))
            for i in range(5, len(mutated) - 1, 7):
                a, b = mutated[i], mutated[i + 1]
                a["t_publish_ms"], b["t_publish_ms"] = b["t_publish_ms"], a["t_publish_ms"]
            dups = [dict(p) for p in mutated[10:13]]
            r2.run_timeline({g.gateway_id: mutated + dups})
            for r in (r1, r2):
                wait_sink_drained(r, s1 if r is r1 else s2)
            c = r2.engine.status()["ingest"]["counts"]
            assert c.get("duplicate_batch", 0) >= 3, c
            f1 = finals(s1)
            f2 = finals(s2)
            assert len(f1) == len(f2) == 1
            b1, b2 = next(iter(f1.values())), next(iter(f2.values()))
            assert b1["analysis"]["location"]["state"] == b2["analysis"]["location"]["state"]
            assert (b1["seatCandidates"] or [{}])[0].get("seatId") == (b2["seatCandidates"] or [{}])[0].get("seatId")
        finally:
            r1.close()
            r2.close()


def test_f7_missing_seq_counted(make_rig, svc):
    rig = make_rig()
    g, bs = scenario_batches(PHONES, START, 20)
    del bs[5]
    rig.run_timeline({g.gateway_id: bs})
    c = rig.engine.status()["ingest"]["counts"]
    assert any(k.startswith("missing") and v > 0 for k, v in c.items()), f"seq 건너뜀 계수 없음: {c}"


def test_run_log_room_started_and_gateway_summary(make_rig, svc, caplog):
    """실측 진행 확인 로그: 고사실 시작과 게이트웨이별 구간 요약(수신기별 관측 수, seq)이 한 줄씩 남는다."""
    import logging
    caplog.set_level(logging.INFO)
    rig = make_rig()
    g, bs = scenario_batches(PHONES, START, 20)
    rig.run_timeline({g.gateway_id: bs})
    rig.engine._log_gateways()
    ev = [json.loads(r.getMessage()) for r in caplog.records if r.getMessage().startswith("{")]
    started = [e for e in ev if e.get("event") == "room_started"]
    assert started and started[0]["room_session_id"] == f"{SESSION}/{ROOM}" and started[0]["fpmap_id"] == FPMAP_ID
    row = next(e for e in ev if e.get("event") == "gateway_summary" and e["gateway_id"] == g.gateway_id)
    assert row["last_seq"] == len(bs) - 1 and row["obs_accepted"] > 0 and set(row["receivers"]) <= set(SENSORS)
    assert all(p.token not in caplog.text for p in PHONES)


def test_run_log_performance_fields(make_rig, svc, caplog):
    """성능 확인용 로그(판정 아님): 경보 점수·지연, 보낸 사건의 위치 상태·1순위 자리·확률, 수집 지연 분포."""
    import logging
    caplog.set_level(logging.INFO)
    rig = make_rig()
    devs = [synth.glasses_like(A1, rssi_at("P2"))] + PHONES
    g, bs = scenario_batches(devs, START, 60)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    rig.engine._log_gateways()
    ev = [json.loads(r.getMessage()) for r in caplog.records if r.getMessage().startswith("{")]
    alerts = [e for e in ev if e.get("event") == "alert"]
    assert alerts and alerts[0]["max_raw_score"] is not None and "lag_ms" in alerts[0]
    sent = [e for e in ev if e.get("event") == "event_sent"]
    conf = [e for e in sent if e["loc_state"] == "CONFIRMED"]
    assert conf and conf[-1]["seat_layout"] == "seat-p2" and 0 < conf[-1]["top_p"] <= 1
    assert all("decision_lag_ms" in e for e in sent)
    row = next(e for e in ev if e.get("event") == "gateway_summary")
    assert row["ingest_lag_ms"]["n"] > 0
    assert A1 not in caplog.text


# ----------------------------------------------------------------------------- F8 주소 변경·만료

def test_f8_token_change_new_track(make_rig, svc):
    rig = make_rig()
    devs = [synth.glasses_like(A1, rssi_at("P2"), off_ms=40_000),
            synth.glasses_like(A2, rssi_at("P2"), on_ms=45_000)] + PHONES
    g, bs = scenario_batches(devs, START, 90)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    assert len(finals(svc)) == 2, f"주소 변경은 새 트랙·새 사건이어야 함(병합 금지): {len(finals(svc))}"


def _ttl_scenario(make_rig, svc, keep_traffic: bool):
    rig = make_rig()
    gap_s = 16 * 60  # 트랙 TTL 잠정 15 분 + 여유
    devs = [synth.glasses_like(A1, rssi_at("P2"), off_ms=30_000),
            synth.glasses_like(A1, rssi_at("P2"), on_ms=(30 + gap_s) * 1000)]
    if keep_traffic:  # 주변 기기 광고가 계속 있어 매초 틱이 도는 경우(교실 실제 상황에 가까움)
        devs.append(synth.beacon_like(synth.tok("d", 1), rssi_at("P3"), itvl_ms=1000, p_rx=1.0))
    g, bs = scenario_batches(devs, START, 30 + gap_s + 40)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    return finals(svc), rig


def test_f8_ttl_expiry_then_same_token_new_track(make_rig, svc):
    f, rig = _ttl_scenario(make_rig, svc, keep_traffic=True)
    ev = rig.engine.status()["processing"]["track_events"]
    assert ev.get("expired", 0) >= 1, f"TTL 만료 이벤트 없음: {ev}"
    assert len(f) == 2, f"TTL 뒤 같은 토큰 재등장은 새 트랙이어야 함: 사건 {len(f)}개"


def test_f8_ttl_expiry_after_quiet_room(make_rig, svc):
    """고사실 전체가 TTL 넘게 조용하다가(관측 0 → 틱 없음) 같은 토큰이 다시 오면 새 트랙이어야 한다."""
    f, rig = _ttl_scenario(make_rig, svc, keep_traffic=False)
    assert len(f) == 2, f"조용한 공백(>{16} 분) 뒤 같은 토큰이 옛 트랙에 붙음: 사건 {len(f)}개"


# ----------------------------------------------------------------------------- F9 연결 추정

def test_f9_presumed_connected_after_signal_loss(make_rig, svc):
    rig = make_rig()
    devs = [synth.glasses_like(A1, rssi_at("P4"), off_ms=40_000)] + PHONES
    g, bs = scenario_batches(devs, START, 90)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    reqs = next(iter(svc.events_by_source().values()))
    st = [r.body["analysis"]["location"]["state"] for r in reqs]
    assert "CONFIRMED" in st, st
    pres = [r.body for r in reqs if r.body["analysis"]["location"]["state"] == "PRESUMED_CONNECTED"]
    assert pres, f"관측 끊김 30 s 뒤 PRESUMED_CONNECTED 없음: {st}"
    assert pres[-1]["seatCandidates"][0]["seatId"] == "seat-p4"
    assert "추정" in (pres[-1]["message"] or "")


# ----------------------------------------------------------------------------- F11 맵 없음·불일치

@pytest.mark.parametrize("case", ["no_map_configured", "map_file_missing", "sensor_mismatch", "layout_mismatch"])
def test_f11_map_unavailable_seat_candidates_null(make_rig, svc, case):
    rooms = [room()]
    fpmaps = {FPMAP_ID: FPMAP}
    if case == "no_map_configured":
        rooms = [room(fpmap_id=None, layout_version=None)]
    elif case == "map_file_missing":
        fpmaps = {}
    elif case == "sensor_mismatch":
        xy = dict(SENSOR_XY)
        xy["OBS-X9"] = xy.pop("OBS-S4")
        fpmaps = {FPMAP_ID: synth.synth_fpmap(FPMAP_ID, ROOM, LAYOUT_VERSION, SEATS, xy)}
    elif case == "layout_mismatch":
        fpmaps = {FPMAP_ID: synth.synth_fpmap(FPMAP_ID, ROOM, LAYOUT_VERSION + 1, SEATS, SENSOR_XY)}
    rig = make_rig(rooms=rooms, fpmaps=fpmaps)
    g, bs = scenario_batches([synth.glasses_like(A1, rssi_at("P1"))] + PHONES, START, 40)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    oks = svc.ok_requests()
    assert oks, "맵이 없어도 탐지 사건은 보내야 함(seatCandidates null)"
    for r in oks:
        assert r.body["analysis"]["location"]["state"] == "UNAVAILABLE", r.body["analysis"]["location"]
        assert r.body["seatCandidates"] is None
    assert_bodies_valid(svc)
    assert rig.engine.readiness()[0] or "detector" not in json.dumps(rig.engine.readiness()[1]), \
        "맵 없음이 readiness 에 영향을 주면 안 됨"


# ----------------------------------------------------------------------------- 안경 없는 기록

def test_no_glasses_no_events(make_rig, svc):
    """기능 수준: 안경형 송신원이 없으면 사건 0(실측 오경보율 주장 아님 — 탐지기는 합성 규칙)."""
    rig = make_rig()
    g, bs = scenario_batches(PHONES + [BEACON], START, 90)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    no_inference_errors(rig)
    assert svc.requests == []
    assert rig.engine.status()["processing"]["detections"] > 0, "탐지가 아예 돌지 않음(무의미한 통과 방지)"


# ----------------------------------------------------------------------------- F12 추론 지연

def test_f12_slow_inference_queue_drop_ingest_continues(make_rig, svc):
    det = ScriptedDetector(sleep_s=0.3)
    rig = make_rig(detector=det, cfg_over={"detect_queue_max": 2})
    g, bs = scenario_batches([synth.glasses_like(A1, rssi_at("P1"))] + PHONES, START, 40)
    total_obs = sum(1 for p in bs for it in p["items"] if it.get("src") == "node")
    for p in bs:  # 1 s 씩 넣되 추론 완료를 기다리지 않는다
        rig.publish(g.topic, p)
        rig.wait_ingested()
        rig.engine.tick()
    st = rig.engine.status()
    assert st["ingest"]["obs_accepted"] >= total_obs * 0.95, (st["ingest"]["obs_accepted"], total_obs)
    p = st["processing"]
    assert p["detect_dropped"] > 0, p
    assert p["detect_queue_max_seen"] <= 2
    assert rig.engine.health()[0]


# ----------------------------------------------------------------------------- F13 재시작

def test_f13_restart_same_track_revision_monotonic(tmp_path, svc):
    state = tmp_path / "state-shared"
    devs = [synth.glasses_like(A1, rssi_at("P2"))] + PHONES
    g, bs = scenario_batches(devs, START, 80)
    half = len(bs) // 2
    (tmp_path / "r1").mkdir()
    r1 = Rig(tmp_path / "r1", svc.base_url, [room()], detector=ScriptedDetector(), fpmaps={FPMAP_ID: FPMAP},
             state_dir=state)
    try:
        r1.run_timeline({g.gateway_id: bs[:half]})
        wait_sink_drained(r1, svc)
    finally:
        r1.close()
    before = finals(svc)
    assert len(before) == 1, before
    seid = next(iter(before))
    max_rev = before[seid]["revision"]
    (tmp_path / "r2").mkdir()
    r2 = Rig(tmp_path / "r2", svc.base_url, [room()], detector=ScriptedDetector(), fpmaps={FPMAP_ID: FPMAP},
             state_dir=state)
    try:
        r2.run_timeline({g.gateway_id: bs[half:]})
        wait_sink_drained(r2, svc)
    finally:
        r2.close()
    after = svc.events_by_source()
    assert set(after) == {seid}, f"재시작 뒤 같은 키에 새 사건(중복 트랙): {list(after)}"
    later = [r.body["revision"] for r in after[seid] if r.body["revision"] > 0]
    assert max(later) > max_rev
    stale = [r for r in svc.ok_requests() if r.outcome == "STALE_IGNORED"]
    assert not stale, f"재시작 뒤 낮은 revision 전송 {len(stale)}건"


# ----------------------------------------------------------------------------- F14 REST 장애

def test_f14_rest_outage_then_recovery_latest_state(make_rig, svc):
    rig = make_rig()
    devs = [synth.glasses_like(A1, rssi_at("P1"))] + PHONES
    g, bs = scenario_batches(devs, START, 60)
    svc.fail_next(15, 503)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc, timeout=20)
    import time as _t
    _t.sleep(1.0)
    f = finals(svc)
    assert len(f) == 1
    seid, last = next(iter(f.items()))
    all_revs = [r.body["revision"] for r in svc.requests if r.source_event_id == seid and isinstance(r.body, dict)]
    assert last["revision"] == max(all_revs), "복구 후 서버 상태가 최신 revision 이 아님"
    assert svc.store[(SESSION, seid)][0] == max(all_revs)
    assert [r for r in svc.requests if r.status == 400] == []


# ----------------------------------------------------------------------------- 잘못된 입력(엔진 경로)

def test_f6_malformed_inputs_engine_survives(make_rig, svc):
    rig = make_rig()
    topic = "signull/local/v1/gw/GW-V1/up"
    for raw in (b"{", b"null", b"[1,2]", synth.encode({"v": 1, "gateway_id": "GW-V1"}),
                synth.encode({"v": 1, "gateway_id": "GW-V1", "gw_boot_id": "x", "seq": 0, "data_kind": "LIVE",
                              "record_file": "x.jsonl", "record_from": 0, "t_publish_ms": START,
                              "items": [{"src": "node", "msg": {"type": "obs"}}, 5, None]})):
        rig.publish(topic, raw)
    rig.publish("signull/other/v1/gw/GW-V1/up", synth.encode({"v": 1}))
    rig.wait_ingested()
    rig.engine.tick()
    rig.wait_idle()
    st = rig.engine.status()
    assert st["ingest"]["parse_errors"] >= 4, st["ingest"]
    assert rig.engine.health()[0]
    g, bs = scenario_batches([synth.glasses_like(A1, rssi_at("P1"))], START, 30)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    assert svc.ok_requests(), "잘못된 입력 뒤 정상 입력 처리가 멈춤"
