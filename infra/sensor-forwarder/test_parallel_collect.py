"""분석 경로와 나란히 수집(S15P31B104-238): 센서 프로그램 복사(Mirror) → 실험실 수집 화면(Iot live run_udp) 통합 시험.

가짜 센서 → Agent(UDP 7777 대신 임의 포트) ─┬→ 기록·MQTT(가짜 브로커) = 분석 경로
                                         └→ 복사 → live.run_udp + Hub(녹화·HTTP 라벨) = 수집 경로
합성 데이터만 쓴다.  python3 -m unittest discover -s infra/sensor-forwarder
"""
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent import HEADER, Mirror, mirror_target
import lab_collect
from test_agent import FakeService, agent_for

IOT_TOOLS = Path(__file__).resolve().parents[2] / "Iot" / "tools"


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def dgram(oid: str, seq: int, lines: list[dict], boot: int = 7) -> bytes:
    body = b"".join(json.dumps(m).encode() + b"\n" for m in lines)
    o = oid.encode()
    return HEADER.pack(b"AG", 1, 0, boot, seq, len(lines), len(body), len(o)) + o + body


class MirrorTargetTest(unittest.TestCase):
    def test_loopback_only(self):
        self.assertIsNone(mirror_target(""))
        self.assertEqual(mirror_target("127.0.0.1:17777"), ("127.0.0.1", 17777))
        self.assertEqual(mirror_target("localhost:17777"), ("127.0.0.1", 17777))
        for bad in ("192.168.137.1:17777", "0.0.0.0:1", "127.0.0.1", "127.0.0.1:0", "127.0.0.1:x"):
            with self.assertRaises(ValueError):
                mirror_target(bad)

    def test_bad_value_leaves_agent_running_without_mirror(self):
        logs = []
        fake = FakeService()
        self.addCleanup(fake.close)
        ag = agent_for(fake, log=logs.append, listen_port=free_port(), mirror_to="10.0.0.1:17777")
        ag.start()
        self.addCleanup(ag.shutdown)
        self.assertIsNone(ag.mirror)
        self.assertTrue(any("수집 화면 복사를 켜지 않았어요" in m for m in logs))

    def test_only_sync_goes_back_and_its_reply_is_filtered(self):
        sent = []
        m = Mirror(("127.0.0.1", 9), lambda oid, b: sent.append((oid, b)))
        for c in ("STOP", "FILTER ALL", "START", "SELFTEST", "SYNC 1234 host", "SYNC x", "KEY 00"):
            m.on_command("OBS-B01", c)
        self.assertEqual(sent, [("OBS-B01", b"SYNC 1234 host\n")])
        self.assertEqual((m.sync_cmds, m.dropped_cmds), (1, 6))
        msgs = [{"type": "obs"}, {"type": "sync", "t_ref_ms": 1234}, {"type": "sync", "t_ref_ms": 99}]
        self.assertEqual(m.filter("OBS-B01", msgs), [msgs[0], msgs[2]])   # 다른 쪽 SYNC 답(99)은 그대로
        self.assertEqual(m.filter("OBS-B02", msgs), msgs)                 # 다른 센서는 그대로
        m.close()


class ParallelCollectTest(unittest.TestCase):
    """센서 프로그램과 수집 화면을 동시에 띄워 같은 데이터그램을 받는다."""

    def setUp(self):
        sys.path.insert(0, str(IOT_TOOLS))
        from aiglass import live   # 실험실 수집 화면(Iot 내보내기본, 표준 라이브러리)
        self.live = live
        from test_mqtt_lite import FakeBroker
        self.broker = FakeBroker()
        self.addCleanup(self.broker.stop)
        self.fake = FakeService()
        self.addCleanup(self.fake.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def start_collector(self, port: int):
        live = self.live
        settings = live.live_settings({})
        settings["sync_s"] = 0.3              # 수집 화면 SYNC 를 빨리 보게
        rec = live.Recorder(Path(self.tmp.name) / "collect.jsonl", {"experiment_id": "TEST"})
        hub = live.Hub(settings, recorder=rec)
        stop = threading.Event()
        threading.Thread(target=live.run_udp, args=(hub, f"udp:{port}", ["STOP", "FILTER ALL", "DETAIL ON"], stop),
                         kwargs={"stats_s": 0.3}, daemon=True).start()
        http = ThreadingHTTPServer(("127.0.0.1", 0), live.make_handler(hub))
        threading.Thread(target=http.serve_forever, daemon=True).start()
        self.addCleanup(http.shutdown)
        self.addCleanup(stop.set)
        return hub, rec, http.server_address[1]

    def test_both_paths_receive_same_datagrams_and_labels_are_recorded(self):
        listen, mport = free_port(), free_port()
        hub, rec, http_port = self.start_collector(mport)
        mqtt = {"host": "127.0.0.1", "port": self.broker.port, "tls": False, "env": "local", "gateway_id": "OBS-GW-T",
                "username": "", "password": "pw-test"}
        ag = agent_for(self.fake, listen_port=listen, report_s=0.2, mqtt=mqtt, record_dir=self.tmp.name,
                       mirror_to=f"127.0.0.1:{mport}")
        order = []   # 분석 경로(forward)가 복사보다 먼저인지
        fwd, cp = ag.forward, None

        def forward(data, gw=None):
            order.append(("forward", time.perf_counter()))
            fwd(data, gw)
        ag.forward = forward
        ag.start()
        self.assertIsNotNone(ag.mirror)
        cp = ag.mirror.copy
        copy_s = []

        def copy(oid, data):
            t = time.perf_counter()
            order.append(("copy", t))
            cp(oid, data)
            copy_s.append(time.perf_counter() - t)
        ag.mirror.copy = copy

        board = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        board.bind(("127.0.0.1", 0))
        board.settimeout(0.05)
        self.addCleanup(board.close)
        got_cmds, sent_lines, seq = [], [], 0
        try:
            deadline = time.time() + 6
            marker_done = False
            while time.time() < deadline:
                lines = [{"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": 1000 + seq * 100, "modality": "ble",
                          "device_token": "0123456789abcdef", "rssi_dbm": -60 - seq % 5}]
                # 센서 펌웨어처럼 받은 SYNC 에 답한다(같은 묶음 안에 섞여 감)
                for c in list(got_cmds):
                    if c.startswith("SYNC ") and not c.endswith("#done"):
                        ref = int(c.split()[1])
                        lines.append({"type": "sync", "observer_id": "OBS-B01", "t_ref_ms": ref,
                                      "t_dev_ms": 1000 + seq * 100, "src": "host", "n": 1})
                        got_cmds[got_cmds.index(c)] = c + "#done"
                if seq == 3:   # 분석 쪽이 원래 받던 다른 sync 줄(이 시험의 가짜) — 빼면 안 된다
                    lines.append({"type": "sync", "observer_id": "OBS-B01", "t_ref_ms": 99, "t_dev_ms": 5, "src": "gw", "n": 1})
                board.sendto(dgram("OBS-B01", seq, lines), ("127.0.0.1", listen))
                sent_lines.append(lines)
                seq += 1
                try:
                    while True:
                        got_cmds += board.recv(4096).decode().split("\n")
                        got_cmds = [c for c in got_cmds if c]
                except socket.timeout:
                    pass
                if seq == 10 and not marker_done:   # 수집 화면 라벨 버튼 = POST /marker
                    req = urllib.request.Request(f"http://127.0.0.1:{http_port}/marker", data=b'{"state": "wearing"}',
                                                 headers={"Content-Type": "application/json"})
                    self.assertEqual(urllib.request.urlopen(req, timeout=2).status, 200)
                    marker_done = True
                if seq >= 40 and any(c.endswith("#done") for c in got_cmds):
                    break
                time.sleep(0.05)
            time.sleep(0.6)

            def items():
                return [i for x in self.broker.all_publishes() if x["topic"] == "signull/local/v1/gw/OBS-GW-T/up"
                        for i in json.loads(x["payload"])["items"]]
            self.assertTrue(self.broker.wait(lambda: sum(i["src"] == "dgram" for i in items()) >= seq, 5))
            agent_rows = items()
        finally:
            stats = ag.mirror.stats()
            ag.shutdown()
            rec.close()
        collect_rows = [json.loads(ln) for ln in (Path(self.tmp.name) / "collect.jsonl").read_text().splitlines()]

        # 1) 같은 데이터그램(observer·boot·seq)을 두 경로가 모두 받음, 시계 차 ≈ 0(같은 기계)
        cmpr = lab_collect.compare(collect_rows, agent_rows, edge_ms=0)
        self.assertEqual(cmpr["agent_dgrams"], seq)
        self.assertEqual(cmpr["matched"], seq)
        self.assertEqual((cmpr["only_collect"], cmpr["only_agent_in_span"], cmpr["agent_dups"]), (0, 0, 0))
        self.assertLess(abs(cmpr["offset_ms"]), 50)
        # 2) 수집 화면 명령은 센서에 SYNC 만 — 설정 명령은 센서 프로그램 것만(DETAIL OFF, 수집 화면의 DETAIL ON 아님)
        plain = [c.replace("#done", "") for c in got_cmds]
        self.assertIn("DETAIL OFF", plain)
        self.assertNotIn("DETAIL ON", plain)
        self.assertNotIn("SELFTEST", plain)
        self.assertTrue(any(c.startswith("SYNC ") for c in plain))
        self.assertGreater(stats["dropped_cmds"], 0)
        # 3) 수집 화면 SYNC 답은 수집 녹화에만, 분석 경로에는 없음. 다른 sync(99)는 분석 경로에 그대로
        a_sync = [i["msg"]["t_ref_ms"] for i in agent_rows if i["src"] == "node" and i["msg"]["type"] == "sync"]
        c_sync = [r["msg"]["t_ref_ms"] for r in collect_rows if r.get("src") == "node" and r["msg"].get("type") == "sync"]
        self.assertEqual(a_sync, [99])
        self.assertIn(99, c_sync)
        self.assertGreater(len(c_sync), 1)
        self.assertEqual(stats["sync_filtered"], len(c_sync) - 1)
        # 4) 분석 경로의 obs 줄은 센서가 보낸 그대로(복사 전과 같은 내용)
        a_obs = [i["msg"] for i in agent_rows if i["src"] == "node" and i["msg"]["type"] == "obs"]
        self.assertEqual(a_obs, [m for ls in sent_lines for m in ls if m["type"] == "obs"])
        # 5) 라벨이 수집 녹화에 남음 → lab_collect 가 시행 시작으로 읽음
        marks = [r for r in collect_rows if r.get("src") == "marker"]
        self.assertEqual([m["state"] for m in marks], ["wearing"])
        self.assertEqual(len(lab_collect.trials(collect_rows, {"wearing"}, None)), 1)
        # 6) 분석 경로 먼저, 복사는 그 뒤(데이터그램마다), 복사 한 번은 짧다
        kinds = [k for k, _ in order]
        self.assertEqual(kinds[:2], ["forward", "copy"])
        self.assertEqual(kinds.count("forward"), kinds.count("copy"))
        self.assertTrue(all(kinds[i] == "forward" for i in range(0, len(kinds), 2)))
        print(f"\n[복사 비용] 데이터그램 {len(copy_s)}개 · 중앙 {sorted(copy_s)[len(copy_s) // 2] * 1e6:.0f} µs"
              f" · 최대 {max(copy_s) * 1e6:.0f} µs (분석 경로 forward 뒤에 실행)")

    def test_collector_absent_does_not_disturb_analysis(self):
        listen = free_port()
        mqtt = {"host": "127.0.0.1", "port": self.broker.port, "tls": False, "env": "local", "gateway_id": "OBS-GW-T",
                "username": "", "password": "pw-test"}
        ag = agent_for(self.fake, listen_port=listen, report_s=0.2, mqtt=mqtt, record_dir=self.tmp.name,
                       mirror_to=f"127.0.0.1:{free_port()}")   # 아무도 안 받는 포트
        ag.start()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(s.close)
        try:
            for i in range(20):
                s.sendto(dgram("OBS-B01", i, [{"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": i}]), ("127.0.0.1", listen))
                time.sleep(0.02)

            def n():
                return sum(i["src"] == "dgram" for x in self.broker.all_publishes()
                           if x["topic"].endswith("/up") for i in json.loads(x["payload"])["items"])
            self.assertTrue(self.broker.wait(lambda: n() >= 20, 5))
            self.assertEqual(ag.mirror.sent + ag.mirror.send_errors, 20)
        finally:
            ag.shutdown()


class LatencyTest(unittest.TestCase):
    """시행 시작(수집 시계) → 분석기 경보·확정(서버 ts) 를 게이트웨이 시계로 맞춰 잰다."""

    def test_trial_alert_confirm_and_outside_alarm(self):
        off = 40   # 수집(WSL) 시계가 게이트웨이보다 40 ms 빠름
        base = 1_763_600_000_000   # 2025-11-20T00:53:20Z 근처(ms)
        collect, agent = [], []
        for s in range(200):   # 0.1 s 마다 데이터그램
            t = base + s * 100
            agent.append({"t_host_ms": t, "src": "dgram", "observer_id": "OBS-B01", "boot_id": 1, "seq": s})
            if s != 50:        # 복사 1개 유실
                collect.append({"t_host_ms": t + off, "src": "dgram", "observer_id": "OBS-B01", "boot_id": 1, "seq": s})
        collect += [
            {"t_host_ms": base + 1000 + off, "src": "trial", "action": "start", "trial_id": "T1", "attempt": 1,
             "seat_id": "s1", "label": "A1", "device_state": "worn_idle"},
            {"t_host_ms": base + 9000 + off, "src": "trial", "action": "end", "trial_id": "T1", "attempt": 1},
            {"t_host_ms": base + 10000 + off, "src": "trial", "action": "start", "trial_id": "T2", "attempt": 1,
             "seat_id": "s2", "label": "B2", "device_state": "worn_idle"},
            {"t_host_ms": base + 12000 + off, "src": "trial", "action": "abort", "trial_id": "T2", "attempt": 1},
        ]

        def ts(ms):
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ms // 1000)) + f".{ms % 1000:03d}Z"
        log = "\n".join([
            "glasses-analyzer-1  | " + json.dumps({"ts": ts(base + 3500), "event": "alert", "kind": "CREATED", "track_id": 1,
                                                   "window_end_ms": base + 2000, "lag_ms": 1500}),
            "glasses-analyzer-1  | " + json.dumps({"ts": ts(base + 8000), "event": "event_sent", "track_id": 1,
                                                   "loc_state": "CONFIRMED", "seat_label": "A1"}),
            "glasses-analyzer-1  | " + json.dumps({"ts": ts(base + 19000), "event": "alert", "kind": "CREATED", "track_id": 2,
                                                   "window_end_ms": base + 17000, "lag_ms": 2000}),
            "not json line",
        ])
        res = lab_collect.latency(collect, agent, lab_collect.server_events(log), grace_s=5)
        self.assertEqual(res["clock"]["collect_minus_gateway_ms"], 40)
        self.assertEqual(res["clock"]["compare"]["only_agent_in_span"], 1)   # 복사 유실 1개를 센다
        t1 = res["trials"][0]
        self.assertEqual((t1["alert_wall_s"], t1["alert_data_s"], t1["confirm_wall_s"], t1["confirm_ok"]), (2.5, 1.0, 7.0, True))
        self.assertEqual(len(res["trials"]), 1)   # 취소한 시행 T2 는 빠짐
        self.assertEqual(res["summary"]["outside_alerts"], 1)   # 시행 밖(대조) 경보 후보
        self.assertEqual(res["summary"]["alert_within_5s"], 1.0)


class MirrorConfigCmdTest(unittest.TestCase):
    def test_on_off_keeps_other_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sensor-agent.json"
            p.write_text(json.dumps({"name": "감독관", "code": "SECRET", "nodes": {"OBS-B01": "B1"}}), encoding="utf-8")
            self.assertEqual(lab_collect.main(["mirror", "on", "--config", str(p)]), 0)
            cfg = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual((cfg["mirror_to"], cfg["code"], cfg["nodes"]), ("127.0.0.1:17777", "SECRET", {"OBS-B01": "B1"}))
            with self.assertRaises(SystemExit):
                lab_collect.main(["mirror", "on", "--to", "192.168.0.2:1", "--config", str(p)])
            lab_collect.main(["mirror", "off", "--config", str(p)])
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["mirror_to"], "")


if __name__ == "__main__":
    unittest.main()
