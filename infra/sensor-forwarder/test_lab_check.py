"""lab_check 판정이 실제 로그 형식(agent.py·gateway_publish·glasspipe·API)과 맞는지. python3 -m unittest test_lab_check"""
import contextlib
import io
import json
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import lab_check
from agent import Agent, file_logger, load_config
from test_agent import FakeService, agent_for, datagram


def ids(rep, status):
    return {i["id"] for i in rep.items if i["status"] == status}


def args(**kw):
    base = dict(log=None, summary_s=60.0, min_rate=1.0, max_backlog=2000, max_flaps=3, minutes=10.0, file=None,
                tail_mb=40, expect_glasses=None, path=None, gateway=None, boot=None, seq=None, nodes=None, max_seq_gap=200)
    return SimpleNamespace(**{**base, **kw})


class LaptopLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = file_logger(Path(self.tmp.name))
        self.addCleanup(self._close)

    def _close(self):
        import logging
        lg = logging.getLogger("signull.sensor")
        for h in list(lg.handlers):
            lg.removeHandler(h)
            h.close()

    def run_agent(self, mqtt=None):
        """진짜 Agent 로 로그를 만든다(형식이 바뀌면 이 시험이 깨진다)."""
        fake = FakeService()
        self.addCleanup(fake.close)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]; probe.close()
        a = agent_for(fake, log=self.log, listen_port=port, report_s=0.1, summary_s=3600, mqtt={"host": ""})
        a.keeper = None
        if mqtt:
            a.mqtt_status = lambda: mqtt
        a.start()
        if mqtt:   # 실제로도 시작 뒤 자격 증명을 받은 다음에 남는다
            a.log("[관측] 관측 전송 시작: pr1-abcd1234 gw_boot_id=20261117T000000Z-aa11 env=dev 기록=x.jsonl")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(s.close)
        end = time.monotonic() + 1.5
        i = 0
        while time.monotonic() < end:
            s.sendto(datagram("OBS-B01", seq=i), ("127.0.0.1", port))
            i += 1
            time.sleep(0.02)
        a.log_summary()
        return a

    def check(self):
        rep = lab_check.Report()
        lab_check.laptop(rep, args(log=str(Path(self.tmp.name) / "sensor-agent.log")))
        return rep

    def test_healthy_sensor_and_missing_sensor_detected(self):
        mq = {"gateway_id": "pr1-abcd1234", "connected": True, "published": 7, "seq": 7, "recorded_lines": 100,
              "sent_lines": 95, "backlog_lines": 5, "resent": 0, "blocked": 0, "dropped": 0, "decode_errors": 0,
              "record_file": "x.jsonl", "error": None}
        a = self.run_agent(mqtt=mq)
        self.addCleanup(lambda: a.stop_event.is_set() or a.shutdown())
        rep = self.check()
        self.assertTrue({"L1", "L2", "L3", "L4", "L7", "L8", "L9", "L10", "L12"} <= ids(rep, "PASS"), rep.items)
        self.assertIn("L5", ids(rep, "FAIL"))            # S2(OBS-B02) 는 신호 없음
        self.assertIn("L6", ids(rep, "FAIL"))
        self.assertEqual(rep.facts["sensors"]["OBS-B01"]["state"], "ONLINE")
        self.assertGreater(rep.facts["sensors"]["OBS-B01"]["rx_per_s"], 1)
        self.assertEqual((rep.facts["gateway_id"], rep.facts["seq"], rep.facts["gw_boot_id"]),
                         ("pr1-abcd1234", 7, "20261117T000000Z-aa11"))
        a.shutdown()
        self.assertIn("L1", ids(self.check(), "INFO"))   # 창 닫힘

    def test_mqtt_off_and_backlog(self):
        mq = {"gateway_id": "pr1-abcd1234", "connected": False, "published": 0, "seq": 3, "recorded_lines": 20000,
              "sent_lines": 10, "backlog_lines": 19990, "resent": 2, "blocked": 1, "dropped": 0, "decode_errors": 0,
              "record_file": "x.jsonl", "error": "브로커에 연결하지 못함 (TimeoutError)"}
        a = self.run_agent(mqtt=mq)
        self.addCleanup(lambda: a.stop_event.is_set() or a.shutdown())
        rep = self.check()
        self.assertIn("L8", ids(rep, "FAIL"))
        self.assertIn("L9", ids(rep, "FAIL"))
        self.assertIn("L10", ids(rep, "WARN"))


class RecordsTest(unittest.TestCase):
    def test_counts_per_sensor_glasses_and_privacy(self):
        with tempfile.TemporaryDirectory() as d:
            now = time.time()
            f = Path(d) / "20261117T000000Z-aa11.jsonl"
            rows = [{"t_host_ms": int(now * 1000), "src": "session"}]
            for oid, pat in (("OBS-B01", "P1"), ("OBS-B01", ""), ("OBS-B02", "")):
                rows.append({"t_host_ms": int(now * 1000) - 1000, "src": "node",
                             "msg": {"type": "obs", "observer_id": oid, "device_token": "ab" * 8, "ble_name_pattern": pat}})
            rows.append({"t_host_ms": int(now * 1000), "src": "node", "msg": {"type": "obs", "observer_id": "OBS-B02",
                                                                              "mac": "AA:BB:CC:DD:EE:FF"}})
            f.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            orig = lab_check.signull_dirs, lab_check.load_cfg
            lab_check.signull_dirs = lambda: (Path(d), None)
            lab_check.load_cfg = lambda _r: {"record_dir": d, "nodes": {"OBS-B01": "B1", "OBS-B02": "B2", "OBS-B03": "B3"}}
            try:
                rep = lab_check.Report()
                lab_check.records(rep, args(minutes=2, expect_glasses=True), now=now + 1)
            finally:
                lab_check.signull_dirs, lab_check.load_cfg = orig
            self.assertIn("R1", ids(rep, "PASS"))
            self.assertIn("R2", ids(rep, "FAIL"))       # OBS-B03 관측 없음
            self.assertIn("R3", ids(rep, "PASS"))
            self.assertIn("R4", ids(rep, "FAIL"))       # mac 키
            self.assertEqual(rep.facts["glasses_pattern_hits"], {"OBS-B01": 1})
            self.assertNotIn("abab", json.dumps(rep.items + [rep.facts]))   # 토큰 원문은 출력하지 않음


class ServerLogTest(unittest.TestCase):
    GW = "pr1-abcd1234"

    def write(self, lines):
        f = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8")
        f.write("\n".join(lines) + "\n")
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def analyzer(self, ev):
        return "glasses-analyzer-1  | " + json.dumps({"ts": "2026-11-17T01:00:00.000Z", "level": "INFO", **ev},
                                                      ensure_ascii=False)

    def test_good_and_bad_server_logs(self):
        good = [self.analyzer({"event": "gateway_session", "gateway_id": self.GW, "gw_boot_id": "B1", "seq": 0}),
                self.analyzer({"event": "gateway_status", "gateway_id": self.GW, "state": "online"}),
                self.analyzer({"event": "room_started", "room_session_id": "5/21", "fpmap_id": "m1"}),
                self.analyzer({"event": "status", "components": {"ingest": True, "detector": True}}),
                self.analyzer({"event": "gateway_summary", "gateway_id": self.GW, "state": "online", "last_seq": 40,
                               "batches": 30, "items": 900, "obs_accepted": 800, "missing_batches": 0, "total_missing": 0,
                               "rejected": {}, "receivers": {"OBS-B01": 400, "OBS-B02": 400}, "last_batch_age_s": 0.8}),
                "api-1  | 2026-11-17 10:00:00 INFO c.s.s.c.SensorHeartbeatService : Sensor heartbeat roomId=21 nodeUid=OBS-B01 OFFLINE->ONLINE lastReceivedAt=x",
                "api-1  | 2026-11-17 10:00:00 INFO c.s.s.c.SensorHeartbeatService : Sensor heartbeat roomId=21 nodeUid=OBS-B02 -->ONLINE lastReceivedAt=x"]
        rep = lab_check.Report()
        lab_check.server(rep, args(path=self.write(good), gateway=self.GW, boot="B1", seq=45, nodes="OBS-B01,OBS-B02"))
        self.assertEqual(ids(rep, "FAIL") | ids(rep, "WARN"), set(), rep.items)
        bad = good[:4] + [self.analyzer({"event": "gateway_summary", "gateway_id": self.GW, "state": "online", "last_seq": 40,
                                         "batches": 30, "obs_accepted": 0, "missing_batches": 2, "total_missing": 2,
                                         "rejected": {"unknown_receiver": 900}, "receivers": {},
                                         "last_batch_age_s": 0.8}),
                          "api-1  | WARN Sensor heartbeat unknown node roomId=21 nodeUid=OBS-B09 (not registered in this room)",
                          "api-1  | WARN Sensor heartbeat roomId=21 nodeUid=OBS-B02 ONLINE->OFFLINE lastReceivedAt=x"]
        rep = lab_check.Report()
        lab_check.server(rep, args(path=self.write(bad), gateway=self.GW, boot="B1", seq=900, nodes="OBS-B01,OBS-B02"))
        self.assertTrue({"S2", "S3", "S4", "S11"} <= ids(rep, "FAIL"), rep.items)
        self.assertTrue({"S5", "S6", "S12"} <= ids(rep, "WARN"), rep.items)

    def test_context_and_api_auth(self):
        """LR-02 분석 대상 고사실 0 → S13 FAIL, LR-04 분석기 401 → S14 FAIL."""
        logs = [self.analyzer({"event": "context_changed", "source": "api", "rooms": 0, "room_session_ids": []}),
                self.analyzer({"event": "sink_auth_failed", "reason": "http_401"})]
        rep = lab_check.Report()
        lab_check.server(rep, args(path=self.write(logs), gateway=self.GW, boot="B1", seq=1, nodes="OBS-B01"))
        self.assertTrue({"S13", "S14"} <= ids(rep, "FAIL"), rep.items)
        ok = [self.analyzer({"event": "context_changed", "source": "api", "rooms": 1, "room_session_ids": ["7"]})]
        rep = lab_check.Report()
        lab_check.server(rep, args(path=self.write(ok), gateway=self.GW, boot="B1", seq=1, nodes="OBS-B01"))
        self.assertIn("S13", ids(rep, "PASS"))
        self.assertIn("S14", ids(rep, "PASS"))


class ClockTest(unittest.TestCase):
    def test_clock_skew_levels(self):
        date = "Tue, 17 Nov 2026 01:00:00 GMT"
        base = 1794877200.0   # 위 시각(UTC)
        for delta, want in ((0.5, "PASS"), (-3, "WARN"), (6, "FAIL"), (-130, "FAIL")):
            rep = lab_check.Report()
            lab_check.clock(rep, date, base + delta)
            self.assertEqual(rep.items[0]["status"], want, (delta, rep.items))
        rep = lab_check.Report()
        lab_check.clock(rep, None, base)
        self.assertEqual(rep.items[0]["status"], "SKIP")


class ResultTest(unittest.TestCase):
    """측정 뒤 구간표로 결과 체크리스트를 만든다: 유효·무효를 데이터 근거로 가른다."""

    def test_segment_verdicts_and_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            day = "2026-11-17"
            t0 = time.mktime(time.strptime(f"{day} 10:00:00", "%Y-%m-%d %H:%M:%S"))
            rec = Path(d) / "20261117T010000Z-aa11.jsonl"
            rows = [{"t_host_ms": int((t0 - 60) * 1000), "src": "session", "gateway_id": "pr1-abcd1234",
                     "gw_boot_id": "20261117T010000Z-aa11", "nodes": ["OBS-B01", "OBS-B02"]}]
            for sec in range(0, 1800, 1):              # 10:00~10:30, 초당 센서별 1건
                for oid in ("OBS-B01", "OBS-B02"):
                    if oid == "OBS-B02" and 1300 <= sec < 1330:   # 구간 3 에서 30초 끊김
                        continue
                    pat = "P1" if (600 <= sec < 1200 and oid == "OBS-B01") else ""
                    rows.append({"t_host_ms": int((t0 + sec) * 1000), "src": "node",
                                 "msg": {"type": "obs", "observer_id": oid, "device_token": "cd" * 8, "ble_name_pattern": pat}})
            rec.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n", encoding="utf-8")
            os.utime(rec, (t0 + 1800, t0 + 1800))
            seg = Path(d) / "seg.csv"
            seg.write_text("id,start,end,glasses,seat,note\n1,10:00,10:09,off,,대조\n2,10:10,10:19,on,P2,\n"
                           "3,10:20,10:29,off,,\n", encoding="utf-8")
            log = Path(d) / "sensor-agent.log"
            log.write_text("2026-11-17 09:59:00.000 INFO [시작] 서버=x\n"
                           "2026-11-17 10:21:40.000 WARNING [경고] 센서 B2(OBS-B02) ONLINE→OFFLINE · 마지막 수신 10.2초 전\n",
                           encoding="utf-8")
            def ev(sec, **kw):
                ts = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t0 + sec)) + ".000Z"
                return "glasses-analyzer-1  | " + json.dumps({"ts": ts, "level": "INFO", **kw})
            srv = Path(d) / "server.log"
            srv.write_text("\n".join([
                ev(300, event="gateway_summary", gateway_id="pr1-abcd1234", obs_accepted=500, rejected={}),
                ev(900, event="gateway_summary", gateway_id="pr1-abcd1234", obs_accepted=500, rejected={}),
                ev(605, event="status", inference_ms={"p95": 120.5}, queue_wait_ms={"p95": 3.0}),
                ev(640, event="alert", kind="CREATED", track_id="t1", max_raw_score=0.91, lag_ms=800),
                ev(700, event="event_sent", track_id="t1", loc_state="HOLD", decision_lag_ms=900),
                ev(760, event="event_sent", track_id="t1", loc_state="CONFIRMED", seat_fp="P2", seat_layout="seat-p2",
                   seat_label="2", top_p=0.83, decision_lag_ms=950),
                ev(905, event="gateway_summary", gateway_id="pr1-abcd1234", obs_accepted=500, rejected={},
                   ingest_lag_ms={"p95": 1500, "max": 4000}),
                ev(1500, event="gateway_summary", gateway_id="pr1-abcd1234", obs_accepted=0,
                   rejected={"unknown_receiver": 40})]) + "\n", encoding="utf-8")
            out = Path(d) / "result.md"
            orig = lab_check.signull_dirs, lab_check.load_cfg
            lab_check.signull_dirs = lambda: (Path(d), None)
            lab_check.load_cfg = lambda _r: {"record_dir": d, "nodes": {"OBS-B01": "B1", "OBS-B02": "B2"}}
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = lab_check.main(["--json", "result", str(seg), "--date", day, "--log", str(log), "--server", str(srv),
                                           "--out", str(out)])
            finally:
                lab_check.signull_dirs, lab_check.load_cfg = orig
            md = out.read_text(encoding="utf-8")
            self.assertEqual(code, 1)                      # 구간 3 무효 때문(성능 값은 종료 코드에 영향 없음)
            self.assertIn("| 1 | 10:00:00–10:09:00 | 9.0 | off |  | **유효** |", md)
            self.assertIn("| 2 | 10:10:00–10:19:00 | 9.0 | on | P2 | **유효** |", md)
            self.assertIn("| 3 | 10:20:00–10:29:00 | 9.0 | off |  | **무효** |", md)
            self.assertIn("[ ] G2", md)                     # 구간 3 OBS-B02 30초 공백
            self.assertIn("[ ] G6", md)                     # 노트북 로그 센서 끊김
            self.assertIn("[ ] G7", md)                     # 서버 unknown_receiver
            self.assertIn("1건 CREATED#t1", md)             # 경보는 기록만
            self.assertIn("- [i] M1 탐지: 경보 트랙 수·첫 경보까지 — 트랙 1개 · 첫 경보 40초 · 최대 점수 0.910", md)
            self.assertIn("첫 확정 160초 · 마지막 확정 자리 2(p=0.83) · 구간표 자리 P2 일치 1/1", md)
            self.assertIn('{"HOLD": 1, "CONFIRMED": 1}', md)
            self.assertIn("수집 지연 p95 최댓값 1500 ms(최대 4000 ms) · 추론 p95 120.5 ms", md)
            self.assertIn("- [i] M1 오경보 후보(안경 없음): 경보 트랙 수·첫 경보까지 — 트랙 0개 · 첫 경보 없음", md)
            self.assertIn("| 1 | 유효 | off |  | 트랙 0개 · 첫 경보 없음 | 사건 없음 |", md)
            self.assertIn("칸 비율 100%", md)
            self.assertNotIn("None", md)
            self.assertIn("## 성능 요약 (값만, 판정 없음)", md)
            self.assertNotIn("cdcd", md)


if __name__ == "__main__":
    unittest.main()
