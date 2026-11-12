"""python3 -m unittest discover -s infra/sensor-forwarder"""
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from agent import HEADER, SETUP_COMMANDS, Agent, Tracker, load_config, parse_header, save_config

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


class ConfigTest(unittest.TestCase):
    def test_saves_and_loads_with_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "Signull" / "sensor-agent.json"
            self.assertEqual(load_config(p)["listen_port"], 7777)
            save_config({**load_config(p), "token": "k" * 32}, p)
            self.assertEqual(load_config(p)["token"], "k" * 32)


class AgentEndToEndTest(unittest.TestCase):
    """가짜 센서(UDP)와 가짜 서버(HTTP)로 START 전송·서버 보고·종료 처리를 확인한다."""

    def test_sensor_to_server(self):
        reports, lock = [], threading.Lock()

        class H(BaseHTTPRequestHandler):
            def do_PUT(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with lock:
                    reports.append((self.path, self.headers["Authorization"], body))
                out = json.dumps({"data": {"updated": [n["nodeUid"] for n in body["nodes"]], "unknown": []}}).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)

            def log_message(self, *a):
                pass

        http = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0)); port = probe.getsockname()[1]; probe.close()
        cfg = {**load_config(Path("/nonexistent")), "service": f"http://127.0.0.1:{http.server_port}", "token": "t" * 32,
               "listen_port": port, "nodes": dict(NODES), "report_s": 0.2, "keepalive_s": 0.5}
        agent = Agent(cfg, log=lambda m: None)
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
            with lock:
                path, auth, body = reports[-1]
            self.assertEqual(path, "/api/v1/collector/sensor-heartbeats")
            self.assertEqual(auth, "Bearer " + "t" * 32)
            self.assertEqual({n["nodeUid"]: n["status"] for n in body["nodes"]}, {"OBS-B01": "ONLINE", "OBS-B02": "OFFLINE"})
            self.assertTrue(agent.server["ok"])
            agent.shutdown()
            self.assertFalse(agent.report_thread.is_alive())  # 보고 스레드를 먼저 끝내고 OFFLINE
            msgs = []
            while True:
                try:
                    msgs.append(sensor.recvfrom(100)[0])
                except socket.timeout:
                    break
            self.assertIn(b"STOP\n", msgs)
            with lock:
                self.assertTrue(all(n["status"] == "OFFLINE" for n in reports[-1][2]["nodes"]))
            n = len(reports)
            time.sleep(0.5)
            self.assertEqual(len(reports), n)  # 종료 뒤 늦은 보고 없음
        finally:
            sensor.close(); stranger.close(); http.shutdown()

    def test_wrong_key_is_shown(self):
        class H(BaseHTTPRequestHandler):
            def do_PUT(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(401); self.send_header("Content-Length", "0"); self.end_headers()

            def log_message(self, *a):
                pass

        http = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        agent = Agent({**load_config(Path("/nonexistent")), "service": f"http://127.0.0.1:{http.server_port}", "token": "x" * 32}, log=lambda m: None)
        agent.report_once()
        http.shutdown()
        self.assertFalse(agent.server["ok"])
        self.assertIn("접속 키", agent.server["message"])


if __name__ == "__main__":
    unittest.main()
