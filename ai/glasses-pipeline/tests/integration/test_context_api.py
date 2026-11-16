"""세션 문맥 안 B(계약 ar-1, active-rooms 폴링) 통합 시험.

- 가짜 api(`FakeService`)가 백엔드 ActiveRoomsService 와 같은 규칙으로 응답을 만든다(fixtures.fake_service.active_rooms_doc).
- 입력·탐지기는 합성(data_status=synthetic, ScriptedDetector). 배선 확인만이며 정확도 근거가 아니다.
"""
from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("glasspipe.context.service", reason="구현 모듈 없음: glasspipe.context.service")

from fixtures import synth  # noqa: E402
from fixtures.fake_service import FakeService, SessionRow, active_rooms_doc  # noqa: E402
from fixtures.fakes import ScriptedDetector  # noqa: E402
from glasspipe.context import parse_active_rooms  # noqa: E402
from inproc import SENSORS, Rig, rssi_at, scenario_batches, wait_sink_drained  # noqa: E402

START = 1_800_000_000_000
A1 = synth.tok("a", 1)
SNAP = {"layoutVersion": 3, "sensors": [{"nodeUid": s, "enabled": True} for s in SENSORS]
        + [{"nodeUid": "OBS-S5", "enabled": False}]}


# ----------------------------------------------------------------------------- (1) 응답 구조 대조

def test_backend_shaped_response_parses_exactly():
    """백엔드 규칙대로 만든 응답 → 파이썬 파서. ID 문자열, layoutVersion 정수/null, enabled 결정 규칙."""
    rows = [SessionRow(101, 27, snapshot=SNAP, data_kind="LIVE"),
            SessionRow(102, 28, state="STOPPING", data_kind="REPLAY",
                       snapshot={"layoutVersion": "x", "sensors": [
                           {"nodeUid": "T1"},                                         # enabled 없음 → true
                           {"nodeUid": "T2", "placement": {"enabled": False}},         # placement.enabled false
                           {"nodeUid": "T3", "enabled": True, "placement": {"enabled": False}},  # enabled 우선
                           {"nodeUid": ""}, {"enabled": True}]}),                      # 버려짐
            SessionRow(103, 29, state="STARTING", snapshot=None, started_at=None),     # sensor_node 대체
            SessionRow(104, 30, state="STOPPED", snapshot=SNAP)]                       # 대상 아님
    nodes = {29: [("U1", {"enabled": True}), ("U2", {"enabled": False}), ("U3", None), ("U4", {"enabled": "true"})]}
    doc = active_rooms_doc(rows, nodes)
    d = doc["data"]
    assert set(doc) == {"data", "meta"} and set(d) == {"version", "generatedAt", "rooms"}
    for r in d["rooms"]:
        assert set(r) == {"sessionId", "roomId", "state", "dataKind", "layoutVersion", "sensors", "startedAt"}
        assert isinstance(r["sessionId"], str) and isinstance(r["roomId"], str)
    version, ctxs = parse_active_rooms(json.loads(json.dumps(doc)))
    assert version == d["version"]
    by = {c.session_id: c for c in ctxs}
    assert set(by) == {"101", "102", "103"}
    assert by["101"].room_id == "27" and by["101"].layout_version == 3
    assert set(by["101"].sensor_uids) == set(SENSORS)            # OBS-S5 enabled=false 제외
    assert by["102"].layout_version is None                       # 정수 아님 → null
    assert set(by["102"].sensor_uids) == {"T1", "T3"}
    assert by["102"].data_kind is not None and by["102"].data_kind.value == "REPLAY"
    assert set(by["103"].sensor_uids) == {"U1"}                   # placement_json.enabled == true(불리언)만
    # version 은 내용만으로 정해진다(같은 내용 = 같은 값)
    assert active_rooms_doc(rows, nodes, now_iso="2030-01-01T00:00:00Z")["data"]["version"] == d["version"]


def test_same_sensor_in_two_active_rooms_not_routed():
    rows = [SessionRow(101, 27, snapshot=SNAP), SessionRow(102, 28, snapshot={"sensors": [{"nodeUid": "OBS-S1"}]})]
    with FakeService() as svc:
        svc.set_rows(rows)
        from glasspipe.context import ServiceContextProvider
        p = ServiceContextProvider(svc.base_url, svc.token, start=False)
        assert p.poll_once()
        assert p.resolve("OBS-S1", "GW-V1") is None and p.resolve("OBS-S2", "GW-V1").session_id == "101"
        assert p.status()["ambiguous_sensors"] == 1


# ----------------------------------------------------------------------------- (2) 블랙박스: 엔진

def _wait(pred, timeout=10.0, what=""):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.05)
    raise AssertionError(f"시간 초과: {what}")


def _ctx_version(rig):
    return rig.engine.status()["context"].get("version")


@pytest.fixture
def api_rig(tmp_path):
    with FakeService() as svc:
        svc.set_rows([SessionRow(101, 27, snapshot=SNAP, data_kind="SYNTHETIC")])
        rig = Rig(tmp_path, svc.base_url, [], detector=ScriptedDetector(), fpmaps={}, context_api=True)
        try:
            _wait(lambda: rig.engine.status()["context"].get("rooms") == 1, what="첫 active-rooms 동기화")
            yield rig, svc
        finally:
            rig.close()


def _batches(seconds, start=START, extra_sensor_obs=True, gw="GW-V1"):
    rx_ids = SENSORS + (["OBS-S5", "OBS-T1"] if extra_sensor_obs else [])
    rss = rssi_at("P2")
    rss.update({"OBS-S5": -60.0, "OBS-T1": -60.0})
    g, bs = scenario_batches([synth.glasses_like(A1, rss)], start, seconds, gw=gw, sensors=rx_ids)
    return g, bs


def test_routes_only_active_room_sensors(api_rig):
    rig, svc = api_rig
    det = rig.detector
    g, bs = _batches(40)
    rig.run_timeline({g.gateway_id: bs})
    wait_sink_drained(rig, svc)
    st = rig.engine.status()
    assert st["ingest"]["counts"].get("unknown_receiver", 0) > 0, "비활성(enabled=false)·다른 고사실 센서 관측이 라우팅됨"
    assert det.seen_rooms == {"101/27"}
    sids = {r.session_id for r in svc.ok_requests()}
    assert sids == {"101"}, sids
    assert st["context"]["error"] is None and st["context"]["source"] == "api"


def test_session_end_cleans_tracks_and_stops_events(api_rig):
    rig, svc = api_rig
    g, bs = _batches(60, extra_sensor_obs=False)
    rig.run_timeline({g.gateway_id: bs[:35]})
    wait_sink_drained(rig, svc)
    assert svc.ok_requests(), "세션 진행 중 사건이 없음"
    v0 = _ctx_version(rig)
    svc.set_rows([])                       # 세션 종료 → 목록에서 빠짐
    svc.sessions["101"] = {"room_id": "27", "state": "STOPPED"}
    _wait(lambda: _ctx_version(rig) not in (v0, None) and rig.engine.status()["context"]["rooms"] == 0,
          what="종료 반영")
    rig.engine.tick()
    rig.wait_idle()
    # 세션 종료 처리는 추론 스레드가 다음 루프(최대 약 0.5 s)에 한다 → 공개 status 의 track_events.expired 로 기다림
    _wait(lambda: rig.engine.status()["processing"]["track_events"].get("expired", 0) >= 1, timeout=5,
          what="세션 종료 뒤 트랙 만료")
    n_before = len(svc.requests)
    rig.run_timeline({g.gateway_id: bs[35:]})
    wait_sink_drained(rig, svc)
    st = rig.engine.status()
    te = st["processing"]["track_events"]
    assert te.get("expired", 0) >= 1, f"세션 종료 뒤 트랙 정리 흔적 없음: {te}"
    after = svc.requests[n_before:]
    assert after == [], f"세션 종료 뒤 사건 전송 {len(after)}건 (상태 {[r.status for r in after][:5]})"
    assert st["ingest"]["counts"].get("unknown_receiver", 0) > 0


def test_status_live_tracks_zero_after_session_end(api_rig):
    rig, svc = api_rig
    g, bs = _batches(40, extra_sensor_obs=False)
    rig.run_timeline({g.gateway_id: bs})
    assert rig.engine.status()["processing"]["live_tracks"] == 1
    v0 = _ctx_version(rig)
    svc.set_rows([])
    _wait(lambda: _ctx_version(rig) != v0, what="종료 반영")
    rig.engine.tick()
    _wait(lambda: rig.engine.status()["processing"]["track_events"].get("expired", 0) >= 1, timeout=5, what="만료")
    time.sleep(1.0)
    p = rig.engine.status()["processing"]
    assert p["live_tracks"] == 0, p  # D-06 회귀 확인
    assert p.get("rooms_ended", 0) >= 1, p


def test_session_replaced_events_go_to_new_session(api_rig):
    rig, svc = api_rig
    g, bs = _batches(80, extra_sensor_obs=False)
    rig.run_timeline({g.gateway_id: bs[:35]})
    wait_sink_drained(rig, svc)
    old_tracks = {r.source_event_id for r in svc.ok_requests() if r.session_id == "101"}
    assert old_tracks
    svc.sessions["101"] = {"room_id": "27", "state": "STOPPED"}
    v = svc.set_rows([SessionRow(103, 27, snapshot=SNAP, data_kind="SYNTHETIC")])
    _wait(lambda: _ctx_version(rig) == v, what="세션 교체 반영")
    rig.run_timeline({g.gateway_id: bs[35:]})
    wait_sink_drained(rig, svc)
    new = [r for r in svc.ok_requests() if r.session_id == "103"]
    assert new, "새 세션으로 사건이 가지 않음"
    assert {r.source_event_id for r in new}.isdisjoint(old_tracks), "옛 세션 트랙을 새 세션에 재사용"
    late_old = [r for r in svc.requests if r.session_id == "101" and r.t > new[0].t]
    assert late_old == [], f"교체 뒤에도 옛 세션으로 전송 {len(late_old)}건"


@pytest.mark.parametrize("failure", ["503", "401", "bad_json"])
def test_poll_failure_keeps_last_list_and_reports(api_rig, failure):
    rig, svc = api_rig
    g, bs = _batches(60, extra_sensor_obs=False)
    rig.run_timeline({g.gateway_id: bs[:20]})
    if failure == "503":
        svc.active_rooms_status = 503
    elif failure == "401":
        svc.token = "rotated-token"        # 분석기 토큰이 맞지 않게 됨
    else:
        svc.active_rooms_raw = b'{"data":{"rooms":"x"}}'
    gets = svc.active_rooms_gets
    _wait(lambda: svc.active_rooms_gets >= gets + 2, what="실패 폴링")
    _wait(lambda: rig.engine.status()["context"]["consecutive_failures"] >= 1, what="실패 계수")
    st = rig.engine.status()["context"]
    assert st["rooms"] == 1, "조회 실패에 직전 목록을 버림"
    if failure == "401":
        assert st["auth_error"] is True and st["error"] == "context_auth_error_401", st
    assert st["last_error"], st
    # 목록 유지 → 라우팅·탐지 계속 (401 이면 사건 PUT 도 401 이므로 사건 수는 보지 않는다)
    before = rig.engine.status()["ingest"]["obs_accepted"]
    rig.run_timeline({g.gateway_id: bs[20:]})
    assert rig.engine.status()["ingest"]["obs_accepted"] > before
    assert rig.engine.readiness()[0] or all(not r.startswith("context") for r in rig.engine.readiness()[1]["reasons"])


# ----------------------------------------------------------------------------- (2) 프로세스 모드

def test_process_mode_context_from_api_only(tmp_path):
    from conftest import python_has
    if not python_has("paho.mqtt.client"):
        pytest.skip("분석기 인터프리터에 paho-mqtt 없음 — GP_IT_PYTHON 으로 지정")
    from fixtures.fake_mqtt import FakeMqttBroker
    from procutil import Analyzer, base_env, count_of, make_bundle_root

    with FakeMqttBroker() as broker, FakeService() as svc:
        v = svc.set_rows([SessionRow(101, 27, snapshot=SNAP, data_kind="SYNTHETIC")])
        env = base_env(tmp_path, broker.port, svc.base_url, bundle_root=make_bundle_root(tmp_path, tamper="missing"),
                       sha="0" * 64, context=None, extra={"GLASSPIPE_CONTEXT_POLL_S": "0.5"})
        assert "GLASSPIPE_CONTEXT_FILE" not in env
        a = Analyzer(env, tmp_path / "ctx-api.log").start()
        try:
            assert a.wait_http(), a.log_text()[-3000:]
            code, st = a.wait_until("/status", lambda c, s: c == 200 and s["context"].get("version") == v, timeout=30)
            assert st["context"]["source"] == "api" and st["context"]["rooms"] == 1, st["context"]
            assert broker.wait_subscribed("signull/local/v1/gw/GW-V1/up", timeout=30)
            now = int(time.time() * 1000)
            g, bs = _batches(15, start=now - 20_000)
            for p in bs:
                broker.publish(g.topic, synth.encode(p))
            code, st = a.wait_until("/status", lambda c, s: s["ingest"]["obs_accepted"] > 0
                                    and count_of(s["ingest"]["counts"], "unknown_receiver") > 0, timeout=30)
            assert st["ingest"]["obs_accepted"] > 0 and st["ingest"]["counts"].get("unknown_receiver", 0) > 0, \
                st["ingest"]
            svc.token = "rotated"
            code, st = a.wait_until("/status", lambda c, s: s["context"].get("auth_error") is True, timeout=30)
            assert st["context"]["auth_error"] is True and st["context"]["rooms"] == 1
            assert "test-token" not in json.dumps(st) and "test-token" not in a.log_text()
        finally:
            a.stop()
