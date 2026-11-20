"""엔진 end-to-end(가짜 구성요소), readiness/liveness, 추론 지연 시 수집 지속, SIGTERM 정리."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakes import (GLASS, OTHER, ROOM, T0, CaptureSink, FakeDetector, FakeLocator, FakeSource,  # noqa: E402
                   FakeTracker, StaticCtx, obs)

from glasspipe.app import Components, Engine, _Unready, make_http_server  # noqa: E402
from glasspipe.config import GlasspipeConfig  # noqa: E402
from glasspipe.contract import LocationState  # noqa: E402

PKG = Path(__file__).resolve().parents[2]


class UnreadyLocator:
    def __init__(self, room):
        pass

    ready = property(lambda self: False)
    not_ready_reason = property(lambda self: "위치 맵 미설정")

    def decide(self, *a):
        raise AssertionError("미준비 locator 는 부르지 않는다")

    def forget(self, tid):
        pass


def make_engine(tmp_path, *, source=None, detector=None, tracker=None, locator=FakeLocator, sink=None, rooms=(ROOM,),
                **cfg_kw):
    cfg = GlasspipeConfig(env="dev", state_dir=tmp_path, **cfg_kw)
    source = source or FakeSource()
    detector = detector or FakeDetector()
    tracker = tracker or FakeTracker()
    sink = sink or CaptureSink()
    ctx = StaticCtx(rooms)
    comp = Components(source=lambda c, x: source, detector=lambda c: detector, tracker=lambda c, d: tracker,
                      locator=lambda c, r: locator(r), sink=lambda c: sink, context=lambda c: ctx)
    eng = Engine(cfg, comp)
    return eng, source, detector, tracker, sink


def feed_range(src, start, end, step=200):
    for t in range(start, end, step):
        src.feed(obs(GLASS, t, rx="OBS-B01" if (t // step) % 2 else "OBS-B02"))
        src.feed(obs(OTHER, t + 50))


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_end_to_end_observation_to_event(tmp_path):
    eng, src, det, trk, sink = make_engine(tmp_path, sink_update_interval_s=0.0)  # 하트비트 간격 0(빈도 제한은 별도 시험)
    feed_range(src, T0, T0 + 5000)
    eng.start()
    try:
        eng.tick()
        assert wait_for(lambda: len(sink.events) == 1)
        ev = sink.events[0]
        d = ev.to_dict()
        assert ev.source_event_id.startswith("trk-") and d["signalKey"] == "ble:" + ev.source_event_id
        assert d["revision"] == 1 and d["severity"] == "SUSPICIOUS" and d["roomId"] == "27"
        assert d["seatCandidates"][0]["seatId"] == "seat-1" and len(d["seatCandidates"]) == 2
        assert d["analysis"]["location"]["state"] == "CONFIRMED" and d["analysis"]["dataKind"] == "SYNTHETIC"
        assert d["analysis"]["detection"]["bundleId"] == "b-test"
        assert GLASS not in ev.to_json() and OTHER not in ev.to_json()   # 토큰을 보내지 않음
        assert src.processed["101/27"] == T0 + 4000

        eng.tick()                                   # 새 관측 없음 → 같은 내용 → 보내지 않음
        time.sleep(0.2)
        assert len(sink.events) == 1
        feed_range(src, T0 + 5000, T0 + 8000)        # 관측 계속 → lastObservedAt 갱신
        eng.tick()
        assert wait_for(lambda: len(sink.events) >= 2)
        assert sink.events[-1].revision > 1 and sink.events[-1].last_observed_ms > ev.last_observed_ms
        assert {e.source_event_id for e in sink.events} == {ev.source_event_id}  # OTHER 는 사건 없음
        st = eng.status()
        assert st["schema_version"] == "gp-1" and st["rooms"]["count"] == 1
        assert st["processing"]["events_built"] >= 2 and st["last_obs_ms"] is not None
        assert st["detector"]["bundle_id"] == "b-test"
    finally:
        eng.shutdown()
    assert src.stopped and sink.closed


def test_map_missing_gives_unavailable_null_seats(tmp_path):
    eng, src, *_, sink = make_engine(tmp_path, locator=UnreadyLocator)
    feed_range(src, T0, T0 + 3000)
    eng.start()
    try:
        eng.tick()
        assert wait_for(lambda: sink.events)
        d = sink.events[0].to_dict()
        assert d["seatCandidates"] is None and d["analysis"]["location"]["state"] == "UNAVAILABLE"
        assert eng.readiness()[0]                     # 맵 없음은 ready 에 영향 없음
    finally:
        eng.shutdown()


def test_room_removed_ends_session(tmp_path):
    eng, src, det, trk, sink = make_engine(tmp_path)
    feed_range(src, T0, T0 + 3000)
    eng.start()
    try:
        eng.tick()
        assert wait_for(lambda: sink.events)
        eng.context._rooms = []
        eng.tick()
        assert wait_for(lambda: trk.ended == ["101/27"])
        assert wait_for(lambda: eng.counters["track_expired"] == 1)
    finally:
        eng.shutdown()


def http_get(port, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=3) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


@pytest.fixture
def served(tmp_path):
    started = []

    def serve(eng):
        srv = make_http_server(eng, 0, host="127.0.0.1")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        started.append(srv)
        return srv.server_address[1]

    yield serve
    for s in started:
        s.shutdown()
        s.server_close()


def test_readyz_bundle_missing_503_and_status(tmp_path, served):
    eng, *_ = make_engine(tmp_path, detector=FakeDetector(ready=False))
    port = served(eng)
    code, body = http_get(port, "/readyz")
    assert code == 503 and body["reasons"] == ["detector:bundle sha256 mismatch"]
    code, st = http_get(port, "/status")
    assert code == 200 and st["components"]["inference"]["ok"] is False
    assert st["components"]["ingest"]["ok"] is True and st["ready"] is False
    eng.tick()
    assert eng.counters["ticks_detector_not_ready"] == 1  # 수집은 계속, 탐지만 멈춤
    assert http_get(port, "/healthz")[0] == 200
    assert http_get(port, "/nope")[0] == 404


def test_default_detector_factory_missing_bundle_is_unready(tmp_path):
    from glasspipe.app import _default_detector

    cfg = GlasspipeConfig(env="dev", bundle_root=tmp_path, detect_bundle_id="nope", state_dir=tmp_path)
    d = _default_detector(cfg)
    assert not d.ready and d.not_ready_reason == "detect_bundle_missing"
    assert _default_detector(GlasspipeConfig(env="dev", state_dir=tmp_path)).not_ready_reason == \
        "detect_bundle_not_configured"
    dev = _default_detector(GlasspipeConfig(env="dev", state_dir=tmp_path, allow_dev_detector=True))
    assert dev.ready and dev.describe()["model_id"] == "dev-fake"


def test_ready_without_observations_and_component_faults(tmp_path, served):
    sink = CaptureSink()
    src = FakeSource()
    eng, *_ = make_engine(tmp_path, source=src, sink=sink)
    port = served(eng)
    assert http_get(port, "/readyz") == (200, {"ready": True, "reasons": []})   # 관측 없음 ≠ not ready
    src._ready = False
    sink._ready = False
    code, body = http_get(port, "/readyz")
    assert code == 503 and body["reasons"] == ["ingest:mqtt_disconnected", "sink:sink_auth_failed_401"]
    comps = eng.components_status()
    assert not comps["ingest"]["ok"] and not comps["sink"]["ok"] and comps["inference"]["ok"]


def test_healthz_stale_and_watchdog_exit(tmp_path, served):
    clock = [1000.0]
    exits = []
    cfg = GlasspipeConfig(env="dev", state_dir=tmp_path, watchdog_exit_s=0.5)
    comp = Components(source=lambda c, x: FakeSource(), detector=lambda c: FakeDetector(),
                      tracker=lambda c, d: FakeTracker(), locator=lambda c, r: FakeLocator(r),
                      sink=lambda c: CaptureSink(), context=lambda c: StaticCtx([ROOM]))
    eng = Engine(cfg, comp, exit_fn=exits.append, mono=lambda: clock[0])
    port = served(eng)
    assert http_get(port, "/healthz")[0] == 200
    clock[0] += 20                                    # 메인 루프 20 s 멈춤
    code, body = http_get(port, "/healthz")
    assert code == 503 and body["alive"] is False
    eng.start()
    try:
        assert wait_for(lambda: exits == [1], 3.0)    # 워치독 → 종료 코드 1
    finally:
        eng.shutdown()


def test_slow_inference_does_not_block_ingest_or_tick(tmp_path):
    det = FakeDetector(delay_s=0.2)
    eng, src, *_ = make_engine(tmp_path, detector=det, detect_queue_max=3)
    feed_range(src, T0, T0 + 2000)
    eng.start()
    try:
        eng.tick()                                    # 첫 창
        feed_range(src, T0 + 2000, T0 + 25_000)       # 23 s 밀림 → 다음 틱에 23 개 창
        stop = threading.Event()
        t_fed = [T0 + 25_000]

        def feeder():                                 # 수집 스레드 흉내
            while not stop.is_set():
                src.feed(obs(OTHER, t_fed[0]))
                t_fed[0] += 10
                time.sleep(0.001)

        th = threading.Thread(target=feeder)
        th.start()
        t = time.monotonic()
        eng.tick()
        tick_s = time.monotonic() - t
        fed_before = src.fed
        time.sleep(0.5)
        stop.set()
        th.join()
        assert tick_s < 0.5                           # 메인 루프는 추론을 기다리지 않음
        assert src.fed > fed_before + 50              # 추론 중에도 수집 계속
        st = eng.status()["processing"]
        assert st["detect_dropped"] > 0 and st["detect_queue_depth"] <= 3
    finally:
        eng.shutdown()


def test_inference_error_is_counted_and_classified(tmp_path):
    class Boom(FakeDetector):
        def predict(self, *a):
            raise RuntimeError("x")

    eng, src, *_ = make_engine(tmp_path, detector=Boom())
    feed_range(src, T0, T0 + 3000)
    eng.start()
    try:
        for i in range(6):
            src.feed(obs(GLASS, T0 + 3000 + i * 1000))
            eng.tick()
        assert wait_for(lambda: eng.counters["inference_errors"] >= 5)
        assert eng.status()["processing"]["last_inference_error"] == "detect:RuntimeError"
        assert wait_for(lambda: not eng.components_status()["inference"]["ok"])
        assert eng.readiness()[0]                     # 추론 예외는 ready 조건(번들·MQTT·sink)과 별개
    finally:
        eng.shutdown()


def test_tracker_unready_when_detector_unready(tmp_path):
    from glasspipe.app import _default_tracker

    assert isinstance(_default_tracker(GlasspipeConfig(env="dev", state_dir=tmp_path), FakeDetector(ready=False)),
                      _Unready)


SCRIPT = r"""
import sys, threading
from pathlib import Path
sys.path[:0] = [sys.argv[4], sys.argv[5], sys.argv[6]]
from fakes import ROOM, T0, GLASS, FakeDetector, FakeLocator, FakeSource, FakeTracker, StaticCtx, obs
from glasspipe.app import Components, run_service, setup_logging
from glasspipe.config import GlasspipeConfig
from glasspipe.sink import RestEventSink
setup_logging("INFO")
state = Path(sys.argv[1])
cfg = GlasspipeConfig(env="dev", state_dir=state, http_port=int(sys.argv[2]), shutdown_flush_s=1.0)
src = FakeSource()
for t in range(T0, T0 + 3000, 200):
    src.feed(obs(GLASS, t))
comp = Components(source=lambda c, x: src, detector=lambda c: FakeDetector(), tracker=lambda c, d: FakeTracker(),
                  locator=lambda c, r: FakeLocator(r), context=lambda c: StaticCtx([ROOM]),
                  sink=lambda c: RestEventSink(sys.argv[3], "tok", state_dir=state, backoff_initial_s=30))
code = run_service(cfg, comp)
print("SOURCE_STOPPED" if src.stopped else "SOURCE_RUNNING", flush=True)
sys.exit(code)
"""


def test_sigterm_graceful_shutdown_persists_outbox(tmp_path):
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    script = tmp_path / "svc.py"
    script.write_text(SCRIPT)
    state = tmp_path / "state"
    env = {**os.environ, "PYTHONPATH": ""}
    p = subprocess.Popen([sys.executable, str(script), str(state), str(port), "http://127.0.0.1:1",
                          str(PKG), str(PKG.parent / "ble-detect"), str(Path(__file__).parent)],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    try:
        assert wait_for(lambda: _ok(port), 20)
        time.sleep(1.5)                               # 틱 → 사건 생성 → 전송 실패(백오프)
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=20)
    finally:
        if p.poll() is None:
            p.kill()
    assert p.returncode == 0, err[-2000:]
    assert "SOURCE_STOPPED" in out
    events = [json.loads(line) for line in err.splitlines() if line.startswith("{")]
    assert any(e.get("event") == "stopped" for e in events)
    assert "tok" not in [v for e in events for v in e.values() if isinstance(v, str)]
    saved = json.loads((state / "outbox.json").read_text())
    assert len(saved["entries"]) == 1 and saved["entries"][0]["revision"] == 1


def _ok(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def test_location_state_rules_in_builder():
    from fakes import FakeTracker as _T  # noqa: F401
    from glasspipe.app import build_event
    from glasspipe.contract import LocationResult, SeatRef, Track, AlertState, DataKind

    tr = Track("trk-1", "101/27", GLASS, "101", "27", T0, T0, T0 + 10, AlertState.RELEASED, T0, 0.9, 3)
    unmapped = LocationResult("trk-1", T0, LocationState.PRESUMED_CONNECTED, seat=SeatRef("P1", None, None))
    ev, down = build_event(ROOM, tr, unmapped, {"model_id": "dev-fake", "bundle_id": "dev-fake", "dev": True},
                           DataKind.LIVE, 2)
    assert down and ev.seat_candidates is None and ev.location.state is LocationState.UNAVAILABLE
    assert "개발용" in ev.message
    presumed = LocationResult("trk-1", T0, LocationState.PRESUMED_CONNECTED, seat=SeatRef("P1", "seat-1", "1"))
    ev, _ = build_event(ROOM, tr, presumed, {"model_id": "lgbm", "bundle_id": "b"}, DataKind.LIVE, 3)
    assert ev.seat_candidates[0].seat_id == "seat-1" and "추정" in ev.message


def test_revision_bumps_only_when_sent(tmp_path):
    """D-05: 같은 상태의 틱은 10 s 안에 보내지도, revision 을 올리지도 않는다. 10 s 하트비트·상태 변화만 올린다."""
    clock = [1000.0]
    src, trk, sink = FakeSource(), FakeTracker(), CaptureSink()
    locs = {"state": "CONFIRMED"}

    class SwitchLocator(FakeLocator):
        def decide(self, track, observations, t_ms):
            if locs["state"] == "HOLD":
                from glasspipe.contract import HoldReason, LocationResult
                return LocationResult(track.track_id, t_ms, LocationState.HOLD, hold_reason=HoldReason.FEW_SENSORS)
            return super().decide(track, observations, t_ms)

    cfg = GlasspipeConfig(env="dev", state_dir=tmp_path)
    comp = Components(source=lambda c, x: src, detector=lambda c: FakeDetector(), tracker=lambda c, d: trk,
                      locator=lambda c, r: SwitchLocator(r), sink=lambda c: sink, context=lambda c: StaticCtx([ROOM]))
    eng = Engine(cfg, comp, mono=lambda: clock[0])
    eng.start()
    t = T0
    try:
        def step(n=1):
            nonlocal t
            for _ in range(n):
                feed_range(src, t, t + 1000)          # 매 틱 새 관측 → lastObservedAt 이 바뀜
                t += 1000
                clock[0] += 1.0
                eng.tick()
                assert wait_for(lambda: len(eng._jobs) == 0 and eng._job_started is None)

        step(5)                                       # 생성 후 4 틱 같은 상태
        assert [e.revision for e in sink.events] == [1]
        assert next(iter(trk.tracks.values())).revision == 1    # 억제된 틱은 bump 없음
        assert eng.counters["events_suppressed"] >= 3
        step(7)                                       # 10 s 경과 → 하트비트 1건
        assert [e.revision for e in sink.events] == [1, 2]
        locs["state"] = "HOLD"                        # 상태 변화 → 즉시
        step(1)
        assert [e.revision for e in sink.events] == [1, 2, 3]
        assert sink.events[-1].seat_candidates == ()
        assert next(iter(trk.tracks.values())).revision == 3
    finally:
        eng.shutdown()


def test_detector_without_alert_params_is_named(tmp_path):
    from glasspipe.app import _default_tracker

    tr = _default_tracker(GlasspipeConfig(env="dev", state_dir=tmp_path), FakeDetector())
    assert isinstance(tr, _Unready) and tr.not_ready_reason == "detector_missing_alert_params"
    eng, *_ = make_engine(tmp_path, tracker=tr)
    assert "tracker:detector_missing_alert_params" in eng.readiness()[1]["reasons"]


def test_buffer_shorter_than_fpmap_lookback_warns_only(tmp_path, caplog):
    from types import SimpleNamespace

    class MapLocator(FakeLocator):
        fpmap = SimpleNamespace(hmm=SimpleNamespace(lookback_s=120.0))
        fpmap_id = "fp-1"

    eng, src, *_ = make_engine(tmp_path, locator=MapLocator, buffer_seconds=60.0)
    feed_range(src, T0, T0 + 2000)
    with caplog.at_level("WARNING", logger="glasspipe.app"):
        eng.tick()
    assert any("buffer_shorter_than_fpmap_lookback" in r.getMessage() for r in caplog.records)
    st = eng.status()
    assert st["buffer_shorter_than_fpmap_lookback"] is True
    assert st["rooms"]["buffer_shorter_than_fpmap_lookback"] == {"101/27": True}
    assert eng.readiness()[0]                          # ready 영향 없음

    eng2, src2, *_ = make_engine(tmp_path / "b", locator=MapLocator)  # 기본 120 s = lookback → 경고 없음
    feed_range(src2, T0, T0 + 2000)
    eng2.tick()
    assert eng2.status()["buffer_shorter_than_fpmap_lookback"] is False


def test_engine_reacts_to_room_add_remove_and_session_swap(tmp_path):
    from dataclasses import replace as dc_replace

    loaded = []

    class CountingLocator(FakeLocator):
        def __init__(self, room):
            super().__init__(room)
            loaded.append(room)

    eng, src, det, trk, sink = make_engine(tmp_path, locator=CountingLocator, rooms=())
    eng.start()
    try:
        feed_range(src, T0, T0 + 3000)
        eng.tick()
        assert eng.status()["rooms"]["count"] == 0 and not sink.events     # 문맥 없음 → 처리 없음
        eng.context._rooms = [ROOM]                                          # 고사실 추가 → 등록
        eng.tick()
        assert wait_for(lambda: sink.events) and "101/27" in eng._rooms

        eng.context._rooms = [dc_replace(ROOM, sensor_uids=("OBS-B01",))]  # 같은 세션 구성 변경 → 맵만 재대조
        eng.tick()
        assert wait_for(lambda: eng.counters["rooms_reconfigured"] == 1)
        assert trk.ended == [] and len(loaded) == 2

        new = dc_replace(ROOM, session_id="102")                             # 같은 고사실 세션 교체
        eng.context._rooms = [new]
        eng.tick()
        assert wait_for(lambda: trk.ended == ["101/27"])
        assert "101/27" in src.dropped_rooms and "102/27" in eng._rooms
        assert wait_for(lambda: eng.counters["track_expired"] == 1)

        eng.context._rooms = []                                              # 목록에서 빠짐 → 세션 종료
        eng.tick()
        assert wait_for(lambda: trk.ended == ["101/27", "102/27"]) and not eng._rooms
        assert eng.counters["rooms_ended"] == 2
    finally:
        eng.shutdown()


def test_live_tracks_and_room_counters_after_session_end(tmp_path):
    """D-06: 세션 종료로 트랙이 만료되면 /status live_tracks 가 0 으로, rooms_started/ended 노출."""
    eng, src, det, trk, sink = make_engine(tmp_path)
    feed_range(src, T0, T0 + 3000)
    eng.start()
    try:
        eng.tick()
        assert wait_for(lambda: eng.status()["processing"]["live_tracks"] == 1)
        eng.context._rooms = []
        eng.tick()
        assert wait_for(lambda: eng.status()["processing"]["live_tracks"] == 0)
        p = eng.status()["processing"]
        assert p["rooms_started"] == 1 and p["rooms_ended"] == 1
    finally:
        eng.shutdown()


@pytest.mark.parametrize("target", [True, False])
def test_target_glasses_off_then_on_elsewhere_new_event_and_seat(tmp_path, target):
    """S15P31B104-242 시연 흐름: 자리 A 확정 → 안경 끔(35 s) → 자리 B 에서 켬.

    대상(이름 패턴 ?P1)이면 새 사건(source_event_id)·revision 1·자리 B. 비대상이면 같은 사건·첫 확정 자리 유지.
    """
    import dataclasses

    from bledetect.alert import AlertParams

    from glasspipe.contract import LocationResult, SeatPosterior, SeatRef
    from glasspipe.track import TrackManager

    class LockLocator(FakeLocator):
        """트랙마다 첫 판정 때 트랙 첫 관측(first_obs) 이후 마지막 관측 수신기로 자리를 정하고 고정(첫 확정 고정 흉내)."""

        def __init__(self, room):
            super().__init__(room)
            self.locked = {}

        def decide(self, track, observations, t_ms):
            rel = [o for o in observations if track.first_obs_ms <= o.t_obs_ms < t_ms]
            if track.track_id not in self.locked:
                if not rel:
                    from glasspipe.contract import HoldReason
                    return LocationResult(track.track_id, t_ms, LocationState.HOLD,
                                          hold_reason=HoldReason.BELOW_THRESHOLD)
                self.locked[track.track_id] = rel[-1].receiver_id
            a = self.locked.get(track.track_id) == "OBS-B01"
            seat = SeatRef("P1", "seat-1", "1") if a else SeatRef("P2", "seat-2", "2")
            return LocationResult(track.track_id, t_ms, LocationState.CONFIRMED, last_obs_ms=track.last_obs_ms,
                                  seat=seat, seat_posterior=(SeatPosterior(seat, 0.9),), n_sensors_recent=2,
                                  fpmap_id="fp-1", threshold=0.85)

        def forget(self, track_id):
            self.locked.pop(track_id, None)
            super().forget(track_id)

    locs = []
    trk = TrackManager(AlertParams(k=1, n=1), target_gap_ms=30_000)   # 운영 번들 alert.json 과 같은 k1 n1
    eng, src, _, _, sink = make_engine(tmp_path, tracker=trk,
                                       locator=lambda r: locs.append(LockLocator(r)) or locs[-1])
    pat = "?P1" if target else None
    t = T0
    eng.start()
    try:
        def second(glass_rx):
            nonlocal t
            for u in range(t, t + 1000, 200):
                if glass_rx:
                    src.feed(dataclasses.replace(obs(GLASS, u, rx=glass_rx), name_pattern_id=pat))
                src.feed(obs(OTHER, u + 50))
            t += 1000
            eng.tick()
            assert wait_for(lambda: len(eng._jobs) == 0 and eng._job_started is None)

        for _ in range(6):
            second("OBS-B01")          # 자리 A
        for _ in range(35):
            second(None)               # 안경 끔
        for _ in range(6):
            second("OBS-B02")          # 자리 B
        ids = list(dict.fromkeys(e.source_event_id for e in sink.events))
        last = sink.events[-1]
        if target:
            assert len(ids) == 2, ids
            new_evs = [e for e in sink.events if e.source_event_id == ids[1]]
            assert new_evs[0].revision == 1                     # 새 사건(백엔드 CREATED → FE 새 알림)
            seated = [e for e in new_evs if e.seat_candidates]
            assert seated and seated[0].seat_candidates[0].seat_id == "seat-2"   # 자리 새로 판정
            assert last.seat_candidates[0].seat_id == "seat-2"
            assert ids[0] in locs[0].forgotten
            assert eng.counters["track_expired"] == 1 and eng.counters["track_created"] == 2
        else:
            assert len(ids) == 1, ids
            assert last.seat_candidates[0].seat_id == "seat-1"
            assert eng.counters["track_created"] == 1
    finally:
        eng.shutdown()
