"""python3 -m unittest discover -s infra/sensor-forwarder"""
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent import (HEADER, SETUP_COMMANDS, Agent, file_logger, setup_commands, Tracker, load_config, mqtt_config_error, mqtt_manual, mqtt_username,
                   parse_header, parse_instant, refresh_delay, save_config)

NODES = {"OBS-B01": "S1", "OBS-B02": "S2"}
_APPDATA = tempfile.TemporaryDirectory()


def setUpModule():
    # 자동 발급 모드는 시작할 때 device_key 를 설정 파일에 저장한다 — 실제 사용자 폴더에 쓰지 않게 임시 폴더로
    os.environ["APPDATA"] = _APPDATA.name


def tearDownModule():
    _APPDATA.cleanup()


def datagram(oid: str, boot: int = 7, seq: int = 1, body: bytes = b'{"type":"hb"}\n') -> bytes:
    o = oid.encode()
    return HEADER.pack(b"AG", 1, 0, boot, seq, 1, len(body), len(o)) + o + body


class HeaderTest(unittest.TestCase):
    def test_parses_observer_boot_seq_only(self):
        self.assertEqual(parse_header(datagram("OBS-B01", 9, 42)), ("OBS-B01", 9, 42))

    def test_rejects_other_packets(self):
        self.assertIsNone(parse_header(b"hello"))
        self.assertIsNone(parse_header(b"XX" + datagram("OBS-B01")[2:]))
        bad_ver = bytearray(datagram("OBS-B01")); bad_ver[2] = 9
        self.assertIsNone(parse_header(bytes(bad_ver)))
        self.assertIsNone(parse_header(datagram("OBS-B01")[:HEADER.size + 3]))

    def test_accepts_every_decoder_version(self):
        """0.5.8-net 상세 확장(ver 3) 센서도 받아야 한다 — 머리말 버전 표가 net_decode 와 같은지."""
        import agent
        import net_decode
        self.assertEqual(agent.VERSIONS, net_decode.VERSIONS)
        for ver in net_decode.VERSIONS:
            d = bytearray(datagram("OBS-B01", 9, 42)); d[2] = ver
            self.assertEqual(parse_header(bytes(d)), ("OBS-B01", 9, 42))


class TrackerTest(unittest.TestCase):
    def test_states_by_age_and_restart_detection(self):
        t = Tracker(NODES, 3, 10)
        self.assertTrue(t.on_datagram("OBS-B01", 1, ("1.2.3.4", 5), 100.0))
        self.assertFalse(t.on_datagram("OBS-B01", 1, ("1.2.3.4", 5), 100.5))
        self.assertTrue(t.on_datagram("OBS-B01", 2, ("1.2.3.4", 5), 101.0))  # 재부팅 → 다시 START
        self.assertEqual(t.status("OBS-B01", 103.0)[0], "ONLINE")
        self.assertEqual(t.status("OBS-B01", 105.0)[0], "DELAYED")
        self.assertEqual(t.status("OBS-B01", 112.0)[0], "OFFLINE")
        self.assertEqual(t.status("OBS-B02", 100.0), ("OFFLINE", None, None))

    def test_report_only_configured_nodes_and_shutdown_offline(self):
        t = Tracker(NODES, 3, 10)
        t.on_datagram("OBS-B01", 1, ("a", 1), 100.0, wall=1_794_450_000.0)
        t.on_datagram("OBS-B05", 1, ("b", 1), 100.0)
        r = t.report(100.5, 1_794_450_000.5)
        self.assertEqual([(n["nodeUid"], n["status"]) for n in r["nodes"]], [("OBS-B01", "ONLINE"), ("OBS-B02", "OFFLINE")])
        self.assertTrue(r["nodes"][0]["lastReceivedAt"].startswith("2026-11-12T"))  # 벽시계로 보고
        self.assertTrue(all(n["status"] == "OFFLINE" for n in t.report(100.5, 1.0, all_offline=True)["nodes"]))

    def test_age_uses_monotonic_not_wall_clock(self):
        t = Tracker(NODES, 3, 10)
        t.on_datagram("OBS-B01", 1, ("a", 1), 50.0, wall=9_999_999_999.0)  # 벽시계가 크게 틀어져도
        self.assertEqual(t.status("OBS-B01", 51.0)[:2], ("ONLINE", 1.0))


class SetupLimitTest(unittest.TestCase):
    def test_one_setup_per_sensor_and_gap(self):
        agent = Agent({**load_config(Path("/nonexistent")), "nodes": dict(NODES), "min_setup_gap_s": 5}, log=lambda m: None)
        sent = []
        agent.send_setup = lambda oid, addr: sent.append(oid)  # 스레드 안에서 부름
        self.assertTrue(agent.request_setup("OBS-B01", ("a", 1)))
        time.sleep(0.05)
        self.assertFalse(agent.request_setup("OBS-B01", ("a", 1)))  # 간격 안 — 흉내 낸 boot_id 연타
        self.assertTrue(agent.request_setup("OBS-B02", ("b", 1)))   # 다른 센서는 따로
        time.sleep(0.05)
        self.assertEqual(sorted(sent), ["OBS-B01", "OBS-B02"])


class PortConflictTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(socket, "SO_EXCLUSIVEADDRUSE"), "Windows 전용")
    def test_fails_when_other_program_holds_specific_address(self):
        other = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)   # 남아 있는 win_relay 처럼 특정 주소로 잡음
        other.bind(("127.0.0.1", 0))
        try:
            agent = Agent({**load_config(Path("/nonexistent")), "listen_port": other.getsockname()[1]}, log=lambda m: None)
            with self.assertRaises(OSError):
                agent.open_socket()
        finally:
            other.close()


class ConfigTest(unittest.TestCase):
    def test_saves_and_loads_with_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "Signull" / "sensor-agent.json"
            self.assertEqual(load_config(p)["listen_port"], 7777)
            save_config({**load_config(p), "name": "감독관", "code": "ABCD1234"}, p)
            self.assertEqual(load_config(p)["code"], "ABCD1234")
            save_config({**load_config(p), "nodes": {"OBS-B01": "S1", "OBS-B02": "S2", "OBS-B03": "S3", "OBS-B04": "S4"}}, p)
            self.assertEqual(load_config(p)["nodes"]["OBS-B03"], "B3")  # 예전 기본 이름은 새 이름으로


class MqttConfigTest(unittest.TestCase):
    def test_off_by_default_and_partial_settings_merge(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sensor-agent.json"
            self.assertFalse(mqtt_manual(load_config(p)))      # 기본은 자동 발급
            p.write_text(json.dumps({"mqtt": {"host": "broker.example", "gateway_id": "OBS-GW-1"}}), encoding="utf-8")
            cfg = load_config(p)
            self.assertTrue(mqtt_manual(cfg))
            self.assertEqual((cfg["mqtt"]["port"], cfg["mqtt"]["tls"], cfg["mqtt"]["env"]), (8883, True, "dev"))

    def test_config_errors(self):
        ok = {"host": "b", "port": 8883, "env": "dev", "gateway_id": "OBS-GW-1", "password": "secret-pw"}
        self.assertIsNone(mqtt_config_error(ok))
        self.assertIsNone(mqtt_config_error({"host": ""}))   # 꺼짐
        for bad in ({"gateway_id": "a/b"}, {"env": "stage"}, {"port": "x"}, {"port": 0}):
            with self.subTest(bad=bad):
                msg = mqtt_config_error({**ok, **bad})
                self.assertTrue(msg)
                self.assertNotIn("secret-pw", msg)

    def test_empty_username_uses_gateway_id(self):
        m = {"host": "b", "port": 8883, "env": "dev", "gateway_id": "OBS-GW-1", "username": "", "password": "secret-pw"}
        self.assertEqual(mqtt_username(m), "OBS-GW-1")
        self.assertIsNone(mqtt_config_error(m))
        self.assertIsNone(mqtt_config_error({**m, "username": "OBS-GW-1"}))

    def test_username_mismatch_turns_mqtt_off(self):
        """브로커 ACL(%u=게이트웨이 ID) 때문에 다르면 발행이 계속 막히므로 켜지 않고 이유를 화면·로그에 남긴다."""
        m = {"host": "127.0.0.1", "port": 8883, "env": "dev", "gateway_id": "OBS-GW-1", "username": "gw-other",
             "password": "secret-pw"}
        msg = mqtt_config_error(m)
        self.assertIn("사용자명", msg)
        self.assertNotIn("secret-pw", msg)
        logs = []
        a = Agent({**load_config(Path("/nonexistent")), "mqtt": m}, log=logs.append)
        a.start_gateway()
        self.assertIsNone(a.gateway)
        self.assertEqual(a.mqtt_status(), {"connected": False, "error": msg})
        self.assertTrue(any(msg in line for line in logs))
        self.assertFalse(any("secret-pw" in line for line in logs))

    def test_mqtt_modules_not_imported_when_off(self):
        """J-7: 관측 전송이 켜지기 전(수동 설정 없음·자격 증명 받기 전)에는 MQTT 모듈을 불러오지 않는다."""
        code = ("import sys; from pathlib import Path; from agent import Agent, load_config;"
                "a = Agent(load_config(Path('/nonexistent')), log=lambda m: None); a.start_gateway();"
                "print(sorted(m for m in ('gateway_publish', 'net_decode', 'mqtt_lite') if m in sys.modules), a.gateway)")
        out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent, capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "[] None", out.stderr)


class FakeService:
    """감독관 로그인·/me·고사실·상태 보고를 흉내 내는 서버."""

    def __init__(self, rooms=(("1", "연동 테스트 A실"),), code="ABCD1234"):
        self.rooms, self.code = dict(rooms), code
        self.reports, self.logins, self.lock = [], 0, threading.Lock()
        self.expire_next = False   # 다음 보고를 401(토큰 만료)로 돌려준다
        # MQTT 자격 증명 발급(207). cred(n번째 호출) → (상태, data). None 이면 404(서버에 아직 없음)
        self.cred = None
        self.cred_calls: list[dict] = []
        # 고사실 센서 목록(GET /sensors?roomId=). None 이면 404 → 프로그램은 설정 파일 목록을 그대로 쓴다
        self.sensors: list[dict] | None = None
        self.sensor_queries: list[str] = []
        # 감독관 확인 단축키(229). 받은 (경로, Authorization). 서버처럼 확정 자리를 토글하고, manual_status 가 있으면 그 상태로 거절
        self.manual_calls: list[tuple[str, str]] = []
        self.manual_status: int | None = None
        self.manual_active: str | None = None
        fake = self

        class H(BaseHTTPRequestHandler):
            def reply(self, status, data=None):
                out = json.dumps({"data": data}).encode() if data is not None else b""
                self.send_response(status); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

            def body(self):
                return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")

            def authed(self):
                return self.headers.get("Authorization") == f"Bearer tok{fake.logins}"

            def do_POST(self):
                m = re.fullmatch(r"/api/v1/rooms/([^/]+)/manual-detections/([^/]+)", self.path)
                if m:
                    if fake.expire_next or not self.authed():
                        fake.expire_next = False
                        return self.reply(401)
                    with fake.lock:
                        fake.manual_calls.append((self.path, self.headers.get("Authorization")))
                        if fake.manual_status:
                            return self.reply(fake.manual_status)
                        label, prev = urllib.parse.unquote(m.group(2)).upper(), fake.manual_active
                        outcome = "CANCELLED" if prev == label else "SWITCHED" if prev else "CONFIRMED"
                        fake.manual_active = None if outcome == "CANCELLED" else label
                    return self.reply(200, {"outcome": outcome, "eventId": "5", "sessionId": "11", "roomId": m.group(1),
                                            "seatId": f"s-{label.lower()}", "seatLabel": label, "previousSeatLabel": prev,
                                            "activeSeatLabel": fake.manual_active, "delivered": 0 if outcome == "CANCELLED" else 1})
                b = self.body()
                if self.path == "/api/v1/auth/proctor/login":
                    with fake.lock:
                        fake.logins += 1
                    if b == {"name": "감독관", "personalCode": fake.code}:
                        return self.reply(200, {"accessToken": f"tok{fake.logins}"})
                    return self.reply(401)
                m = re.fullmatch(r"/api/v1/rooms/([^/]+)/sensor-gateway-credentials", self.path)
                if m:
                    with fake.lock:
                        fake.cred_calls.append({"room": m.group(1), "body": b, "auth": self.headers.get("Authorization"),
                                                "at": time.monotonic()})
                        n = len(fake.cred_calls)
                    if not self.authed():
                        return self.reply(401)
                    if fake.cred is None:
                        return self.reply(404)
                    status, data = fake.cred(n)
                    return self.reply(status, data)
                self.reply(404)

            def do_GET(self):
                if not self.authed():
                    return self.reply(401)
                m = re.fullmatch(r"/api/v1/rooms/([^/]+)/manual-detections", self.path)
                if m:
                    if fake.manual_status:
                        return self.reply(fake.manual_status)
                    return self.reply(200, {"sessionId": "11", "roomId": m.group(1), "activeSeatLabel": fake.manual_active})
                if self.path == "/api/v1/me":
                    return self.reply(200, {"roomIds": list(fake.rooms)})
                if self.path.startswith("/api/v1/sensors?"):
                    with fake.lock:
                        fake.sensor_queries.append(self.path)
                    if fake.sensors is None:
                        return self.reply(404)
                    if "cursor=p2" in self.path:   # 두 번째 쪽: 페이지 넘김 확인
                        return self.reply(200, {"items": fake.sensors[2:], "nextCursor": None})
                    more = len(fake.sensors) > 2
                    return self.reply(200, {"items": fake.sensors[:2], "nextCursor": "p2" if more else None})
                rid = self.path.rsplit("/", 1)[-1]
                self.reply(200, {"roomId": rid, "name": fake.rooms[rid]})

            def do_PUT(self):
                b = self.body()
                if fake.expire_next or not self.authed():
                    fake.expire_next = False
                    return self.reply(401)
                with fake.lock:
                    fake.reports.append((self.path, b))
                self.reply(200, {"updated": [n["nodeUid"] for n in b["nodes"]], "unknown": []})

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)   # 느린 발급 응답이 보고를 막지 않게
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"

    def close(self):
        self.http.shutdown()


def agent_for(fake: FakeService, config_file: Path | None = None, log=lambda m: None, **extra) -> Agent:
    cfg = {**load_config(Path("/nonexistent")), "service": fake.url, "name": "감독관", "code": "ABCD1234", "nodes": dict(NODES), **extra}
    return Agent(cfg, log=log, config_file=config_file)


def sensor(uid, label, enabled=True):
    return {"nodeId": "1", "nodeUid": uid, "label": label, "placement": {"x": 1, "y": 1, "enabled": enabled}}


class RoomSensorSyncTest(unittest.TestCase):
    """웹 센서·구역 지정에서 정한 "사용" 센서를 프로그램이 따른다."""

    def setUp(self):
        self.fake = FakeService()
        self.addCleanup(self.fake.close)

    def test_follows_used_sensors_across_pages_and_saves(self):
        self.fake.sensors = [sensor("OBS-B01", "B1"), sensor("OBS-B02", "B2", enabled=False),
                             sensor("OBS-B03", "B3"), {"nodeId": "9", "nodeUid": "OBS-B05", "label": "B5", "placement": None}]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sensor-agent.json"
            agent = agent_for(self.fake, config_file=path)
            agent.report_once()
            self.assertEqual(agent.tracker.nodes, {"OBS-B01": "B1", "OBS-B03": "B3", "OBS-B05": "B5"})
            self.assertTrue(any("roomId=1" in q and "cursor=p2" in q for q in self.fake.sensor_queries))
            self.assertEqual([n["nodeUid"] for n in self.fake.reports[-1][1]["nodes"]], ["OBS-B01", "OBS-B03", "OBS-B05"])
            self.assertEqual(load_config(path)["nodes"], {"OBS-B01": "B1", "OBS-B03": "B3", "OBS-B05": "B5"})

    def test_rechecks_after_interval_and_on_room_change(self):
        self.fake.sensors = [sensor("OBS-B01", "B1")]
        agent = agent_for(self.fake, sensor_sync_s=3600)
        agent.report_once()
        self.fake.sensors = [sensor("OBS-B01", "B1"), sensor("OBS-B03", "B3")]   # 웹에서 3번 추가
        agent.report_once()
        self.assertEqual(list(agent.tracker.nodes), ["OBS-B01"])                 # 주기 전에는 그대로
        agent.next_sync = 0.0
        agent.report_once()
        self.assertEqual(list(agent.tracker.nodes), ["OBS-B01", "OBS-B03"])
        self.fake.rooms["2"] = "B실"
        self.fake.sensors = [sensor("OBS-B04", "B4")]
        agent.choose_room("2")
        agent.report_once()                                                      # 고사실이 바뀌면 바로
        self.assertEqual(list(agent.tracker.nodes), ["OBS-B04"])
        self.assertEqual(self.fake.reports[-1][0], "/api/v1/rooms/2/sensor-heartbeats")

    def test_keeps_list_when_server_list_unavailable(self):
        agent = agent_for(self.fake)          # 서버 목록 404
        agent.report_once()
        self.assertEqual(agent.tracker.nodes, NODES)
        self.assertEqual([n["nodeUid"] for n in self.fake.reports[-1][1]["nodes"]], list(NODES))

    def test_no_used_sensor_skips_report(self):
        self.fake.sensors = [sensor("OBS-B01", "B1", enabled=False)]
        agent = agent_for(self.fake)
        agent.report_once()
        self.assertEqual(agent.tracker.nodes, {})
        self.assertEqual(self.fake.reports, [])
        self.assertTrue(agent.server["ok"])
        self.assertIn("사용하는 센서가 없어요", agent.server["message"])

    def test_newly_added_sensor_gets_setup(self):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0)); port = probe.getsockname()[1]; probe.close()
        self.fake.sensors = [sensor("OBS-B03", "B3")]
        agent = agent_for(self.fake, listen_port=port, report_s=0.1)
        agent.start()
        self.addCleanup(agent.shutdown)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(2)
        self.addCleanup(s.close)
        deadline = time.monotonic() + 5
        while "OBS-B03" not in agent.tracker.nodes and time.monotonic() < deadline:
            time.sleep(0.05)
        s.sendto(datagram("OBS-B03"), ("127.0.0.1", port))   # 설정 파일에 없던 센서도 서버 목록에 있으면 시작시킨다
        self.assertEqual([s.recvfrom(100)[0].decode().strip() for _ in SETUP_COMMANDS], list(SETUP_COMMANDS))



class ManualConfirmTest(unittest.TestCase):
    """감독관 확인 단축키(S15P31B104-229): 숫자 키 → 그 고사실 배치 좌석으로 확정 사건."""

    def setUp(self):
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        self.logs: list[str] = []
        self.agent = agent_for(self.fake, log=self.logs.append)

    def test_default_keys_map_to_test01_room1_seats(self):
        self.assertEqual(load_config(Path("/nonexistent"))["hotkey_seats"], {"1": "A1", "2": "A2", "3": "B2", "4": "B1"})
        for key, seat in (("1", "A1"), ("2", "A2"), ("3", "B2"), ("4", "B1")):
            self.assertTrue(self.agent.confirm_seat(key, background=False))
            self.assertEqual(self.fake.manual_calls[-1][0], f"/api/v1/rooms/1/manual-detections/{seat}")
        self.assertFalse(self.agent.confirm_seat("5", background=False))   # 매핑 없는 키는 보내지 않는다
        self.assertEqual(len(self.fake.manual_calls), 4)

    def test_same_key_cancels_other_key_switches(self):
        self.agent.confirm_seat("1", background=False)
        self.assertEqual(self.agent.manual["active"], "A1")
        self.assertIn("A1 자리 확정 · 알림 보냄", self.agent.manual["message"])
        self.agent.confirm_seat("3", background=False)                       # 다른 자리: 바꿔서 고정
        self.assertEqual(self.agent.manual["active"], "B2")
        self.assertIn("A1 → B2 자리로 바꿔 확정", self.agent.manual["message"])
        self.agent.confirm_seat("3", background=False)                       # 같은 자리: 취소 → 측정 모드
        self.assertIsNone(self.agent.manual["active"])
        self.assertIn("B2 확정 취소 · 측정 모드로 돌아감", self.agent.manual["message"])
        self.agent.confirm_seat("3", background=False)                       # 취소 뒤 다시 누르면 다시 확정
        self.assertEqual(self.agent.manual["active"], "B2")
        self.assertTrue(any("[확정] B2 outcome=CANCELLED" in m for m in self.logs))
        self.assertFalse(any("tok" in m or "ABCD1234" in m for m in self.logs))

    def test_follows_server_state_after_restart(self):
        self.fake.manual_active = "A2"                                     # 창을 닫기 전 확정해 둔 자리
        self.assertFalse(self.agent.manual["known"])
        self.agent.report_once()
        self.assertEqual((self.agent.manual["known"], self.agent.manual["active"]), (True, "A2"))
        self.agent.confirm_seat("2", background=False)                       # 서버 기준으로 같은 자리 → 취소
        self.assertIsNone(self.agent.manual["active"])
        self.fake.manual_active = "B1"                                     # 다른 노트북에서 바꿈
        self.agent.sync_manual(force=True)
        self.assertEqual(self.agent.manual["active"], "B1")
        self.assertTrue(any("서버 상태 반영: 측정 모드 → B1" in m for m in self.logs))
        self.fake.manual_status = 409                                      # 진행 중 시험 없음 → 확정 없음
        self.agent.sync_manual(force=True)
        self.assertIsNone(self.agent.manual["active"])

    def test_relogins_once_on_expired_token(self):
        self.agent.report_once()
        self.fake.expire_next = True
        self.agent.confirm_seat("2", background=False)
        self.assertTrue(self.agent.manual["ok"], self.agent.manual)
        self.assertEqual(self.fake.logins, 2)                                    # 만료 401 뒤 한 번 다시 로그인
        self.assertEqual([a for _, a in self.fake.manual_calls], ["Bearer tok2"])

    def test_explains_server_refusals_and_keeps_state(self):
        self.agent.confirm_seat("1", background=False)
        for status, words in ((409, "진행 중인 시험"), (404, "배치에 B1 자리가 없어요"), (403, "권한이 없어요")):
            self.fake.manual_status = status
            self.agent.confirm_seat("4", background=False)
            self.assertFalse(self.agent.manual["ok"])
            self.assertIn(words, self.agent.manual["message"])
            self.assertEqual(self.agent.manual["active"], "A1")              # 실패는 상태를 바꾸지 않는다
        self.assertTrue(any("[확정] B1 실패 HTTP 409" in m for m in self.logs))

    def test_ignores_keys_while_sending_and_bad_mapping(self):
        self.agent.manual_busy = True
        self.assertTrue(self.agent.confirm_seat("1", background=False))
        self.assertEqual(self.fake.manual_calls, [])
        self.agent.manual_busy = False
        self.agent.cfg["hotkey_seats"] = {"1": "", "2": 3, "77": "A1", "9": "C3"}
        self.assertEqual(self.agent.hotkey_seats(), {"9": "C3"})


class SetupCommandsTest(unittest.TestCase):
    """센서 설정 명령: 기본은 X01 안경 이름 패턴을 걸고, 비면 NAMEPAT 을 비워 이전 값을 지운다."""

    def test_default_sets_glasses_name_pattern(self):
        self.assertEqual(SETUP_COMMANDS, ("STOP", "FILTER ALL", "DETAIL OFF", "NAMEPAT x01", "START"))
        self.assertEqual(load_config(Path("/nonexistent/agent.json"))["name_patterns"], ["x01"])

    def test_patterns_are_normalized_and_bad_ones_dropped(self):
        self.assertEqual(setup_commands([" X01 ", "a,b", "heycyan", "", "x" * 24])[3], "NAMEPAT x01,heycyan")
        self.assertEqual(setup_commands(["p1", "p2", "p3", "p4", "p5"])[3], "NAMEPAT p1,p2,p3,p4")

    def test_empty_patterns_clear_previous(self):
        self.assertEqual(setup_commands([])[3], "NAMEPAT")


class AgentEndToEndTest(unittest.TestCase):
    """가짜 센서(UDP)와 가짜 서버(HTTP)로 START 전송·감독관 로그인·서버 보고·종료 처리를 확인한다."""

    def test_sensor_to_server(self):
        fake = FakeService()
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0)); port = probe.getsockname()[1]; probe.close()
        agent = agent_for(fake, listen_port=port, report_s=0.2, keepalive_s=0.5)
        agent.start()
        sensor = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sensor.settimeout(1)
        stranger = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); stranger.settimeout(0.8)
        try:
            stranger.sendto(datagram("OBS-B09"), ("127.0.0.1", port))  # 설정 안 한 ID: 명령을 받지 않는다
            with self.assertRaises(socket.timeout):
                stranger.recvfrom(100)
            sensor.sendto(datagram("OBS-B01"), ("127.0.0.1", port))
            got = [sensor.recvfrom(100)[0].decode().strip() for _ in SETUP_COMMANDS]
            self.assertEqual(got, list(SETUP_COMMANDS))
            sensor.sendto(datagram("OBS-B01", seq=2), ("127.0.0.1", port))
            self.assertEqual(sensor.recvfrom(100)[0], b"START\n")  # keepalive 재전송
            sensor.sendto(datagram("OBS-B01", seq=3), ("127.0.0.1", port))
            time.sleep(0.3)
            with fake.lock:
                path, body = fake.reports[-1]
            self.assertEqual(path, "/api/v1/rooms/1/sensor-heartbeats")  # 배정 고사실 하나 → 자동 선택
            self.assertEqual({n["nodeUid"]: n["status"] for n in body["nodes"]}, {"OBS-B01": "ONLINE", "OBS-B02": "OFFLINE"})
            self.assertTrue(agent.server["ok"])
            self.assertEqual(agent.room_name, "연동 테스트 A실")
            self.assertEqual(fake.logins, 1)
            agent.shutdown()
            self.assertFalse(agent.report_thread.is_alive())  # 보고 스레드를 먼저 끝내고 OFFLINE
            msgs = []
            while True:
                try:
                    msgs.append(sensor.recvfrom(100)[0])
                except socket.timeout:
                    break
            self.assertIn(b"STOP\n", msgs)
            with fake.lock:
                self.assertTrue(all(n["status"] == "OFFLINE" for n in fake.reports[-1][1]["nodes"]))
            n = len(fake.reports)
            time.sleep(0.5)
            self.assertEqual(len(fake.reports), n)  # 종료 뒤 늦은 보고 없음
        finally:
            sensor.close(); stranger.close(); fake.close()

    def test_wrong_code_is_shown_and_not_retried(self):
        fake = FakeService(code="FFFF0000")
        agent = agent_for(fake)
        try:
            for _ in range(3):
                agent.report_once()
            self.assertFalse(agent.server["ok"])
            self.assertIn("접속 코드", agent.server["message"])
            self.assertEqual(fake.logins, 1)   # 로그인 시도 제한에 걸리지 않게 다시 입력할 때까지 멈춘다
            fake.code = "ABCD1234"
            agent.set_credentials(fake.url, "감독관", "ABCD1234")
            agent.report_once()
            self.assertTrue(agent.server["ok"])
        finally:
            fake.close()

    def test_expired_token_relogs_in(self):
        fake = FakeService()
        agent = agent_for(fake)
        try:
            agent.report_once()
            fake.expire_next = True
            agent.report_once()
            self.assertEqual(agent.server["message"], "다시 로그인하는 중")
            agent.report_once()
            self.assertTrue(agent.server["ok"])
            self.assertEqual(fake.logins, 2)
        finally:
            fake.close()

    def test_several_rooms_wait_for_choice(self):
        fake = FakeService(rooms=(("1", "A실"), ("2", "B실")))
        agent = agent_for(fake)
        try:
            agent.report_once()
            self.assertEqual(agent.rooms, [("1", "A실"), ("2", "B실")])
            self.assertEqual(fake.reports, [])
            agent.choose_room("2")
            agent.report_once()
            self.assertEqual(fake.reports[-1][0], "/api/v1/rooms/2/sensor-heartbeats")
            self.assertEqual(agent.room_name, "B실")
        finally:
            fake.close()


class AgentMqttTest(unittest.TestCase):
    """MQTT 를 켰을 때: 데이터그램 → 기록·up 발행, heartbeat 는 브로커와 무관하게 계속."""

    def setUp(self):
        from test_mqtt_lite import FakeBroker
        self.broker = FakeBroker()
        self.addCleanup(self.broker.stop)
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]; probe.close()

    def agent(self, broker_port: int) -> Agent:
        mqtt = {"host": "127.0.0.1", "port": broker_port, "tls": False, "env": "local", "gateway_id": "OBS-GW-T",
                "username": "", "password": "pw-test"}
        return agent_for(self.fake, listen_port=self.port, report_s=0.2, mqtt=mqtt, record_dir=self.tmp.name)

    def test_datagram_recorded_and_published(self):
        agent = self.agent(self.broker.port)
        agent.start()
        sensor = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sensor.settimeout(1)
        try:
            body = b'{"type":"hb","observer_id":"OBS-B01","t_dev_ms":5000}\n{"type":"obs","t_dev_ms":5001}\n'
            sensor.sendto(datagram("OBS-B01", body=body), ("127.0.0.1", self.port))
            sensor.sendto(datagram("OBS-B09", body=body), ("127.0.0.1", self.port))   # 설정 안 한 ID 는 보내지 않음
            sensor.sendto(b"AG\x01junk", ("127.0.0.1", self.port))

            def items():
                return [i for x in self.broker.all_publishes() if x["topic"] == "signull/local/v1/gw/OBS-GW-T/up"
                        for i in json.loads(x["payload"])["items"]]
            self.assertTrue(self.broker.wait(lambda: len(items()) >= 4, 5))
            got = items()
            self.assertEqual([i["src"] for i in got], ["session", "dgram", "node", "node"])
            self.assertEqual((got[1]["observer_id"], got[1]["port"], got[1]["n_msgs"]), ("OBS-B01", f"udp:{self.port}/OBS-B01", 2))
            self.assertEqual(got[2]["msg"]["type"], "hb")
            self.assertTrue(self.broker.wait(lambda: len(self.fake.reports) > 0, 3))   # heartbeat 도 그대로
            st = agent.mqtt_status()
            self.assertTrue(st["connected"])
            self.assertEqual(agent.gateway.cfg["username"], "OBS-GW-T")   # 빈 사용자명 → 게이트웨이 ID
            # 수동 모드(설정 파일에 브로커 주소)는 자동 발급을 부르지 않고 device_key 도 만들지 않는다(207)
            self.assertIsNone(agent.keeper)
            self.assertEqual(self.fake.cred_calls, [])
            self.assertEqual(agent.cfg["device_key"], "")
            self.assertEqual(agent.mqtt_line(), (True, "관측 전송 켜짐 · OBS-GW-T"))
            self.assertEqual(len(list(Path(self.tmp.name).glob("*.jsonl"))), 1)
            agent.shutdown()
            self.assertEqual(json.loads(self.broker.retained["signull/local/v1/gw/OBS-GW-T/status"])["state"], "offline")
        finally:
            sensor.close()

    def test_heartbeat_continues_when_broker_down(self):
        self.broker.stop()
        agent = self.agent(self.broker.port)
        agent.start()
        sensor = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sensor.sendto(datagram("OBS-B01"), ("127.0.0.1", self.port))
            self.assertTrue(self.broker.wait(lambda: any(
                {n["nodeUid"]: n["status"] for n in b["nodes"]}.get("OBS-B01") == "ONLINE" for _, b in self.fake.reports), 3))
            self.assertTrue(self.broker.wait(lambda: agent.mqtt_status()["recorded_lines"] >= 3, 3))
            self.assertFalse(agent.mqtt_status()["connected"])
            self.assertNotIn("pw-test", json.dumps(agent.mqtt_status()))
            agent.shutdown()
        finally:
            sensor.close()


def iso_after(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + seconds)) + ".123456789Z"   # Java Instant 처럼 9자리


class CredentialUnitTest(unittest.TestCase):
    def test_refresh_delay(self):
        self.assertEqual(refresh_delay(900), 810)       # 15분 토큰 → 만료 90 s(10%) 전
        self.assertEqual(refresh_delay(300), 240)       # 짧으면 최소 60 s 전
        self.assertEqual(refresh_delay(36000), 32400)
        self.assertEqual(refresh_delay(20), 30)         # 너무 짧거나 이미 지났으면 최소 간격
        self.assertEqual(refresh_delay(-5, 0.5), 0.5)

    def test_parse_instant(self):
        self.assertEqual(parse_instant("2026-11-13T12:00:00Z"), 1794571200.0)
        self.assertAlmostEqual(parse_instant("2026-11-13T12:00:00.123456789Z"), 1794571200.123456, places=5)
        self.assertEqual(parse_instant(1794571200), 1794571200.0)
        for bad in ("2026-11-13T12:00:00", "어제", None):
            with self.subTest(bad=bad), self.assertRaises((ValueError, TypeError)):
                parse_instant(bad)


class CredentialStepTest(unittest.TestCase):
    """자격 증명 스레드 없이 step() 을 직접 불러 서버 응답별 동작을 확인한다(브로커 없음)."""

    def setUp(self):
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        self.agent = agent_for(self.fake)
        self.agent.device_key = "0a1b2c3d4e5f6a7b"
        self.k = self.agent.keeper
        self.k.retry_s = 0.2
        self.agent.report_once()            # 로그인·고사실 선택(보고 스레드가 하는 일)

    def test_waits_for_login_and_room(self):
        a = agent_for(self.fake)
        a.keeper.step()
        self.assertEqual(self.fake.cred_calls, [])
        self.assertEqual(a.mqtt_line(), (None, "관측 전송 꺼짐: 로그인·고사실 확인 중"))

    def test_not_ready_retries_every_interval(self):
        for status in (None, 503):          # 404(API 없음)·503(설정 비어 있음·브로커 실패)
            with self.subTest(status=status):
                self.fake.cred = None if status is None else (lambda n: (503, None))
                self.k._next, n0 = 0.0, len(self.fake.cred_calls)
                self.k.step()
                self.assertEqual(self.k.state, "preparing")
                self.assertEqual(self.agent.mqtt_line(), (None, "관측 전송: 서버 준비 중"))
                self.k.step()               # 재시도 간격 안 — 부르지 않는다
                self.assertEqual(len(self.fake.cred_calls), n0 + 1)
                time.sleep(0.25)
                self.k.step()
                self.assertEqual(len(self.fake.cred_calls), n0 + 2)
        self.assertEqual(self.fake.cred_calls[0]["body"], {"deviceKey": "0a1b2c3d4e5f6a7b"})
        self.assertEqual(self.fake.cred_calls[0]["room"], "1")
        self.assertTrue(self.agent.server["ok"])

    def test_connection_error_and_bad_response_are_not_ready(self):
        def boom(*a, **kw):
            raise __import__("urllib.error").error.URLError("down")
        self.agent.client.gateway_credentials = boom
        self.k.step()
        self.assertEqual((self.k.state, self.k.reason), ("preparing", "URLError"))
        del self.agent.client.gateway_credentials
        self.fake.cred = lambda n: (200, {"gatewayId": "pr1-0a1b2c3d", "username": "other", "password": "pw-x",
                                          "host": "h", "port": 1, "tls": False, "env": "local", "expiresAt": iso_after(60)})
        time.sleep(0.25)
        self.k.step()
        self.assertEqual((self.k.state, self.k.reason), ("preparing", "ValueError"))
        self.assertIsNone(self.agent.gateway)

    def test_forbidden_retries_like_not_ready(self):
        """403: API 배포 전(미등록 경로 denyAll)·없는 고사실도 403 이라 권한 없음과 구분할 수 없다 → 표시만 다르고 5분마다 재시도."""
        self.fake.cred = lambda n: (403, None)
        self.k.step()
        self.assertEqual(self.agent.mqtt_line(), (False, "관측 전송: 권한이 없거나 서버 준비 중이에요"))
        self.k.step()                                # 재시도 간격 안 — 부르지 않는다
        self.assertEqual(len(self.fake.cred_calls), 1)
        time.sleep(0.25)
        self.k.step()
        self.assertEqual(len(self.fake.cred_calls), 2)
        self.fake.cred = lambda n: (503, None)       # 서버 배포 뒤 다른 응답이면 그에 맞게
        time.sleep(0.25)
        self.k.step()
        self.assertEqual(self.agent.mqtt_line(), (None, "관측 전송: 서버 준비 중"))
        self.agent.set_credentials(self.fake.url, "감독관", "ABCD1234")   # 다시 로그인하면 간격 없이 바로
        self.agent.report_once()
        self.k.step()
        self.assertEqual(len(self.fake.cred_calls), 4)

    def test_unauthorized_relogs_in_then_retries(self):
        statuses = iter((503, 401))
        self.fake.cred = lambda n: (next(statuses), None)
        self.fake.logins += 1                    # 서버 쪽에서 토큰 만료(지금 토큰 tok1 은 더 안 받음)
        self.k.step()
        self.assertIsNone(self.agent.client.token)   # 보고 스레드가 다시 로그인하게 비운다
        self.k.step()                                # 토큰 없음 — 기다린다
        self.assertEqual(len(self.fake.cred_calls), 1)
        self.agent.report_once()                     # 재로그인(tok3)
        self.assertTrue(self.agent.server["ok"])
        self.k.step()
        self.assertEqual([c["auth"] for c in self.fake.cred_calls], ["Bearer tok1", "Bearer tok3"])
        self.assertEqual(self.k.state, "preparing")  # 새 토큰으로 503
        self.fake.logins += 1                        # 다시 만료 → 401 → 재로그인(tok5) 뒤 그 토큰에서도 401
        time.sleep(0.25)
        self.k.step()
        self.assertIsNone(self.agent.client.token)
        self.agent.report_once()
        self.k.step()
        self.assertEqual(self.fake.cred_calls[-1]["auth"], "Bearer tok5")
        self.assertIsNotNone(self.agent.client.token)  # 새 토큰에서도 401 이면 로그인 연타 없이 간격을 둔다
        self.assertEqual((self.k.state, self.k.reason), ("preparing", "HTTP 401"))
        self.k.step()
        self.assertEqual(len(self.fake.cred_calls), 4)


class AgentAutoMqttTest(unittest.TestCase):
    """자동 발급 모드: 가짜 발급 API 가 가짜 브로커 비밀번호를 바꾸고(기존 연결 끊음) 그 값을 돌려준다."""

    def setUp(self):
        from test_mqtt_lite import FakeBroker
        self.broker = FakeBroker()
        self.addCleanup(self.broker.stop)
        self.passwords: dict[str, str] = {}
        self.broker.auth = lambda u, p: 0 if p is not None and self.passwords.get(u) == p else 0x86
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = Path(self.tmp.name) / "Signull" / "sensor-agent.json"
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]; probe.close()
        self.logs: list[str] = []
        self.life = 3600.0
        self.sensor = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.sensor.close)

    def issue(self, gid: str, password: str, apply: bool = True):
        """서버 흉내: setClientPassword 처럼 비밀번호를 바꾸고 그 계정의 기존 연결을 끊은 뒤 응답한다."""
        if apply:
            self.passwords[gid] = password
            for c in list(self.broker.conns):
                if c.connect and c.connect.get("username") == gid:
                    try:
                        c.sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
        return 200, {"host": "127.0.0.1", "port": self.broker.port, "tls": False, "env": "local", "gatewayId": gid,
                     "username": gid, "password": password, "expiresAt": iso_after(self.life)}

    def start(self, min_gap: float = 30.0) -> Agent:
        agent = agent_for(self.fake, config_file=self.conf, log=self.logs.append, listen_port=self.port, report_s=0.2,
                          record_dir=str(Path(self.tmp.name) / "records"))
        agent.keeper.tick_s, agent.keeper.min_gap_s = 0.05, min_gap
        agent.start()
        self.addCleanup(lambda: agent.stop_event.is_set() or agent.shutdown())
        return agent

    def send(self, i: int) -> None:
        body = json.dumps({"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": i}).encode() + b"\n"
        self.sensor.sendto(datagram("OBS-B01", seq=i, body=body), ("127.0.0.1", self.port))

    def ups(self, gid: str) -> list[dict]:
        return [json.loads(x["payload"]) for x in self.broker.all_publishes() if x["topic"] == f"signull/local/v1/gw/{gid}/up"]

    def sent_items(self, gid: str) -> list[int]:
        return [i["msg"]["t_dev_ms"] for u in self.ups(gid) for i in u["items"] if i["src"] == "node"]

    def test_publishes_with_issued_credentials_and_never_persists_password(self):
        self.fake.cred = lambda n: self.issue("pr1-0a1b2c3d", "pw-auto-secret-1")
        agent = self.start()
        self.assertTrue(self.broker.wait(lambda: agent.mqtt_line()[0] is True, 5))
        self.send(1)
        self.assertTrue(self.broker.wait(lambda: 1 in self.sent_items("pr1-0a1b2c3d"), 5))
        self.assertEqual(agent.mqtt_line(), (True, "관측 전송 켜짐 · pr1-0a1b2c3d"))
        call = self.fake.cred_calls[0]
        self.assertEqual((call["room"], call["auth"]), ("1", "Bearer tok1"))
        saved = json.loads(self.conf.read_text(encoding="utf-8"))
        self.assertRegex(saved["device_key"], r"^[0-9a-f]{16}$")
        self.assertEqual(call["body"], {"deviceKey": saved["device_key"]})
        save_config(agent.cfg, self.conf)    # 창이 고사실을 고를 때처럼 설정 전체를 다시 저장해도
        text = self.conf.read_text(encoding="utf-8")
        self.assertNotIn("pw-auto-secret", text)
        self.assertEqual(json.loads(text)["mqtt"]["host"], "")    # 계속 자동 모드
        self.assertNotIn("pw-auto-secret", json.dumps(agent.cfg))
        self.assertNotIn("pw-auto-secret", json.dumps(agent.mqtt_status()) + agent.mqtt_line()[1])
        self.assertEqual(self.broker.conns[-1].connect["password"], "pw-auto-secret-1")
        agent.shutdown()
        self.assertFalse(any("pw-auto-secret" in str(m) for m in self.logs))
        joined = "\n".join(map(str, self.logs))   # 서버 로그와 맞춰 볼 게이트웨이·gw_boot_id·seq 가 운영 로그에 남는다
        self.assertIn(f"[관측] 관측 전송 시작: pr1-0a1b2c3d gw_boot_id={agent.gateway.gw_boot_id}", joined)
        self.assertIn("[관측] MQTT 연결됨 pr1-0a1b2c3d", joined)
        self.assertRegex(joined, r"\[요약·종료\] 관측 전송 pr1-0a1b2c3d .*seq=\d+")
        for f in Path(self.tmp.name).rglob("*"):
            if f.is_file():
                self.assertNotIn(b"pw-auto-secret", f.read_bytes(), f.name)
        self.assertEqual(json.loads(self.broker.retained["signull/local/v1/gw/pr1-0a1b2c3d/status"])["state"], "offline")

    def test_refresh_swaps_password_keeps_boot_id_and_seq(self):
        self.life = 61.0                     # 만료 60 s 전에 갱신 → 1 s 마다
        self.fake.cred = lambda n: self.issue("pr1-0a1b2c3d", f"pw-auto-{n}")
        agent = self.start(min_gap=0.5)
        self.assertTrue(self.broker.wait(lambda: agent.gateway is not None, 5))
        boot = agent.gateway.gw_boot_id
        for i in range(60):                  # 약 4.5 s 동안 센서 줄을 계속 보낸다
            self.send(i)
            time.sleep(0.075)
        self.assertTrue(self.broker.wait(lambda: sorted(self.sent_items("pr1-0a1b2c3d"))[-1:] == [59], 8))
        self.assertGreaterEqual(len(self.fake.cred_calls), 3)
        self.assertIs(agent.keeper.state, "on")
        self.assertEqual(agent.gateway.gw_boot_id, boot)                     # 같은 발행기
        used = {c.connect["password"] for c in self.broker.conns if c.connect and c.connect["username"] == "pr1-0a1b2c3d"}
        self.assertGreaterEqual(len(used), 3)                                 # 새 비밀번호로 다시 연결
        ups = self.ups("pr1-0a1b2c3d")
        self.assertEqual({u["gw_boot_id"] for u in ups}, {boot})
        self.assertEqual({u["record_file"] for u in ups}, {f"{boot}.jsonl"})
        by_seq = {}
        for u in ups:
            self.assertEqual(by_seq.setdefault(u["seq"], u), u)              # 다시 보낸 묶음은 같은 내용
        seqs = sorted(by_seq)
        self.assertEqual(seqs, list(range(len(seqs))))                        # seq 이어짐
        for a, b in zip(seqs, seqs[1:]):
            self.assertEqual(by_seq[b]["record_from"], by_seq[a]["record_from"] + len(by_seq[a]["items"]))
        got = [i["msg"]["t_dev_ms"] for s in seqs for i in by_seq[s]["items"] if i["src"] == "node"]
        self.assertEqual(got, list(range(60)))                                # 잃은 줄 없음
        self.assertEqual(len(list((Path(self.tmp.name) / "records").glob("*.jsonl"))), 1)

    def test_auth_refused_rerequests_with_rate_limit(self):
        def cred(n):
            if n == 1:   # 서버가 브로커 반영에 실패한 것처럼 브로커와 다른 비밀번호
                return self.issue("pr1-0a1b2c3d", "pw-stale", apply=False)
            return self.issue("pr1-0a1b2c3d", f"pw-auto-{n}")
        self.fake.cred = cred
        agent = self.start(min_gap=2.0)
        self.assertTrue(self.broker.wait(lambda: any(c.connect for c in self.broker.conns), 5))   # 0x86 거부됨
        self.assertTrue(self.broker.wait(lambda: agent.keeper._refused, 1))
        self.assertEqual(len(self.fake.cred_calls), 1)                       # 30 s(여기선 2 s) 안에는 다시 안 부름
        self.assertTrue(self.broker.wait(lambda: len(self.fake.cred_calls) >= 2, 3))
        c1, c2 = self.fake.cred_calls[:2]
        self.assertGreaterEqual(c2["at"] - c1["at"], 2.0)
        self.assertLess(c2["at"] - c1["at"], 2.5)                            # 간격이 지나면 바로
        self.assertTrue(self.broker.wait(lambda: agent.mqtt_line()[0] is True, 5))
        time.sleep(2.5)
        self.assertEqual(len(self.fake.cred_calls), 2)                       # 연결되면 더 부르지 않음

    def test_gateway_change_restarts_publisher(self):
        self.fake.cred = lambda n: self.issue(f"pr{self.fake.logins}-0a1b2c3d", f"pw-auto-{n}")
        agent = self.start()
        self.assertTrue(self.broker.wait(lambda: agent.mqtt_line()[0] is True, 5))   # 발급 전 줄은 기록하지 않는다
        self.send(1)
        self.assertTrue(self.broker.wait(lambda: 1 in self.sent_items("pr1-0a1b2c3d"), 5))
        first = agent.gateway
        agent.set_credentials(self.fake.url, "감독관", "ABCD1234")           # 다른 감독관으로 다시 로그인한 상황
        self.assertTrue(self.broker.wait(lambda: agent.gateway is not first and agent.gateway is not None
                                         and agent.mqtt_line()[0] is True, 5))
        self.send(2)
        self.assertTrue(self.broker.wait(lambda: 2 in self.sent_items("pr2-0a1b2c3d"), 5))
        self.assertEqual(agent.gateway.gateway_id, "pr2-0a1b2c3d")
        self.assertNotEqual(agent.gateway.gw_boot_id, first.gw_boot_id)
        self.assertEqual({u["seq"] for u in self.ups("pr2-0a1b2c3d")}, set(range(len(self.ups("pr2-0a1b2c3d")))))
        self.assertEqual(json.loads(self.broker.retained["signull/local/v1/gw/pr1-0a1b2c3d/status"])["state"], "offline")
        self.assertEqual(len(list((Path(self.tmp.name) / "records").glob("*.jsonl"))), 2)

    def test_heartbeat_continues_while_credential_api_slow_or_failing(self):
        def slow(n):
            time.sleep(1.5)
            return 503, None
        self.fake.cred = slow
        agent = self.start()
        self.send(1)
        self.assertTrue(self.broker.wait(lambda: len(self.fake.cred_calls) == 1, 3))
        n0 = len(self.fake.reports)
        time.sleep(1.2)                                                       # 발급 응답을 기다리는 동안
        self.assertGreaterEqual(len(self.fake.reports) - n0, 4)
        self.assertTrue(agent.server["ok"])
        self.assertTrue(self.broker.wait(lambda: agent.mqtt_line() == (None, "관측 전송: 서버 준비 중"), 3))
        self.assertIsNone(agent.gateway)
        self.assertTrue(any({n["nodeUid"]: n["status"] for n in b["nodes"]}.get("OBS-B01") == "ONLINE"
                            for _, b in self.fake.reports))


class RunLogTest(unittest.TestCase):
    """실험실 실측 때 노트북 운영 로그로 진행을 확인한다: 바뀐 것만 남기고 주기 요약을 남긴다."""

    def setUp(self):
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]; probe.close()
        self.logs: list[str] = []
        self.sensor = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.sensor.close)
        self.agent = agent_for(self.fake, log=self.logs.append, listen_port=self.port, report_s=0.1, summary_s=3600,
                               stale_s=0.3, offline_s=0.6, mqtt={"host": ""})
        self.agent.keeper = None   # 관측 전송 없이 상태 로그만 본다

    def wait(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def has(self, text):
        return any(text in m for m in self.logs)

    def test_logs_transitions_once_and_summary_counts(self):
        a = self.agent
        a.start()
        self.addCleanup(lambda: a.stop_event.is_set() or a.shutdown())
        for i in range(5):
            self.sensor.sendto(datagram("OBS-B01", boot=3, seq=i), ("127.0.0.1", self.port))
        self.assertTrue(self.wait(lambda: self.has("[센서] S1(OBS-B01) 시작→ONLINE")))
        self.assertTrue(self.has("[센서] S1(OBS-B01) 처음 수신"))
        self.assertTrue(self.has("[서버] 감독관 로그인 성공"))
        self.assertTrue(self.wait(lambda: self.has("[경고] 센서 S1(OBS-B01) DELAYED→OFFLINE")))
        self.assertEqual(sum("→ONLINE" in m for m in self.logs), 1)            # 1초마다 반복하지 않는다
        self.assertFalse(any("S2(OBS-B02) 시작→OFFLINE" in m for m in self.logs))   # 처음부터 신호 없음은 요약에만
        self.sensor.sendto(datagram("OBS-B01", boot=4, seq=9), ("127.0.0.1", self.port))
        self.assertTrue(self.wait(lambda: self.has("재부팅(boot 3→4)")))
        a.log_summary()
        summary = next(m for m in self.logs if m.startswith("[요약] 센서"))
        self.assertIn("S1(OBS-B01)", summary)
        self.assertIn("rx=6(", summary)
        self.assertIn("S2(OBS-B02) OFFLINE rx=0", summary)
        self.assertTrue(any(m.startswith("[요약]") and "서버 보고 성공" in m for m in self.logs))
        a.shutdown()
        self.assertTrue(self.has("[종료]"))
        self.assertFalse(any("ABCD1234" in m for m in self.logs))            # 접속 코드는 남기지 않는다

    def test_file_logger_writes_rotating_utf8_file(self):
        with tempfile.TemporaryDirectory() as d:
            log = file_logger(Path(d), max_bytes=200, backups=2)
            for i in range(20):
                log(f"[센서] 줄 {i}")
            log("[경고] 끊김")
            files = sorted(p.name for p in Path(d).iterdir())
            self.assertIn("sensor-agent.log", files)
            self.assertLessEqual(len(files), 3)
            text = (Path(d) / "sensor-agent.log").read_text(encoding="utf-8")
            self.assertRegex(text, r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} WARNING \[경고\] 끊김")
            import logging
            for h in list(logging.getLogger("signull.sensor").handlers):
                logging.getLogger("signull.sensor").removeHandler(h)
                h.close()


if __name__ == "__main__":
    unittest.main()


class RunLogTest(unittest.TestCase):
    """실험실 실측 때 노트북 운영 로그로 진행을 확인한다: 바뀐 것만 남기고 주기 요약을 남긴다."""

    def setUp(self):
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]; probe.close()
        self.logs: list[str] = []
        self.sensor = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.sensor.close)
        self.agent = agent_for(self.fake, log=self.logs.append, listen_port=self.port, report_s=0.1, summary_s=3600,
                               stale_s=0.3, offline_s=0.6, mqtt={"host": ""})
        self.agent.keeper = None   # 관측 전송 없이 상태 로그만 본다

    def wait(self, cond, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.02)
        return False

    def has(self, text):
        return any(text in m for m in self.logs)

    def test_logs_transitions_once_and_summary_counts(self):
        a = self.agent
        a.start()
        self.addCleanup(lambda: a.stop_event.is_set() or a.shutdown())
        for i in range(5):
            self.sensor.sendto(datagram("OBS-B01", boot=3, seq=i), ("127.0.0.1", self.port))
        self.assertTrue(self.wait(lambda: self.has("[센서] S1(OBS-B01) 시작→ONLINE")))
        self.assertTrue(self.has("[센서] S1(OBS-B01) 처음 수신"))
        self.assertTrue(self.has("[서버] 감독관 로그인 성공"))
        self.assertTrue(self.wait(lambda: self.has("[경고] 센서 S1(OBS-B01) DELAYED→OFFLINE")))
        self.assertEqual(sum("→ONLINE" in m for m in self.logs), 1)            # 1초마다 반복하지 않는다
        self.assertFalse(any("S2(OBS-B02) 시작→OFFLINE" in m for m in self.logs))   # 처음부터 신호 없음은 요약에만
        self.sensor.sendto(datagram("OBS-B01", boot=4, seq=9), ("127.0.0.1", self.port))
        self.assertTrue(self.wait(lambda: self.has("재부팅(boot 3→4)")))
        a.log_summary()
        summary = next(m for m in self.logs if m.startswith("[요약] 센서"))
        self.assertIn("S1(OBS-B01)", summary)
        self.assertIn("rx=6(", summary)
        self.assertIn("S2(OBS-B02) OFFLINE rx=0", summary)
        self.assertTrue(any(m.startswith("[요약]") and "서버 보고 성공" in m for m in self.logs))
        a.shutdown()
        self.assertTrue(self.has("[종료]"))
        self.assertFalse(any("ABCD1234" in m for m in self.logs))            # 접속 코드는 남기지 않는다

    def test_file_logger_writes_rotating_utf8_file(self):
        with tempfile.TemporaryDirectory() as d:
            log = file_logger(Path(d), max_bytes=200, backups=2)
            for i in range(20):
                log(f"[센서] 줄 {i}")
            log("[경고] 끊김")
            files = sorted(p.name for p in Path(d).iterdir())
            self.assertIn("sensor-agent.log", files)
            self.assertLessEqual(len(files), 3)
            text = (Path(d) / "sensor-agent.log").read_text(encoding="utf-8")
            self.assertRegex(text, r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3} WARNING \[경고\] 끊김")
            import logging
            for h in list(logging.getLogger("signull.sensor").handlers):
                logging.getLogger("signull.sensor").removeHandler(h)
                h.close()
