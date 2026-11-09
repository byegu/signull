"""실시간 관측(live)·요약(live-summary) 테스트: 가짜 노드(pty)로 시리얼 경로, 손계산 요약 지표."""

import json
import os
import pty
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from pathlib import Path

from aiglass import live, live_dsum, live_onset, live_summary, live_traffic
from aiglass.common import load_config

EXP = "EXP-010-x01-signals"


def filled_config() -> dict:
    return load_config(f"experiments/{EXP}/config.json")


class FakeNode(threading.Thread):
    """명령을 받아 기록하고, START 후 obs 줄 3개를 보낸다."""

    def __init__(self, fd):
        super().__init__(daemon=True)
        self.fd, self.cmds = fd, []

    def send(self, obj):
        os.write(self.fd, (json.dumps(obj) + "\n").encode())

    def run(self):
        self.send({"type": "hello", "fw": "node_ble-0.2.0", "observer_id": "OBS-C5-BLE", "modality": "ble"})
        os.write(self.fd, b"I (123) not json log line\n")
        buf = b""
        while True:
            try:
                buf += os.read(self.fd, 1024)
            except OSError:
                return
            *lines, buf = buf.split(b"\n")
            for ln in lines:
                cmd = ln.decode().strip()
                self.cmds.append(cmd)
                self.send({"type": "ack", "cmd": cmd.split(" ")[0].upper()})
                if cmd == "START":
                    self.burst()

    def burst(self, t0=1000):
        for i, rssi in enumerate((-50, -52, -48)):
            self.send({"type": "obs", "observer_id": "OBS-C5-BLE", "t_dev_ms": t0 + 100 * i,
                       "modality": "ble", "device_token": "abcd" * 4, "rssi_dbm": rssi,
                       "ble_pdu_type": "ADV_IND", "ble_company_id": "0x05D6",
                       "ble_service_uuids": "", "ble_ad_types": "01;FF"})


class LiveSerialTest(unittest.TestCase):
    def test_manual_recording_without_key(self):
        master, slave = pty.openpty()
        node = FakeNode(master)
        node.start()
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(live, "ROOT", Path(tmp)), \
                unittest.mock.patch.object(live.anonymize, "DEFAULT_KEY_DIR", Path(tmp) / "keys"):
            ready, stop = threading.Event(), threading.Event()
            hub = live.run(filled_config(), "serial", os.ttyname(slave), None, 0, "OBS-C5-BLE",
                           True, 1.0, ready=ready, stop=stop)
            self.assertTrue(ready.wait(3))
            url = f"http://127.0.0.1:{hub.server.server_address[1]}"
            post = lambda path, body: json.loads(urllib.request.urlopen(
                urllib.request.Request(url + path, data=body, method="POST")).read())
            info = json.loads(urllib.request.urlopen(url + "/info").read())
            self.assertIn("pairing", info["settings"]["states"])
            self.assertTrue(info["rec"]["allowed"])
            self.assertIsNone(info["rec"]["active"], "시작 전에는 녹화하지 않는다")
            for _ in range(50):
                if "START" in node.cmds:
                    break
                time.sleep(0.1)
            time.sleep(0.3)                          # START 직후 obs 3개는 녹화 전 → 저장 안 됨
            self.assertFalse((Path(tmp) / "data").exists())
            post("/marker", b'{"state":"pairing"}')  # 녹화 전 상태 → 시작 시 이어 붙음
            st = post("/record", b'{"on":true}')
            path = Path(tmp) / st["active"]
            node.burst(5000)
            for _ in range(50):
                if path.read_text().count('"type": "obs"') >= 3:
                    break
                time.sleep(0.1)
            post("/marker", b'{"state":"photo"}')
            st = post("/record", b'{"on":false}')
            self.assertIsNone(st["active"])
            node.burst(9000)                          # 중지 후 → 저장 안 됨
            time.sleep(0.3)
            st2 = post("/record", b'{"on":true}')
            post("/record", b'{"on":false}')
            stop.set()
            time.sleep(0.3)
            hub.server.shutdown()
            text = path.read_text()
            recs = [json.loads(x) for x in text.splitlines()]
            files = hub.rec_files

        self.assertTrue(any(c.startswith("KEY ") for c in node.cmds), "노드는 키를 받아야 한다")
        self.assertNotIn("KEY ", text, "키는 기록하지 않는다")
        self.assertNotIn("not json", text, "로그 줄은 기록하지 않는다")
        self.assertEqual(recs[0]["src"], "session")
        self.assertTrue(recs[0]["detail"])
        obs = [r for r in recs if r["src"] == "node" and r["msg"]["type"] == "obs"]
        self.assertEqual([o["msg"]["t_dev_ms"] for o in obs], [5000, 5100, 5200])
        self.assertEqual([r["state"] for r in recs if r["src"] == "marker"], ["pairing", "photo"])
        self.assertEqual(len(files), 2, "녹화마다 새 파일")
        self.assertNotEqual(st2["active"], files[0])

    def test_unrecorded_when_config_invalid(self):
        cfg = filled_config()
        cfg["data_status"] = "unknown"  # 검증 실패 → 녹화 막힘
        master, slave = pty.openpty()
        FakeNode(master).start()
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(live, "ROOT", Path(tmp)), \
                unittest.mock.patch.object(live.anonymize, "DEFAULT_KEY_DIR", Path(tmp) / "keys"):
            ready, stop = threading.Event(), threading.Event()
            hub = live.run(cfg, "serial", os.ttyname(slave), None, 0, None, True, 1.0, ready=ready, stop=stop)
            req = urllib.request.Request(f"http://127.0.0.1:{hub.server.server_address[1]}/record",
                                         data=b'{"on":true}', method="POST")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 409)
            self.assertIsNone(hub.recorder)
            self.assertFalse((Path(tmp) / "data").exists())
            stop.set()
            hub.server.shutdown()

    def test_marker_rejects_free_text(self):
        hub = live.Hub(live.live_settings({}))
        server = live.ThreadingHTTPServer(("127.0.0.1", 0), live.make_handler(hub))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/marker",
                                     data=b'{"state":"name of a person"}', method="POST")
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(req)
        server.shutdown()


class SetupCommandsTest(unittest.TestCase):
    def test_channel_after_stop_before_start(self):
        cmds = live.setup_commands("OBS-C5-WIFI", False, [], 11)
        self.assertEqual(cmds[0], "STOP", "CH 는 STOP 상태에서만 받는다")
        self.assertIn("CH 11", cmds)
        self.assertFalse(any(c.startswith("CH") for c in live.setup_commands("OBS-C5-BLE", True, [])))

    def test_traffic_default_off(self):
        self.assertIn("TRAFFIC OFF", live.setup_commands("OBS-C5-WIFI", False, [], 6))
        cmds = live.setup_commands("OBS-C5-WIFI", False, [], 6, traffic=True)
        self.assertIn("TRAFFIC ON", cmds)
        self.assertLess(cmds.index("TRAFFIC ON"), len(cmds), "START 는 run_serial 이 마지막에 보낸다")


class ClockTest(unittest.TestCase):
    def test_min_offset_and_reboot(self):
        c = live.ClockAligner()
        self.assertEqual(c.host_ms("A", 1000, 5030), 5030)   # 오프셋 4030
        self.assertEqual(c.host_ms("A", 1100, 5120), 5120)   # 더 작은 지연 4020 → 갱신
        self.assertEqual(c.host_ms("A", 1200, 5300), 5220)   # 지연 큼 → 기존 오프셋 4020
        self.assertEqual(c.host_ms("A", 10, 90000), 90000)   # 재부팅(되감김) → 재설정


class SummaryTest(unittest.TestCase):
    def test_hand_computed(self):
        t0 = 1_000_000
        header = {"src": "session", "t_host_ms": t0, "watch": {"company_ids": ["0x05D6"], "service_uuids": [],
                                                                  "name_patterns": []}}
        def o(t, tdev, rssi, tok="tokA", cid="0x05D6"):
            return {"type": "obs", "t_host_ms": t0 + t, "t_dev_ms": tdev, "rssi_dbm": rssi, "modality": "ble",
                    "observer_id": "OBS", "device_token": tok, "ble_company_id": cid, "ble_pdu_type": "ADV_IND"}
        markers = [{"t_host_ms": t0 + 1000, "state": "pairing"}, {"t_host_ms": t0 + 11000, "state": "connected_idle"}]
        obs = [o(500, 500, -70, "tokB", ""),                                   # unlabeled
               o(2000, 2000, -50), o(2100, 2100, -54), o(2300, 2300, -52), o(2400, 2400, -60),  # pairing
               o(21000, 21000, -65)]                                           # connected_idle, 끝 = 21 s
        rows, segs = live_summary.summarize(header, obs, markers, header["watch"])
        p = next(r for r in rows if r["state"] == "pairing")
        self.assertEqual(p["n"], 4)
        self.assertAlmostEqual(p["state_duration_s"], 10.0)
        self.assertAlmostEqual(p["rate_hz"], 0.4)
        self.assertEqual(p["rssi_median"], -53.0)        # (-54 + -52)/2
        self.assertEqual(p["itvl_median_ms"], 100)        # 간격 100, 200, 100
        self.assertEqual(p["rssi_min"], -60.0)
        self.assertEqual(p["watch"], "cid")
        self.assertEqual([s["state"] for s in segs], ["unlabeled", "pairing", "connected_idle"])
        self.assertEqual(segs[0]["n_watch_obs"], 0)
        self.assertAlmostEqual(segs[2]["duration_s"], 10.0)
        self.assertEqual(segs[2]["n_obs"], 1)            # 기록 끝 시각의 관측 포함


class OnsetTest(unittest.TestCase):
    def test_hand_computed(self):
        t0 = 1_000_000
        header = {"src": "session", "t_host_ms": t0}
        def o(t, tok, rssi=-40, kind="beacon"):
            return {"type": "obs", "t_host_ms": t0 + t, "t_dev_ms": t, "rssi_dbm": rssi, "modality": "wifi",
                    "device_token": tok, "wifi_frame_subtype": kind, "channel": 6, "wifi_mac_randomized": 0}
        # connected_idle 0–30 s, media_transfer 30–60 s, connected_idle 60–100 s. 창 W = 20 s
        markers = [{"t_host_ms": t0, "state": "connected_idle"}, {"t_host_ms": t0 + 30000, "state": "media_transfer"},
                   {"t_host_ms": t0 + 60000, "state": "connected_idle"}]
        obs = ([o(32000 + 1000 * i, "glass", -40 - i) for i in range(4)]      # 32,33,34,35 s → 후보
               + [o(65000, "glass")]                                            # post 창 [60,80) 안 1건
               + [o(31000 + 1000 * i, "bg") for i in range(5)] + [o(15000, "bg")]  # 직전 창 [10,30) 에 있음 → 제외
               + [o(40000, "few"), o(41000, "few")]                             # 2건 < min_obs 3 → 제외
               + [o(5000, "old")] + [o(50000 + 100 * i, "old") for i in range(3)]  # 5 s 는 창 밖 → 후보
               + [o(100000, "end")])
        rows, n = live_onset.onset_rows("f.jsonl", header, obs, markers, "media_transfer", 20, 3)
        self.assertEqual(n, 1)
        by = {r["device_token"]: r for r in rows}
        self.assertEqual(sorted(by), ["glass", "old"])
        g = by["glass"]
        self.assertEqual((g["in_n"], g["post_n"]), (4, 1))
        self.assertAlmostEqual(g["onset_s"], 2.0)
        self.assertAlmostEqual(g["stop_s"], -25.0)        # 35 − 60
        self.assertEqual(g["rssi_median"], -41.5)         # (-41 + -42)/2
        self.assertEqual(g["rssi_max"], -40.0)
        self.assertAlmostEqual(g["pre_cover_s"], 20.0)
        self.assertAlmostEqual(g["post_cover_s"], 20.0)
        rows2, _ = live_onset.onset_rows("f.jsonl", header, obs, markers[1:2], "media_transfer", 40, 3)
        self.assertAlmostEqual(rows2[0]["pre_cover_s"], 30.0, msg="기록 시작에 걸린 창은 짧게 보고")
        rep = live_onset.repeat_rows(rows + [{**g, "file": "g.jsonl", "onset_s": 1.0}], 2)
        self.assertEqual((rep[0]["device_token"], rep[0]["k"], rep[0]["n_segments"]), ("glass", 2, 2))
        self.assertEqual(rep[0]["onset_s_list"], "2.0;1.0")


class TrafficTest(unittest.TestCase):
    @staticmethod
    def tr(t_dev, t_host, n_data, rssi, ch=6, misc=0, nbytes=0):
        return {"type": "traffic", "observer_id": "W", "t_dev_ms": t_dev, "t_host_ms": t_host, "channel": ch,
                "n_data": n_data, "n_qos": 0, "n_nullfn": 0, "n_ctrl": 0, "n_misc": misc, "data_bytes": nbytes,
                "n_dir": [0, n_data, 0, 0], "n_data_rssi": rssi, "n_misc_rssi": [0, 0, 0, misc],
                "n_fmt": [0, n_data, 0, 0, 0, 0, 0, 0]}

    def test_hand_computed(self):
        t0 = 1_000_000
        # off 0–10 s, media_transfer 10–25 s. traffic 줄: 호스트 0,5,10,15,20,25 s (보드 시각 +100 s)
        markers = [{"t_host_ms": t0, "state": "off"}, {"t_host_ms": t0 + 10000, "state": "media_transfer"}]
        T = lambda i, n, r, **kw: self.tr(100000 + 5000 * i, t0 + 5000 * i, n, r, **kw)
        recs = [T(0, 0, [0, 0, 0, 0]), T(1, 10, [0, 0, 0, 10]), T(2, 30, [0, 0, 0, 30], nbytes=5000),
                T(3, 130, [50, 50, 0, 30], nbytes=105000), T(4, 330, [150, 150, 0, 30], nbytes=205000),
                T(5, 335, [150, 150, 0, 35], nbytes=205000)]
        segs = live_summary.segments(markers, t0, t0 + 25000)
        rows, st = live_traffic.intervals(recs, segs, t0)
        self.assertEqual(len(rows), 5)
        self.assertEqual(st["n_straddle"], 0, "구간 경계가 marker 와 같으면 걸침 아님")
        self.assertEqual([r["state"] for r in rows], ["off", "off", "media_transfer", "media_transfer", "media_transfer"])
        self.assertAlmostEqual(rows[2]["data_hz"], 20.0)           # (130-30)/5
        self.assertAlmostEqual(rows[2]["data_kBps"], 20.0)         # 100000 B / 5 s / 1000
        self.assertAlmostEqual(rows[2]["rssi_b0_hz"], 10.0)
        by = {r["state"]: r for r in live_traffic.by_state(rows, "off")}
        self.assertAlmostEqual(by["off"]["mean_data_hz"], 3.0)     # 30 / 10 s
        self.assertAlmostEqual(by["media_transfer"]["mean_data_hz"], 305 / 15)
        self.assertAlmostEqual(by["media_transfer"]["median_data_hz"], 20.0)   # 20, 40, 1
        self.assertAlmostEqual(by["media_transfer"]["max_data_hz"], 40.0)
        self.assertAlmostEqual(by["media_transfer"]["base_ratio_data"], (305 / 15) / 3.0)
        self.assertAlmostEqual(by["off"]["base_ratio_data"], 1.0)

    def test_reset_channel_and_straddle(self):
        t0 = 0
        markers = [{"t_host_ms": 7000, "state": "media_transfer"}]
        recs = [self.tr(0, 0, 0, [0] * 4), self.tr(5000, 5000, 10, [0, 0, 0, 10]),
                self.tr(10000, 10000, 20, [0, 0, 0, 20]),                 # 5–10 s 는 7 s marker 에 걸침
                self.tr(1000, 15000, 2, [0, 0, 0, 2]),                    # 재부팅(보드 시각·카운터 되돌아감)
                self.tr(6000, 20000, 9, [0, 0, 0, 9], ch=11), self.tr(11000, 25000, 19, [0, 0, 0, 19], ch=11)]
        segs = live_summary.segments(markers, t0, 25000)
        rows, st = live_traffic.intervals(recs, segs, t0)
        # 보드 시각 순 정렬: 0,1000(ch6,2),5000,6000(ch11),10000,11000 → 차이가 음수·채널 변경인 쌍은 버림
        self.assertGreaterEqual(st["n_reset"] + st["n_channel_change"], 1)
        self.assertTrue(all(r["data_hz"] >= 0 for r in rows))

    def test_run_requires_traffic_lines(self):
        cfg = filled_config()
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.jsonl"
            f.write_text(json.dumps({"src": "session", "t_host_ms": 0}) + "\n", encoding="utf-8")
            with self.assertRaises(live_traffic.DataError):
                live_traffic.run(cfg, str(f))


class DsumTest(unittest.TestCase):
    WATCH = {"company_ids": [], "service_uuids": [], "name_patterns": [], "wifi_tokens": ["aaaaaaaaaaaaaaaa"]}

    @staticmethod
    def d(t, tok, n, rssi_mean, rssi_max, nbytes=0, tods=0, fromds=0, fmt=2, win=500):
        return {"type": "dsum", "observer_id": "W", "t_dev_ms": t, "t_host_ms": t, "win_ms": win, "channel": 6,
                "modality": "wifi", "device_token": tok, "n": n, "n_null": 0, "n_tods": tods, "n_fromds": fromds,
                "bytes": nbytes, "rssi_mean": rssi_mean, "rssi_max": rssi_max, "rssi_min": rssi_max - 10,
                "fmt_mask": fmt, "wifi_oui": "", "wifi_mac_randomized": 1}

    def test_setup_commands(self):
        cmds = live.setup_commands("OBS-C5-WIFI", False, [], 6, dsum_ms=500)
        self.assertIn("DWIN 500", cmds)
        self.assertIn("DSUM ON", cmds)
        self.assertLess(cmds.index("DWIN 500"), cmds.index("DSUM ON"))
        self.assertIn("DSUM OFF", live.setup_commands("OBS-C5-WIFI", False, [], 6))

    def test_watch_token_marks_not_filters(self):
        self.assertEqual(live.watch_match({"modality": "wifi", "device_token": "AAAAAAAAAAAAAAAA"}, self.WATCH), "token")
        self.assertEqual(live.watch_match({"modality": "wifi", "device_token": "bbbbbbbbbbbbbbbb"}, self.WATCH), "")

    def test_hand_computed(self):
        header = {"src": "session", "t_host_ms": 0}
        # off 0–10 s, media_transfer 10–20 s
        markers = [{"t_host_ms": 0, "state": "off"}, {"t_host_ms": 10000, "state": "media_transfer"}]
        recs = [self.d(10500, "aaaaaaaaaaaaaaaa", 100, -40.0, -35, nbytes=100000, fromds=100, fmt=0b100),
                self.d(11000, "aaaaaaaaaaaaaaaa", 300, -44.0, -38, nbytes=300000, fromds=300, fmt=0b010),
                self.d(12000, "bbbbbbbbbbbbbbbb", 5, -80.0, -78, tods=5),
                self.d(3000, "bbbbbbbbbbbbbbbb", 5, -82.0, -79, tods=5),
                self.d(20000, "bbbbbbbbbbbbbbbb", 2, -81.0, -80)]   # 기록 끝 시각 → 마지막 상태
        rows = live_dsum.summarize(header, recs, markers, self.WATCH)
        by = {(r["state"], r["device_token"][:1]): r for r in rows}
        g = by[("media_transfer", "a")]
        self.assertEqual(g["watch"], "token")
        self.assertEqual(g["frames"], 400)
        self.assertAlmostEqual(g["frames_hz"], 40.0)                 # 400 / 10 s
        self.assertAlmostEqual(g["kBps"], 40.0)                      # 400000 B / 10 s / 1000
        self.assertAlmostEqual(g["rssi_mean"], (100 * -40 + 300 * -44) / 400)
        self.assertEqual(g["rssi_max"], -35)
        self.assertAlmostEqual(g["active_ratio"], 0.1)              # 창 2개 × 0.5 s / 10 s
        self.assertAlmostEqual(g["fromds_ratio"], 1.0)
        self.assertEqual(g["fmt"], "11g|ht")
        self.assertEqual(by[("media_transfer", "b")]["frames"], 7)  # 5 + 2(끝 시각)
        self.assertEqual(by[("off", "b")]["watch"], "")
        self.assertEqual(rows[0]["watch"], "token", "상태 안에서 watch 송신원이 먼저")

    def test_onset_includes_dsum(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.jsonl"
            lines = [{"src": "session", "t_host_ms": 0}, {"src": "marker", "t_host_ms": 0, "state": "off"},
                     {"src": "marker", "t_host_ms": 30000, "state": "media_transfer"}]
            lines += [{"src": "node", "t_host_ms": 31000 + 500 * i,
                       "msg": {k: v for k, v in self.d(31000 + 500 * i, "aaaaaaaaaaaaaaaa", 50, -42.0, -40).items()
                               if k != "t_host_ms"}} for i in range(4)]
            f.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            header, obs, markers = live_summary.load_session(f, include_dsum=True)
            self.assertEqual(len(obs), 4)
            self.assertEqual(len(live_summary.load_session(f)[1]), 0, "live-summary 에는 dsum 을 넣지 않는다")
            rows, n = live_onset.onset_rows("s.jsonl", header, obs, markers, "media_transfer", 20, 3, self.WATCH)
            self.assertEqual((n, len(rows)), (1, 1))
            self.assertEqual(rows[0]["watch"], "token")
            self.assertEqual(rows[0]["kinds"], "data_sum")


if __name__ == "__main__":
    unittest.main()


class ChannelScanTest(unittest.TestCase):
    """화면의 채널 이동·탐색: 보낸 명령 순서, 채널별 강신호 집계, 녹화 중 거부, 끝나면 가장 강한 채널로 이동."""

    def make_hub(self):
        settings = live.live_settings({"live": {"watch": {"wifi_tokens": ["aa" * 8]}}})
        hub = live.Hub(settings, None, False)
        sent = []
        hub.write_cmd = lambda c, log=True: sent.append(c)
        return hub, sent

    def test_set_channel_sends_stop_ch_start(self):
        hub, sent = self.make_hub()
        hub.set_channel(36)
        self.assertEqual(sent, ["STOP", "CH 36", "START"])
        self.assertEqual(hub.channel, 36)
        with self.assertRaises(live.ConfigError):
            hub.set_channel(14)

    def test_scan_row_counts_only_current_channel_and_strong(self):
        hub, _ = self.make_hub()
        hub.scan = {"ch": 6, "tx": {}}
        obs = lambda tok, r, ch=6: {"type": "obs", "modality": "wifi", "device_token": tok, "rssi_dbm": r, "channel": ch}
        for m in [obs("aa" * 8, -30), obs("aa" * 8, -35), obs("bb" * 8, -70), obs("cc" * 8, -20, ch=1),
                  {"type": "dsum", "modality": "wifi", "device_token": "aa" * 8, "n": 10, "rssi_max": -32, "channel": 6}]:
            hub.publish_msg(m, 0)
        row = live.scan_row(6, hub.scan["tx"], hub.settings["watch"], 3.0)
        self.assertEqual((row["n_tx"], row["strong_tx"], row["strong_frames"], row["max_rssi"]), (2, 1, 12, -30))
        self.assertEqual(row["top"][0], {"tok": "aaaaaaaa", "frames": 12, "rssi_max": -30, "kinds": "data+mgmt",
                                         "watch": "token"})

    def test_scan_refused_while_recording(self):
        hub, _ = self.make_hub()
        hub.recorder = object()
        with self.assertRaises(live.ConfigError):
            hub.start_scan([1, 6], 1.0)

    def test_scan_moves_to_strongest_channel(self):
        hub, sent = self.make_hub()
        hub.channel = 1
        hub.scan_stop.wait = lambda s: hub.publish_msg(
            {"type": "obs", "modality": "wifi", "device_token": "dd" * 8, "rssi_dbm": -30 if hub.scan["ch"] == 6 else -80,
             "channel": hub.scan["ch"]}, 0)
        hub.scan = {"ch": None, "tx": {}}
        hub._scan_loop([1, 6, 11], 1.0)
        self.assertIsNone(hub.scan)
        self.assertEqual(hub.channel, 6)
        self.assertEqual(sent[-3:], ["STOP", "CH 6", "START"])
        done = [e for e in hub.pending if e["k"] == "scan_done"][0]
        self.assertEqual(done["best"], 6)

    def test_probe_req_ignored(self):
        hub, _ = self.make_hub()
        hub.scan = {"ch": 2, "tx": {}}
        hub.publish_msg({"type": "obs", "modality": "wifi", "device_token": "ee" * 8, "rssi_dbm": -19, "channel": 2,
                         "wifi_frame_subtype": "probe_req"}, 0)
        self.assertEqual(hub.scan["tx"], {})

    def test_hunt_locks_on_first_strong_channel(self):
        hub, sent = self.make_hub()

        def fake_set(ch):
            hub.channel = ch
            if ch == 7:  # 안경 AP 비컨이 ch7 에서만 들린다고 가정
                for _ in range(3):
                    hub.publish_msg({"type": "obs", "modality": "wifi", "device_token": "ff" * 8, "rssi_dbm": -28,
                                     "channel": 7, "wifi_frame_subtype": "beacon"}, 0)
        hub.set_channel = fake_set
        hub._hunt_loop([1, 6, 7, 11], 0.05, timeout_s=5)
        self.assertEqual(hub.channel, 7)
        done = [e for e in hub.pending if e["k"] == "scan_done"][0]
        self.assertEqual((done["best"], done["hunt"]), (7, True))
        self.assertTrue(hub.recorder is None)

    def test_hunt_allowed_while_recording(self):
        hub, _ = self.make_hub()
        hub.recorder = object()
        hub.set_channel = lambda ch: None
        hub.start_scan([1], 0.3, hunt=True)
        hub.scan_stop.set()

    def test_hunt_catches_weak_watch_token(self):
        hub, _ = self.make_hub()  # watch wifi_tokens = ["aa"*8]

        def fake_set(ch):
            hub.channel = ch
            if ch == 11:
                hub.publish_msg({"type": "dsum", "modality": "wifi", "device_token": "aa" * 8, "n": 1, "rssi_max": -80,
                                 "channel": 11}, 0)
        hub.set_channel = fake_set
        hub._hunt_loop([1, 6, 11], 0.05, timeout_s=5)
        self.assertEqual(hub.channel, 11)

    def test_follow_relocks_after_lost(self):
        hub, _ = self.make_hub()
        plan = iter([6, 1])  # 첫 전송 ch6, 다음 전송 ch1
        state = {"ch": next(plan)}

        def fake_set(ch):
            hub.channel = ch
            if ch == state["ch"]:
                hub.publish_msg({"type": "obs", "modality": "wifi", "device_token": "aa" * 8, "rssi_dbm": -35,
                                 "channel": ch, "wifi_frame_subtype": "assoc_req"}, 0)
        hub.set_channel = fake_set
        locks = []
        orig_push = hub.push

        def push(ev):
            orig_push(ev)
            if ev["k"] == "follow_lock":
                locks.append(ev["ch"])
                if len(locks) == 1:
                    state["ch"] = next(plan)
                else:
                    hub.scan_stop.set()
        hub.push = push
        t = threading.Thread(target=hub._hunt_loop, args=([1, 6, 11], 0.05, None, True, 0.3))
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive())
        self.assertEqual(locks, [6, 1])
        self.assertIn("follow_lost", [e["k"] for e in hub.pending])
        self.assertIsNone(hub.scan)

    def test_hunt_ignores_probe_resp_only_transmitter(self):
        hub, _ = self.make_hub()
        hub.scan = {"ch": 6, "tx": {}, "hunt": True}
        for _ in range(5):
            hub.publish_msg({"type": "obs", "modality": "wifi", "device_token": "bb" * 8, "rssi_dbm": -19, "channel": 6,
                             "wifi_frame_subtype": "probe_resp"}, 0)
        self.assertFalse(hub.scan_hit.is_set())
        for _ in range(2):
            hub.publish_msg({"type": "obs", "modality": "wifi", "device_token": "cc" * 8, "rssi_dbm": -25, "channel": 6,
                             "wifi_frame_subtype": "beacon"}, 0)
        self.assertTrue(hub.scan_hit.is_set())


class ComboTest(unittest.TestCase):
    """node_combo(BLE·Wi-Fi 시분할): SLOT 명령, CH 만 보내기, 찾기는 Wi-Fi 슬롯이 끝날 때까지 기다림."""

    def test_setup_sends_slot(self):
        cmds = live.setup_commands("OBS-C5-COMBO", False, [], None, False, None, {"ble_ms": 200, "wifi_ms": 300})
        self.assertIn("SLOT 200 300", cmds)
        self.assertNotIn("SLOT", " ".join(live.setup_commands("X", False, [])))
        self.assertIn("SLOT 200 300 100", live.setup_commands("X", False, [], slot={"ble_ms": 200, "wifi_ms": 300, "jitter_ms": 100}))
        self.assertEqual(live.live_settings({"live": {"slot": {"ble_ms": 100, "wifi_ms": 400}}})["slot"],
                         {"ble_ms": 100, "wifi_ms": 400})

    def make_hub(self):
        hub = live.Hub(live.live_settings({"live": {"watch": {"wifi_tokens": ["aa" * 8]}}}), None, False)
        sent = []
        hub.write_cmd = lambda c, log=True: sent.append(c)
        hub.status["hello"] = {"type": "hello", "fw": "node_combo-0.1.0"}
        return hub, sent

    def test_combo_channel_change_without_stop(self):
        hub, sent = self.make_hub()
        hub.set_channel(11)
        self.assertEqual(sent, ["CH 11"])

    def test_hunt_waits_for_wifi_slot(self):
        hub, sent = self.make_hub()
        visited = []

        def fake_set(ch):
            visited.append(ch)
            hub.channel = ch

            def later():  # 슬롯 끝 줄이 0.1 s 뒤에 온다. ch 6 슬롯에서만 안경 토큰
                time.sleep(0.1)
                if ch == 6:
                    hub.publish_msg({"type": "dsum", "modality": "wifi", "device_token": "aa" * 8, "n": 3,
                                     "rssi_max": -40, "channel": 6}, 0)
                hub.publish_msg({"type": "slot", "modality": "wifi", "channel": ch, "listen_ms": 300, "n_rx": 5}, 0)
            threading.Thread(target=later, daemon=True).start()
        hub.set_channel = fake_set
        t0 = time.time()
        hub._hunt_loop([1, 6, 11], 0.01, timeout_s=10)
        self.assertEqual(visited, [1, 6])  # ch1 은 슬롯 끝까지 기다렸다가 넘어가고, ch6 에서 고정
        self.assertEqual(hub.channel, 6)
        self.assertLess(time.time() - t0, 3)


class MultiBoardTest(unittest.TestCase):
    """보드 여러 개: 채널 명령은 Wi-Fi 를 듣는 보드에만, 종류별로 다르게."""

    def test_channel_routing(self):
        hub = live.Hub(live.live_settings({}), None, False)
        sent = {"a": [], "b": [], "c": []}
        for p in sent:
            hub.nodes[p] = {"port": p, "send": (lambda c, log=True, p=p: sent[p].append(c)), "observer_id": None,
                            "modality": None, "fw": None, "slot": False}
        hub.write_cmd = hub.broadcast
        hub.node_line(json.dumps({"type": "hb", "observer_id": "OBS-C5-COMBO", "modality": "combo"}), port="a")
        hub.node_line(json.dumps({"type": "hb", "observer_id": "OBS-C3-BLE", "modality": "ble"}), port="b")
        hub.node_line(json.dumps({"type": "hb", "observer_id": "OBS-C5-WIFI", "modality": "wifi"}), port="c")
        hub.set_channel(6)
        self.assertEqual(sent, {"a": ["CH 6"], "b": [], "c": ["STOP", "CH 6", "START"]})
        self.assertTrue(hub.is_combo())
        hub.write_cmd("PING")
        self.assertTrue(all(v[-1] == "PING" for v in sent.values()))

    def test_port_id_count_mismatch(self):
        cfg = load_config("experiments/EXP-011-wifi-traffic/config.json")
        with self.assertRaises(live.ConfigError):
            live.run(cfg, "serial", "/dev/null,/dev/null2", None, 0, "ONLY-ONE", False, 1.0, record=False)


class TcpSourceTest(unittest.TestCase):
    """PORT=tcp:<포트>: 보드가 TCP 로 붙으면 설정 명령을 받고(KEY 는 안 보냄), 줄이 화면에 들어온다. 끊기면 다시 기다린다."""

    def test_tcp_board(self):
        import socket
        s0 = socket.socket()
        s0.bind(("127.0.0.1", 0))
        port = s0.getsockname()[1]
        s0.close()
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(live, "ROOT", Path(tmp)), \
                unittest.mock.patch.object(live.anonymize, "DEFAULT_KEY_DIR", Path(tmp) / "keys"):
            ready, stop = threading.Event(), threading.Event()
            hub = live.run(filled_config(), "serial", f"tcp:{port}", None, 0, None, True, 1.0,
                           ready=ready, stop=stop)
            with self.assertRaises(live.ConfigError):  # tcp 포트에는 ID 를 주지 않는다
                live.run(filled_config(), "serial", f"tcp:{port}", None, 0, "OBS-C1-BLE", True, 1.0, record=False)
            self.assertTrue(ready.wait(3))
            for attempt in range(2):  # 두 번 접속: 끊긴 뒤 다시 받는지
                c = None
                for _ in range(50):
                    try:
                        c = socket.create_connection(("127.0.0.1", port), timeout=2)
                        break
                    except OSError:
                        time.sleep(0.1)
                self.assertIsNotNone(c)
                c.sendall(b'{"type":"hello","fw":"node_ble-0.3.0-net","observer_id":"OBS-C1-BLE","modality":"ble"}\n')
                got, buf = [], b""
                end = time.time() + 5
                while "START" not in got and time.time() < end:
                    buf += c.recv(4096)
                    *ls, buf = buf.split(b"\n")
                    got += [x.decode() for x in ls]
                self.assertFalse(any(g.startswith("ID ") for g in got), "보드에 저장된 ID 를 쓴다")
                self.assertIn("START", got)
                self.assertFalse(any(g.startswith("KEY") for g in got), "키는 네트워크로 보내지 않는다")
                c.sendall(b'{"type":"obs","observer_id":"OBS-C1-BLE","t_dev_ms":5,"modality":"ble",'
                          b'"device_token":"' + b"ab" * 8 + b'","rssi_dbm":-40}\n')
                for _ in range(50):
                    if any(e.get("k") == "obs" for e in list(hub.pending) + list(hub.history)):
                        break
                    time.sleep(0.05)
                self.assertTrue(any(e.get("k") == "obs" for e in list(hub.pending) + list(hub.history)))
                c.close()
                time.sleep(0.8)
            stop.set()


class TcpMultiBoardTest(unittest.TestCase):
    """포트 하나로 보드 여러 대: hello 의 ID 로 구분, 둘 다 START 를 받고, 같은 ID 재접속은 이전 연결을 대체."""

    def test_two_boards_one_port(self):
        import socket
        s0 = socket.socket()
        s0.bind(("127.0.0.1", 0))
        port = s0.getsockname()[1]
        s0.close()
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(live, "ROOT", Path(tmp)), \
                unittest.mock.patch.object(live.anonymize, "DEFAULT_KEY_DIR", Path(tmp) / "keys"):
            ready, stop = threading.Event(), threading.Event()
            hub = live.run(filled_config(), "serial", f"tcp:{port}", None, 0, None, True, 1.0, ready=ready, stop=stop)
            self.assertTrue(ready.wait(3))

            def board(oid):
                for _ in range(50):
                    try:
                        c = socket.create_connection(("127.0.0.1", port), timeout=2)
                        break
                    except OSError:
                        time.sleep(0.1)
                c.sendall(json.dumps({"type": "hello", "fw": "node_ble-0.3.1-net", "observer_id": oid,
                                      "modality": "ble"}).encode() + b"\n")
                got, buf, end = [], b"", time.time() + 5
                while "START" not in got and time.time() < end:
                    buf += c.recv(4096)
                    *ls, buf = buf.split(b"\n")
                    got += [x.decode() for x in ls]
                self.assertIn("START", got)
                return c
            a, b = board("OBS-C1-BLE"), board("OBS-C2-BLE")
            self.assertEqual(sorted(hub.nodes), [f"tcp:{port}/OBS-C1-BLE", f"tcp:{port}/OBS-C2-BLE"])
            a2 = board("OBS-C1-BLE")  # 같은 보드 재접속
            time.sleep(0.8)
            self.assertEqual(sorted(hub.nodes), [f"tcp:{port}/OBS-C1-BLE", f"tcp:{port}/OBS-C2-BLE"])
            for c in (a, b, a2):
                c.close()
            stop.set()
