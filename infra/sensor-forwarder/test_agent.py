"""python3 -m unittest discover -s infra/sensor-forwarder"""
import json
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agent import (HEADER, SETUP_COMMANDS, Agent, Tracker, load_config, mqtt_config_error, mqtt_enabled, mqtt_username,
                   parse_header, save_config)

NODES = {"OBS-B01": "S1", "OBS-B02": "S2"}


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
            self.assertFalse(mqtt_enabled(load_config(p)))
            p.write_text(json.dumps({"mqtt": {"host": "broker.example", "gateway_id": "OBS-GW-1"}}), encoding="utf-8")
            cfg = load_config(p)
            self.assertTrue(mqtt_enabled(cfg))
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
        """J-7: 설정이 비면 MQTT 모듈을 불러오지 않는다(설치본에 파일이 없어도 그대로 동작)."""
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
                b = self.body()
                if self.path == "/api/v1/auth/proctor/login":
                    with fake.lock:
                        fake.logins += 1
                    if b == {"name": "감독관", "personalCode": fake.code}:
                        return self.reply(200, {"accessToken": f"tok{fake.logins}"})
                    return self.reply(401)
                self.reply(404)

            def do_GET(self):
                if not self.authed():
                    return self.reply(401)
                if self.path == "/api/v1/me":
                    return self.reply(200, {"roomIds": list(fake.rooms)})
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

        self.http = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"

    def close(self):
        self.http.shutdown()


def agent_for(fake: FakeService, **extra) -> Agent:
    cfg = {**load_config(Path("/nonexistent")), "service": fake.url, "name": "감독관", "code": "ABCD1234", "nodes": dict(NODES), **extra}
    return Agent(cfg, log=lambda m: None)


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


if __name__ == "__main__":
    unittest.main()
