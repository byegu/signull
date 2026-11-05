"""timesync: SYNC 표본 → 오프셋(min)·퍼짐·드리프트·게이트웨이 경유 연결 (손 계산 값과 비교)."""

import unittest

from aiglass import live, timesync


def rec(oid, src, t_ref, t_dev, boot=None):
    r = {"t_host_ms": t_ref, "src": "node", "msg": {"type": "sync", "observer_id": oid, "t_ref_ms": t_ref,
                                                     "t_dev_ms": t_dev, "src": src, "n": 1}}
    if boot is not None:
        r["boot_id"] = boot
    return r


class TestTimesync(unittest.TestCase):
    def test_samples_skip_other_lines(self):
        recs = [rec("A", "host", 1000, 400), {"src": "node", "msg": {"type": "hb"}}, {"src": "host_cmd", "cmd": "START"},
                {"src": "node", "msg": {"type": "sync", "observer_id": "A"}}]  # 시각 없는 줄은 버림
        ss = timesync.samples_from_records(recs)
        self.assertEqual(len(ss), 1)
        self.assertEqual((ss[0]["t_ref_ms"], ss[0]["t_dev_ms"], ss[0]["src"]), (1000, 400, "host"))

    def test_offset_is_min_and_spread(self):
        # 실제 오프셋 −600, 전달 지연 5, 2, 30, 8, 3 ms → d = −595, −598, −570, −592, −597
        ss = timesync.samples_from_records([rec("A", "host", 1000 * i, 1000 * i - 600 + lag)
                                            for i, lag in enumerate([5, 2, 30, 8, 3], 1)])
        (r,) = timesync.offsets(ss)
        self.assertEqual(r["offset_ms"], -598)
        self.assertEqual(r["n"], 5)
        self.assertEqual(r["spread_p50_ms"], 3)    # 정렬 −598 −597 −595 −592 −570, 중앙값 −595
        self.assertEqual(r["spread_p90_ms"], 28)   # round(0.9×4)=4 번째 = −570
        self.assertEqual(r["drift_ppm"], "")       # 1 분 안: 구간 하나

    def test_drift_ppm(self):
        # 기기 시계가 100 ppm 빠름: 60 s 마다 d 가 6 ms 늘어남. 구간(60 s)마다 최솟값
        recs = [rec("A", "host", t, t + 50 + t * 100 // 1_000_000) for t in range(0, 300_000, 5_000)]
        (r,) = timesync.offsets(timesync.samples_from_records(recs))
        self.assertAlmostEqual(r["drift_ppm"], 100, delta=5)

    def test_groups_by_src_and_boot(self):
        recs = [rec("A", "host", 1000, 100), rec("A", "gw", 1000, 900, boot=7), rec("A", "gw", 2000, 1880, boot=8)]
        rows = timesync.offsets(timesync.samples_from_records(recs))
        self.assertEqual(sorted((r["src"], str(r["boot_id"]), r["offset_ms"]) for r in rows),
                         [("gw", "7", -100), ("gw", "8", -120), ("host", "", -900)])

    def test_chain_via_gateway(self):
        # 센서 S: t_S = t_gw + 300, 게이트웨이: t_gw = t_host − 1000 → t_S = t_host − 700. 직접 측정 −697(지연 3 ms)
        recs = [rec("OBS-GW-1", "host", 10_000, 9_002), rec("OBS-GW-1", "host", 15_000, 14_001),
                rec("S", "gw", 5_000, 5_304, boot=3), rec("S", "gw", 10_000, 10_301, boot=3),
                rec("S", "host", 20_000, 19_303)]
        rows = timesync.offsets(timesync.samples_from_records(recs))
        (c,) = timesync.chain(rows)
        self.assertEqual(c["via"], "OBS-GW-1")
        self.assertEqual(c["chain_offset_ms"], 301 + (-999))    # = −698
        self.assertEqual(c["direct_offset_ms"], -697)
        self.assertEqual(c["chain_minus_direct_ms"], -1)

    def test_chain_needs_gateway(self):
        rows = timesync.offsets(timesync.samples_from_records([rec("S", "gw", 1, 2)]))
        self.assertEqual(timesync.chain(rows), [])

    def test_live_sync_setting(self):
        self.assertEqual(live.live_settings({})["sync_s"], 5.0)
        self.assertEqual(live.live_settings({"live": {"sync_s": 0}})["sync_s"], 0.0)


if __name__ == "__main__":
    unittest.main()
