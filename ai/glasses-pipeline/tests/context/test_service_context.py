"""ServiceContextProvider(ar-1): 가짜 HTTP 서버로 폴링·version 무변경·실패 유지·401·observer 라우팅."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from glasspipe.config import GlasspipeConfig
from glasspipe.context import ServiceContextProvider, load_fpmap_map
from glasspipe.contract import ConfigError, ContextProvider, DataKind

TOKEN = "ctx-secret-token"


def room(sid="101", rid="27", sensors=(("OBS-B01", True), ("OBS-B02", True), ("OBS-B03", False)), lv=3, dk="LIVE"):
    return {"sessionId": sid, "roomId": rid, "state": "RUNNING", "dataKind": dk, "layoutVersion": lv,
            "sensors": [{"nodeUid": u, "enabled": e} for u, e in sensors], "startedAt": "2026-11-16T00:00:00.000Z"}


class FakeActiveRooms:
    def __init__(self):
        self.status = 200
        self.rooms = [room()]
        self.version = "v1"
        self.raw = None
        self.calls = 0
        self.auth = []
        api = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                api.calls += 1
                api.auth.append(self.headers.get("Authorization"))
                if self.path != "/internal/v1/analysis/active-rooms":
                    code, body = 404, b"{}"
                elif api.status != 200:
                    code, body = api.status, b'{"code":"X"}'
                else:
                    code = 200
                    body = api.raw if api.raw is not None else json.dumps(
                        {"data": {"version": api.version, "generatedAt": "x", "rooms": api.rooms}, "meta": {}}).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"


@pytest.fixture
def api():
    a = FakeActiveRooms()
    yield a
    a.srv.shutdown()
    a.srv.server_close()


def test_poll_parse_and_observer_routing(api):
    p = ServiceContextProvider(api.url, TOKEN, start=False, default_fpmap="fp-global", fpmap_by_room={"28": "fp-28"})
    assert isinstance(p, ContextProvider)
    assert p.status()["context_unsynced"] is True and p.status()["error"].startswith("context_unsynced")
    api.rooms = [room(), room("102", "28", (("OBS-C01", True),), lv=None, dk="REPLAY")]
    assert p.poll_once() is True
    r27, r28 = p.rooms()
    assert r27.sensor_uids == ("OBS-B01", "OBS-B02") and r27.layout_version == 3 and r27.data_kind is DataKind.LIVE
    assert r27.fpmap_id == "fp-global" and r28.fpmap_id == "fp-28" and r28.layout_version is None
    assert p.resolve("OBS-B01", "any-gateway") == r27        # gateway_id 는 보지 않음
    assert p.resolve("OBS-B03", "gw") is None                 # enabled=false
    assert p.resolve("OBS-C01", "gw") == r28
    assert api.auth[-1] == "Bearer " + TOKEN
    st = p.status()
    assert st["context_unsynced"] is False and st["error"] is None and st["rooms"] == 2
    assert TOKEN not in json.dumps(st) and TOKEN not in repr(p)


def test_same_version_no_change(api):
    p = ServiceContextProvider(api.url, TOKEN, start=False)
    assert p.poll_once() is True
    api.rooms = [room("999", "1")]                            # 내용이 달라도 version 같으면 무시(계약: version = 내용 해시)
    assert p.poll_once() is False
    assert p.rooms()[0].session_id == "101" and p.status()["counts"]["unchanged"] == 1
    api.version = "v2"
    assert p.poll_once() is True and p.rooms()[0].session_id == "999"


def test_failures_keep_last_list_and_401_flag(api):
    p = ServiceContextProvider(api.url, TOKEN, start=False, stale_warn_s=0.2)
    p.poll_once()
    api.status = 503
    assert p.poll_once() is False
    assert len(p.rooms()) == 1 and p.status()["consecutive_failures"] == 1 and p.status()["error"] is None
    time.sleep(0.3)
    p.poll_once()
    st = p.status()
    assert st["stale_warning"] is True and st["error"].startswith("context_stale")
    api.status = 401
    p.poll_once()
    assert p.status()["auth_error"] is True and p.status()["error"] == "context_auth_error_401"
    assert len(p.rooms()) == 1                                # 직전 목록 유지
    api.status = 200
    api.raw = b"not json"
    p.poll_once()
    assert p.status()["last_error"] == "bad_response" and len(p.rooms()) == 1
    api.raw = None
    p.poll_once()
    assert p.status()["error"] is None and p.status()["auth_error"] is False


def test_network_failure_before_sync():
    p = ServiceContextProvider("http://127.0.0.1:1", None, start=False, timeout_s=0.5)
    p.poll_once()
    st = p.status()
    assert st["context_unsynced"] and st["rooms"] == 0 and st["last_error"].startswith("network")


def test_ambiguous_sensor_not_routed(api):
    api.rooms = [room(), room("102", "28", (("OBS-B01", True), ("OBS-C01", True)))]
    p = ServiceContextProvider(api.url, None, start=False)
    p.poll_once()
    assert p.resolve("OBS-B01", "gw") is None and p.resolve("OBS-C01", "gw").room_id == "28"
    assert p.status()["ambiguous_sensors"] == 1


def test_background_polling_thread(api):
    p = ServiceContextProvider(api.url, None, poll_s=0.05)
    try:
        end = time.time() + 3
        while time.time() < end and api.calls < 3:
            time.sleep(0.02)
        assert api.calls >= 3 and len(p.rooms()) == 1
    finally:
        p.close()


def test_config_context_source_and_fpmap_map(tmp_path):
    base = {"GLASSPIPE_ENV": "dev"}
    assert GlasspipeConfig.from_env(base).context_source == "file"
    assert GlasspipeConfig.from_env({**base, "GLASSPIPE_API_BASE_URL": "http://api:8080"}).context_source == "api"
    c = GlasspipeConfig.from_env({**base, "GLASSPIPE_API_BASE_URL": "http://api:8080",
                                  "GLASSPIPE_CONTEXT_FILE": "/config/c.json", "GLASSPIPE_CONTEXT_POLL_S": "2"})
    assert c.context_source == "file" and c.context_poll_s == 2.0      # 파일을 명시하면 파일 우선
    with pytest.raises(ConfigError, match="CONTEXT_SOURCE=api"):
        GlasspipeConfig.from_env({**base, "GLASSPIPE_CONTEXT_SOURCE": "api"})
    with pytest.raises(ConfigError):
        GlasspipeConfig.from_env({**base, "GLASSPIPE_CONTEXT_SOURCE": "mqtt"})
    f = tmp_path / "m.json"
    f.write_text('{"27": "fp-27"}')
    assert load_fpmap_map(f) == {"27": "fp-27"}
    f.write_text('{"27": 1}')
    with pytest.raises(ConfigError):
        load_fpmap_map(f)


def test_default_context_factory_uses_api(api, tmp_path):
    from glasspipe.app import _default_context

    f = tmp_path / "m.json"
    f.write_text('{"27": "fp-27"}')
    cfg = GlasspipeConfig(env="dev", api_base_url=api.url, fpmap_map_file=f, context_poll_s=0.05, state_dir=tmp_path)
    p = _default_context(cfg)
    try:
        end = time.time() + 3
        while time.time() < end and not p.rooms():
            time.sleep(0.02)
        assert isinstance(p, ServiceContextProvider) and p.rooms()[0].fpmap_id == "fp-27"
    finally:
        p.close()
