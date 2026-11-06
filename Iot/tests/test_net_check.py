"""다중 센서 수신 검증: 손계산 지표(net_check), 화면 상태 판정·pin 요약(live_health), 가짜 UDP 보드 여러 개(유실·재부팅·
오프라인) → 기록 → 지표·재생. 모두 합성 입력이며 측정값이 아니다."""

import json
import socket
import struct
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

from aiglass import live, live_health, net_check, net_udp
from aiglass.common import ConfigError, resolve

S = {"stale_s": 3.0, "offline_s": 10.0, "window_s": 10.0, "coobs_window_s": 1.0, "ref_cids": ["0xFFFF"],
     "ref_tokens": [], "end_margin_extra_ms": 500.0, "batch_ms_default": 1000.0, "restore_state": "ap_on"}


def node(t, msg, port=None, boot_id=None):
    r = {"t_host_ms": t, "src": "node", "msg": msg}
    if port:
        r["port"] = port
    if boot_id is not None:
        r["boot_id"] = boot_id
    return r


def hand_record() -> dict:
    """센서 A(UDP, boot 7) + B(USB, 재부팅 1회, 13 s 공백). 시행 0–20 s."""
    lines = [{"t_host_ms": 0, "src": "session", "experiment_id": "EXP-TEST"}]
    pa = "udp:17777/A"
    # A hb: 기기 1000/6000/11000/16000 ms, n_out 0/10/20/30, 수신 = 기기 + 2000
    for i, (td, n) in enumerate([(1000, 0), (6000, 10), (11000, 20), (16000, 30)]):
        lines.append(node(td + 2000, {"type": "hb", "observer_id": "A", "t_dev_ms": td, "n_out": n, "net_batch_ms": 1000,
                                      "net_proto": "udp", "n_net_drop": [0, 0, 5, 5][i], "b_tx": 1000 * i}, pa, 7))
    a_obs = [1500 + 500 * k for k in range(10)] + [6500 + 500 * k for k in range(10) if 6500 + 500 * k != 8000] \
        + [11500 + 500 * k for k in range(10)] + [16100, 16300, 16500]
    for td in a_obs:
        host = td + 2000 + (1000 if td == 9000 else 0)
        cid = "0xFFFF" if td in (1500, 14500) else ""
        lines.append(node(host, {"type": "obs", "observer_id": "A", "t_dev_ms": td, "device_token": "aa" * 8,
                                 "rssi_dbm": -50, "ble_company_id": cid}, pa, 7))
    for t, seq in [(3000, 0), (8000, 1), (13000, 3), (13100, 3), (18000, 4)]:
        lines.append({"t_host_ms": t, "src": "dgram", "port": pa, "observer_id": "A", "boot_id": 7, "seq": seq,
                      "n_msgs": 5, "wire_len": 100, "raw_len": 90, "bad_lines": 0})
    pb = "/dev/ttyACM0"
    lines += [node(1000, {"type": "hb", "observer_id": "B", "t_dev_ms": 20000, "n_out": 100, "n_drop": 1}, pb),
              node(2000, {"type": "hb", "observer_id": "B", "t_dev_ms": 21000, "n_out": 103, "n_drop": 4}, pb),
              node(2000, {"type": "obs", "observer_id": "B", "t_dev_ms": 20500, "device_token": "bb" * 8,
                          "rssi_dbm": -60, "ble_company_id": "0xFFFF"}, pb),
              node(15000, {"type": "hb", "observer_id": "B", "t_dev_ms": 100, "n_out": 0, "n_drop": 0}, pb),
              node(16000, {"type": "obs", "observer_id": "B", "t_dev_ms": 1000, "device_token": "bb" * 8,
                           "rssi_dbm": -60, "ble_company_id": "0xFFFF"}, pb),
              node(16100, {"type": "obs", "observer_id": "B", "t_dev_ms": 1100, "device_token": "bb" * 8,
                           "rssi_dbm": -60, "ble_company_id": "0xFFFF"}, pb),
              node(16100, {"type": "hb", "observer_id": "B", "t_dev_ms": 1200, "n_out": 2, "n_drop": 2}, pb),
              {"t_host_ms": 14000, "src": "marker", "state": "ap_on"},
              {"t_host_ms": 20000, "src": "health", "observer_id": "B", "state": "stale", "prev": "online"}]
    rec = {"header": lines[0], "node": [], "dgram": [], "udp_stats": [], "health": [], "pin": [], "marker": [],
           "t_end": max(x["t_host_ms"] for x in lines)}
    for x in lines[1:]:
        rec[x["src"]].append(x)
    return rec


class NetCheckHandTest(unittest.TestCase):
    def setUp(self):
        self.res = net_check.analyze(hand_record(), S)
        self.a, self.b = self.res["sensors"]

    def test_delivery(self):
        # 끝 여유 = 1000 + 500 ms, 관측 최대 기기 시각 16500 → 끝 hb = 11000 (16000 > 15000). (1000, 11000] 에 19건 / n_out 20
        self.assertEqual(self.a["obs_received_in_hb"], 19)
        self.assertEqual(self.a["n_out_delta"], 20)
        self.assertAlmostEqual(self.a["obs_delivery"], 0.95)
        self.assertIsNone(self.b["obs_delivery"])  # B 는 끝 여유 뒤 hb 가 없어 계산 불가
        self.assertAlmostEqual(self.res["total"]["obs_delivery"], 0.95)

    def test_datagrams(self):
        # seq 0,1,3,3(중복),4 → 받은 4, 공백 1(seq 2), 유실률 1/5
        self.assertEqual((self.a["dgram_received"], self.a["dgram_lost"], self.a["dgram_duplicate"]), (4, 1, 1))
        self.assertAlmostEqual(self.a["dgram_loss"], 0.2)
        self.assertAlmostEqual(self.a["dgram_per_s"], 4 / 20)
        self.assertAlmostEqual(self.a["bytes_per_s"], 500 / 20)

    def test_availability(self):
        self.assertAlmostEqual(self.a["availability"], 1.0)
        # B 수신 1.0, 2.0, 15.0, 16.0, 16.1 s, 끝 20 s: 간격 1,1,13,1,0.1,3.9
        self.assertAlmostEqual(self.b["online_s"], 1 + 1 + 3 + 1 + 0.1 + 3)
        self.assertAlmostEqual(self.b["stale_s"], 7 + 0.9)
        self.assertAlmostEqual(self.b["offline_s"], 3)
        self.assertAlmostEqual(self.b["availability"], 9.1 / 20)
        self.assertEqual((self.b["offline_count"], self.b["longest_offline_s"], self.b["max_gap_s"]), (1, 3, 13))
        self.assertEqual(self.res["offline"], [{"observer_id": "B", "start_s": 12.0, "end_s": 15.0, "offline_s": 3.0}])
        self.assertAlmostEqual(self.res["total"]["availability"], (20 + 9.1) / 40)

    def test_reboot_and_counters(self):
        self.assertEqual(self.a["reboots"], 0)
        self.assertEqual(self.b["reboots"], 1)  # 기기 시각 21000 → 100 되감김
        self.assertEqual(self.b["d_n_drop"], (4 - 1) + (2 - 0))
        self.assertEqual(self.a["d_n_net_drop"], 5)
        self.assertAlmostEqual(self.a["board_b_tx_per_s"], 3000 / 15)
        self.assertEqual((self.a["conn"], self.b["conn"]), ("udp", "usb"))

    def test_delay(self):
        # A: (수신 − 기기) 2000 ms 31건, 3000 ms 1건 → 오프셋 2000, 지연 0×31, 1.0 s×1
        self.assertEqual(self.a["delay_median_s"], 0)
        self.assertEqual(self.a["delay_p90_s"], 0)
        self.assertEqual(self.a["delay_max_s"], 1.0)
        self.assertEqual(self.a["batch_s"], 1.0)

    def test_coobs(self):
        # 기준(0xFFFF) 정렬 시각 칸: A {3, 16}, B {2 (부팅1 오프셋 −18500), 16 (부팅2 오프셋 15000)} → 20칸 중 둘 다 1칸
        c = {r["n_sensors_seen"]: r["n_windows"] for r in self.res["coobs"]}
        self.assertEqual(c, {0: 17, 1: 2, 2: 1})
        self.assertAlmostEqual(self.res["summary"]["coobs_all_ratio"], 1 / 20)
        self.assertAlmostEqual(self.a["ref_window_hit_ratio"], 2 / 20)

    def test_recovery(self):
        self.assertEqual(self.a["recovery_s"], 0.0)  # ap_on 14 s, A 다음 수신 14 s
        self.assertEqual(self.b["recovery_s"], 1.0)  # B 다음 수신 15 s

    def test_gaps_availability_direct(self):
        r = net_check.gaps_availability([], 0, 12000, 3, 10)  # 한 번도 못 받음: 3 s online(가상 수신), 7 stale, 2 offline
        self.assertEqual((r["online_s"], r["stale_s"], r["offline_s"], r["offline_count"]), (3, 7, 2, 1))

    def test_settings_required(self):
        with self.assertRaises(ConfigError):
            net_check.check_settings({"live": {}})
        with self.assertRaises(ConfigError):
            net_check.check_settings({"live": {"health": {"stale_s": 3, "offline_s": 10, "window_s": 10,
                                                          "coobs_window_s": 1}}})

    def test_run_writes_outputs(self):
        cfg = json.loads(resolve("experiments/EXP-015-multi-uplink/config.json").read_text(encoding="utf-8"))
        cfg["_config_path"] = "experiments/EXP-015-multi-uplink/config.json"
        rec = hand_record()
        with tempfile.TemporaryDirectory() as d:
            files = []
            for name in ("rec1", "rec2"):
                f = Path(d) / f"{name}.jsonl"
                lines = [rec["header"]] + rec["node"] + rec["dgram"] + rec["marker"] + rec["health"]
                f.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
                files.append(str(f))
            with unittest.mock.patch.object(net_check, "results_dir", lambda exp: Path(d) / "results"):
                outs = net_check.run(cfg, files)
            names = {Path(p).name for p in outs}
            for n in ("sensors.csv", "boots.csv", "offline.csv", "coobs.csv", "summary.json", "run_manifest.json",
                      "ratios__by_sensor.svg", "ratios__by_sensor.csv", "by_file.csv", "ratios__by_n_sensors.svg",
                      "ratios__by_n_sensors.csv", "delay_p90__by_n_sensors.csv"):
                self.assertIn(n, names)
            man = json.loads((Path(d) / "results" / "net" / "rec1" / "run_manifest.json").read_text())
            self.assertEqual(man["stage"], "net-check")
            self.assertIn("record", man["inputs"])


class HealthTest(unittest.TestCase):
    CFG = {"stale_s": 3.0, "offline_s": 10.0, "window_s": 10.0, "coobs_window_s": 1.0}

    def test_states_and_history(self):
        h = live_health.SensorHealth(self.CFG, [])
        h.on_msg({"type": "hb", "observer_id": "X", "t_dev_ms": 0, "n_drop": 1, "n_retry": 0}, 0, "udp:1/X")
        seq = [(h.tick(2000), "online"), (h.tick(5000), "stale"), (h.tick(11000), "offline")]
        for ch, st in seq:
            self.assertEqual(ch[0]["state"], st)
            self.assertEqual(ch[0]["src"], "health")
        h.on_msg({"type": "hb", "observer_id": "X", "t_dev_ms": 12000, "n_drop": 4, "n_retry": 2}, 12000)
        self.assertEqual(h.tick(12500)[0]["state"], "online")
        x = h.snapshot(12500)["sensors"][0]
        self.assertEqual((x["conn"], x["disconnects"]), ("udp", 1))
        self.assertEqual((x["hb_delta"]["n_drop"], x["hb_delta"]["n_retry"]), (3, 2))
        self.assertEqual([e["state"] for e in h.detail("X", 12500)["history"]], ["online", "offline", "stale", "online"])

    def test_dgram_loss_and_reboot(self):
        h = live_health.SensorHealth(self.CFG, [])
        for seq in (0, 1, 4, 2):  # 2,3 공백 → 2 늦게 옴 → 유실 1, 순서 바뀜 1
            h.on_dgram("X", 5, seq, 100)
        h.on_dgram("X", 6, 0, 200)  # boot_id 변경 = 재부팅
        x = h.snapshot(300)["sensors"][0]
        self.assertEqual((x["dgram_received"], x["dgram_lost"], x["reboots"]), (5, 1, 1))
        self.assertAlmostEqual(x["dgram_loss"], 1 / 6)

    def test_pin_summary(self):
        h = live_health.SensorHealth(self.CFG, ["cid:0xFFFF"])
        for t, r in ((1000, -50), (3000, -60), (6000, -70)):
            h.on_msg({"type": "obs", "observer_id": "X", "device_token": "aa" * 8, "rssi_dbm": r,
                      "ble_company_id": "0xFFFF"}, t, t_aligned=t)
        h.on_msg({"type": "obs", "observer_id": "Y", "device_token": "bb" * 8, "rssi_dbm": -80,
                  "ble_company_id": "0xFFFF"}, 3000, t_aligned=3000)
        h.on_msg({"type": "obs", "observer_id": "Y", "device_token": "cc" * 8, "rssi_dbm": -40,
                  "ble_company_id": "0x004C"}, 9000, t_aligned=9000)  # 다른 CID: pin 아님(표시만, 버리지 않음)
        h.tick(10000)
        p = h.snapshot(10000)["pins"][0]
        x, y = p["sensors"]
        self.assertEqual((x["n"], y["n"]), (3, 1))
        self.assertAlmostEqual(x["rate"], 0.3)
        self.assertAlmostEqual(x["rssi_med"], -60)
        self.assertAlmostEqual(x["rssi_p10"], -68)
        self.assertAlmostEqual(x["rssi_p90"], -52)
        self.assertEqual(x["rssi_max"], -50)
        self.assertAlmostEqual(x["gap_med_s"], 2.5)
        self.assertAlmostEqual(x["gap_max_s"], 3.0)
        self.assertAlmostEqual(x["last_ago_s"], 4.0)
        self.assertEqual((p["n_seen"], p["n_active"], p["n_bins"]), (2, 2, 10))
        self.assertAlmostEqual(p["all_bins_ratio"], 1 / 10)  # 칸 (now−t)//1 s: X {9,7,4}, Y {7}
        self.assertEqual(h.snapshot(10000)["sensors"][1]["n_obs"], 2)

    def test_pins_validation_and_defaults(self):
        self.assertEqual(live_health.default_pins({"watch": {"company_ids": ["0xffff"], "wifi_tokens": ["AB" * 8]}}),
                         ["ab" * 8, "cid:0xFFFF"])
        self.assertEqual(live_health.normalize_pin("CID:0xffff"), "cid:0xFFFF")
        for bad in ("aa:bb:cc:dd:ee:ff", "hello", "cid:FFFF"):
            with self.assertRaises(ConfigError):
                live_health.normalize_pin(bad)
        self.assertIsNone(live_health.health_settings({}))
        with self.assertRaises(ConfigError):
            live_health.health_settings({"health": {"stale_s": 10, "offline_s": 3, "window_s": 10, "coobs_window_s": 1}})


class FakeRecorder:
    def __init__(self):
        self.recs, self.lock = [], threading.Lock()

    def write(self, rec):
        with self.lock:
            self.recs.append(rec)


def varint(v):
    out = b""
    while v >= 0x80:
        out += bytes([v & 0x7F | 0x80])
        v >>= 7
    return out + bytes([v])


def dgram(oid, boot, seq, t, n_out):
    """hb 1줄 + 기준 비컨(0xFFFF) 관측 1건 (이진 고정 형식 ver 2)."""
    hb = json.dumps({"type": "hb", "observer_id": oid, "t_dev_ms": t, "n_out": n_out, "net_proto": "udp",
                     "net_batch_ms": 200, "n_drop": 0, "n_net_drop": 0, "n_retry": 0, "n_early": 0}).encode()
    body = b"\x00" + varint(len(hb)) + hb
    body += bytes([0x01 | 0x80 | 0x40]) + varint(t) + bytes.fromhex("0123456789abcdef") + struct.pack("<b", -55)
    body += bytes([net_udp.PDU_NAMES.index("ADV_NONCONN_IND"), 0x01]) + struct.pack("<H", 0xFFFF)
    return struct.pack("<2sBBIIHHB", b"AG", 2, net_udp.FLAG_BIN, boot, seq, 2, len(body), len(oid)) + oid.encode() + body


class MultiBoardUdpTest(unittest.TestCase):
    """가짜 UDP 보드 4대: A 정상, B seq 공백, C 재부팅(boot_id 변경), D 중간에 멈춤(오프라인)."""

    def test_four_boards(self):
        cfg = {"live": {"watch": {"company_ids": ["0xFFFF"]},
                        "health": {"stale_s": 0.4, "offline_s": 0.8, "window_s": 2, "coobs_window_s": 0.5}}}
        settings = live.live_settings(cfg)
        rec = FakeRecorder()
        hub = live.Hub(settings, recorder=rec)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        stop = threading.Event()
        th = threading.Thread(target=live.run_udp, args=(hub, f"udp:{port}", [], stop), kwargs={"stats_s": 0.3},
                              daemon=True)
        th.start()
        time.sleep(0.3)
        t_start = int(time.time() * 1000)
        rec.write({"t_host_ms": t_start, "src": "session", "experiment_id": "EXP-TEST"})
        board = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        seq = {"A": 0, "B": 0, "C": 0, "D": 0}
        boot = {"A": 1, "B": 1, "C": 1, "D": 1}
        states = []
        for k in range(15):  # 0.2 s 간격 ≈ 3 s
            for oid in "ABCD":
                if oid == "D" and k >= 5:
                    continue  # D: 1 s 뒤 멈춤
                if oid == "C" and k == 8:
                    boot["C"], seq["C"] = 2, 0  # C: 재부팅
                if oid == "B" and k in (6, 7):
                    seq["B"] += 1
                    continue  # B: seq 2개 유실
                board.sendto(dgram(oid, boot[oid], seq[oid], 100 * k, k), ("127.0.0.1", port))
                seq[oid] += 1
            time.sleep(0.2)
            states.append({x["id"]: x["state"] for x in hub.health_tick()["sensors"]})
        time.sleep(0.4)
        hub.health_tick()
        stop.set()
        th.join(timeout=2)
        board.close()
        snap = {x["id"]: x for x in hub.health.snapshot(int(time.time() * 1000))["sensors"]}
        self.assertEqual(snap["B"]["dgram_lost"], 2)
        self.assertEqual(snap["C"]["reboots"], 1)
        self.assertEqual(snap["D"]["state"], "offline")
        self.assertEqual(states[-1]["A"], "online")  # 보내는 동안 (끝난 뒤 0.4 s 기다려 stale 이 됨)
        self.assertEqual(states[-1]["D"], "offline")
        self.assertEqual(snap["A"]["conn"], "udp")
        hl = [r for r in rec.recs if r.get("src") == "health"]
        self.assertTrue(any(r["observer_id"] == "D" and r["state"] == "offline" for r in hl))
        self.assertTrue(all("boot_id" in r and "port" in r for r in rec.recs if r.get("src") == "node"))
        dg = [r for r in rec.recs if r.get("src") == "dgram"]
        self.assertEqual(len({(r["observer_id"], r["seq"], r["boot_id"]) for r in dg}), len(dg))
        stats = [r for r in rec.recs if r.get("src") == "udp_stats"]
        self.assertTrue(stats and "q_delay_ms_max" in stats[-1]["udp"]["A"])
        # 기록만으로 지표 계산
        s = {**S, "stale_s": 0.4, "offline_s": 0.8, "coobs_window_s": 0.5, "batch_ms_default": 200.0,
             "end_margin_extra_ms": 0.0}
        recd = {"header": rec.recs[0], "node": [], "dgram": [], "udp_stats": [], "health": [], "pin": [], "marker": [],
                "t_end": max(r["t_host_ms"] for r in rec.recs)}
        for r in rec.recs:
            if r.get("src") in recd and isinstance(recd[r["src"]], list) and r is not rec.recs[0]:
                recd[r["src"]].append(r)
        res = {r["observer_id"]: r for r in net_check.analyze(recd, s)["sensors"]}
        self.assertEqual(res["B"]["dgram_lost"], 2)
        self.assertEqual(res["C"]["reboots"], 1)
        self.assertEqual(res["C"]["n_boots"], 2)
        self.assertEqual(res["A"]["dgram_lost"], 0)
        self.assertGreaterEqual(res["D"]["offline_count"], 1)
        self.assertLess(res["D"]["availability"], res["A"]["availability"])
        # 재생: 같은 기록을 다시 넣으면 같은 센서 목록·유실·재부팅
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "r.jsonl"
            f.write_text("\n".join(json.dumps(r) for r in rec.recs) + "\n", encoding="utf-8")
            hub2 = live.Hub(settings)
            live.run_replay(hub2, f, 50.0, threading.Event())
            snap2 = {x["id"]: x for x in hub2.health.snapshot(int(time.time() * 1000))["sensors"]}
        self.assertEqual(set(snap2), {"A", "B", "C", "D"})
        self.assertEqual(snap2["B"]["dgram_lost"], 2)
        self.assertEqual(snap2["C"]["reboots"], 1)
        self.assertEqual(snap2["A"]["conn"], "udp")

    def test_pin_endpoint_records(self):
        rec = FakeRecorder()
        hub = live.Hub(live.live_settings({"live": {"watch": {"company_ids": ["0xFFFF"]}}}), recorder=rec)
        self.assertEqual(hub.health.pins, ["cid:0xFFFF"])
        hub.set_pins(["cid:0xFFFF", "ab" * 8])
        self.assertEqual(rec.recs[-1]["src"], "pin")
        self.assertEqual(rec.recs[-1]["pins"], ["cid:0xFFFF", "ab" * 8])
        with self.assertRaises(ConfigError):
            hub.set_pins(["11:22:33:44:55:66"])


if __name__ == "__main__":
    unittest.main()
