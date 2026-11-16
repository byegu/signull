"""RestEventSink: 가짜 HTTP 서버로 재시도·4xx/5xx·타임아웃·revision 합침·빈도 제한·종료 저장."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from glasspipe.contract import (DataKind, EventDetection, EventLocation, HoldReason, LocationState, OutboundEvent,
                                SeatCandidate, Severity)
from glasspipe.sink import LogSink, RestEventSink

TOKEN = "s3cr3t-token-value"


def make_event(rev: int, *, track="trk-1", state=LocationState.HOLD, last_ms=1_700_000_010_000, seat="seat-a",
               session="101"):
    seats = {LocationState.HOLD: (), LocationState.UNAVAILABLE: None}.get(state, (SeatCandidate(seat, "1", 0.9),))
    return OutboundEvent(
        session_id=session, source_event_id=track, revision=rev, room_id="27", severity=Severity.SUSPICIOUS,
        signal_key="ble:" + track, first_observed_ms=1_700_000_000_000, last_observed_ms=last_ms,
        seat_candidates=seats,
        detection=EventDetection(model_id="lgbm", bundle_id="b1", max_raw_score=0.99, alert_started_ms=1_700_000_000_000),
        location=EventLocation(state=state, hold_reason=HoldReason.FEW_SENSORS if state is LocationState.HOLD else None),
        data_kind=DataKind.LIVE)


class FakeApi:
    """응답을 순서대로 돌려주는 가짜 api. script 원소: 상태코드 int 또는 ("sleep", 초, 코드)."""

    def __init__(self, script=None, default=200):
        self.script = list(script or [])
        self.default = default
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        api = self

        class H(BaseHTTPRequestHandler):
            def do_PUT(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n).decode("utf-8")
                with api.lock:
                    api.requests.append({"path": self.path, "body": json.loads(body),
                                         "auth": self.headers.get("Authorization")})
                    step = api.script.pop(0) if api.script else api.default
                if isinstance(step, tuple):
                    time.sleep(step[1])
                    step = step[2]
                payload = {"data": {"outcome": "CREATED"}} if step == 200 else {"code": "INVALID_REQUEST"}
                raw = json.dumps(payload).encode()
                try:
                    self.send_response(step)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def revisions(self):
        with self.lock:
            return [r["body"]["revision"] for r in self.requests]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def api():
    apis = []

    def make(script=None, default=200):
        a = FakeApi(script, default)
        apis.append(a)
        return a

    yield make
    for a in apis:
        a.close()


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def sink_for(a, tmp_path=None, **kw):
    kw.setdefault("backoff_initial_s", 0.05)
    kw.setdefault("backoff_max_s", 0.2)
    kw.setdefault("update_interval_s", 10.0)
    return RestEventSink(a.url, TOKEN, state_dir=tmp_path, **kw)


def test_success_path_and_body(api):
    a = api()
    s = sink_for(a)
    s.submit(make_event(1))
    assert wait_for(lambda: s.stats()["counts"].get("sent_ok") == 1)
    req = a.requests[0]
    assert req["path"] == "/internal/v1/sessions/101/events/trk-1"
    assert req["auth"] == "Bearer " + TOKEN
    assert "status" not in req["body"] and "fieldResult" not in req["body"]
    assert "seatCandidates" in req["body"]
    st = s.stats()
    assert st["outcomes"] == {"CREATED": 1}
    assert TOKEN not in json.dumps(st) and TOKEN not in repr(s)
    s.close(1)


def test_5xx_retries_then_succeeds_with_latest_only(api):
    a = api([503, 503, 200])
    s = sink_for(a)
    s.submit(make_event(1))
    assert wait_for(lambda: len(a.requests) >= 1)
    s.submit(make_event(2, state=LocationState.CONFIRMED))  # 그 사이 새 revision → 최신만 재전송
    assert wait_for(lambda: s.stats()["counts"].get("sent_ok") == 1)
    revs = a.revisions()
    assert revs[0] == 1 and set(revs[1:]) == {2}  # 1 은 새 revision 2 로 대체되어 다시 보내지 않음
    assert s.stats()["counts"]["retries"] >= 1
    s.close(1)


def test_400_and_409_not_retried(api):
    a = api([400, 409])
    s = sink_for(a)
    s.submit(make_event(1, track="trk-a"))
    s.submit(make_event(1, track="trk-b"))
    assert wait_for(lambda: s.stats()["counts"].get("dropped_4xx") == 2)
    time.sleep(0.3)
    assert len(a.requests) == 2
    assert s.ready
    s.close(1)


def test_401_not_retried_and_marks_unready(api):
    a = api([401])
    s = sink_for(a)
    s.submit(make_event(1))
    assert wait_for(lambda: not s.ready)
    assert s.not_ready_reason == "sink_auth_failed_401"
    time.sleep(0.3)
    assert len(a.requests) == 1
    s.submit(make_event(2, state=LocationState.CONFIRMED))  # 이후 성공하면 다시 준비
    assert wait_for(lambda: s.ready)
    s.close(1)


def test_404_bounded_retries(api):
    a = api(default=404)
    s = sink_for(a, max_404_attempts=3)
    s.submit(make_event(1))
    assert wait_for(lambda: s.stats()["counts"].get("dropped_404_exhausted") == 1)
    time.sleep(0.3)
    assert len(a.requests) == 3


def test_timeout_is_retried(api):
    a = api([("sleep", 0.6, 200), 200])
    s = sink_for(a, timeout_s=0.2)
    s.submit(make_event(1))
    assert wait_for(lambda: s.stats()["counts"].get("sent_ok") == 1)
    assert s.stats()["counts"]["timeouts"] >= 1
    s.close(1)


def test_network_error_retried_and_unready_after_failures():
    s = RestEventSink("http://127.0.0.1:1", None, backoff_initial_s=0.01, backoff_max_s=0.02,
                      unready_after_failures=3)
    s.submit(make_event(1))
    assert wait_for(lambda: not s.ready)
    assert s.not_ready_reason.startswith("sink_consecutive_failures")
    assert s.stats()["counts"]["network_errors"] >= 3
    s.close(0.1)


def test_revision_merge_and_stale_ignored(api):
    a = api([("sleep", 0.3, 200)], default=200)
    s = sink_for(a)
    s.submit(make_event(1, track="trk-x"))           # 전송 중(0.3 s)
    assert wait_for(lambda: len(a.requests) == 1)
    for r in (2, 3, 4):                               # 상태 변화 연속 → 대기 1건으로 합쳐짐
        s.submit(make_event(r, track="trk-x", state=[LocationState.CONFIRMED, LocationState.HOLD][r % 2]))
    s.submit(make_event(3, track="trk-x"))            # 낮은 revision 무시
    assert wait_for(lambda: s.stats()["counts"].get("sent_ok") == 2)
    assert a.revisions() == [1, 4]
    c = s.stats()["counts"]
    assert c["merged"] == 2 and c["stale_revision"] == 1
    s.close(1)


def test_same_state_throttled_but_state_change_immediate(api):
    a = api()
    s = sink_for(a, update_interval_s=0.6)
    s.submit(make_event(1, last_ms=1_700_000_010_000))
    assert wait_for(lambda: len(a.requests) == 1)
    s.submit(make_event(2, last_ms=1_700_000_011_000))   # 같은 상태 → 미룸
    s.submit(make_event(3, last_ms=1_700_000_012_000))   # 합쳐짐
    time.sleep(0.25)
    assert len(a.requests) == 1
    assert wait_for(lambda: len(a.requests) == 2, 2.0)   # 기한 뒤 최신 1건
    assert a.revisions() == [1, 3]
    t = time.time()
    s.submit(make_event(4, state=LocationState.CONFIRMED))  # 상태 변화 → 즉시
    assert wait_for(lambda: len(a.requests) == 3, 2.0)
    assert time.time() - t < 0.4
    assert s.stats()["counts"]["throttled"] >= 1
    s.close(1)


def test_outbox_overflow_drops_oldest(api):
    a = api(default=503)
    s = sink_for(a, max_entries=2, backoff_initial_s=5, backoff_max_s=5)
    for i in range(4):
        s.submit(make_event(1, track=f"trk-{i}"))
    st = s.stats()
    assert st["pending"] <= 2 + (1 if st["in_flight"] else 0)
    assert st["counts"]["dropped_overflow"] >= 1
    s.close(0.1)


def test_close_flushes_throttled_and_persists_rest(api, tmp_path):
    a = api()
    s = sink_for(a, tmp_path, update_interval_s=60)
    s.submit(make_event(1))
    assert wait_for(lambda: len(a.requests) == 1)
    s.submit(make_event(2, last_ms=1_700_000_020_000))  # 같은 상태 → 60 s 미룸
    s.close(2)                                          # 종료 시 즉시 보냄
    assert a.revisions() == [1, 2]
    assert not (tmp_path / "outbox.json").exists()

    down = api(default=503)
    s2 = sink_for(down, tmp_path, backoff_initial_s=10)
    s2.submit(make_event(5, track="trk-p"))
    s2.close(0.3)
    saved = json.loads((tmp_path / "outbox.json").read_text())
    assert [e["revision"] for e in saved["entries"]] == [5]
    assert TOKEN not in (tmp_path / "outbox.json").read_text()

    up = api()
    s3 = sink_for(up, tmp_path)                         # 다시 시작하면 복원·전송
    assert wait_for(lambda: up.revisions() == [5])
    assert s3.stats()["counts"]["persisted_restored"] == 1
    s3.close(1)


def test_submit_is_non_blocking(api):
    a = api([("sleep", 1.0, 200)])
    s = sink_for(a)
    t = time.time()
    for i in range(200):
        s.submit(make_event(i + 1, track=f"trk-{i % 20}", last_ms=1_700_000_010_000 + i))
    assert time.time() - t < 0.5
    s.close(0.1)


def test_log_sink_writes_lines(tmp_path):
    out = tmp_path / "events.jsonl"
    s = LogSink(path=out, update_interval_s=10)
    s.submit(make_event(1))
    s.submit(make_event(1, track="trk-2", state=LocationState.UNAVAILABLE))
    assert wait_for(lambda: s.lines == 2)
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    by = {x["path"].rsplit("/", 1)[1]: x["event"] for x in lines}
    assert by["trk-2"]["seatCandidates"] is None and by["trk-1"]["seatCandidates"] == []
    assert {x["path"].rsplit("/", 1)[1] for x in lines} == {"trk-1", "trk-2"}
    s.close(1)
