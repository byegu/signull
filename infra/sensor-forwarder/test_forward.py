"""python3 -m unittest discover -s infra/sensor-forwarder"""
import unittest

from forward import build_report

NOW = 1_794_450_000.0


class BuildReportTest(unittest.TestCase):
    def test_maps_states_and_last_received(self):
        health = {"sensors": [
            {"id": "OBS-B01", "state": "online", "age_s": 0.5},
            {"id": "OBS-B02", "state": "stale", "age_s": 5.0},
            {"id": "OBS-B03", "state": "offline", "age_s": 30.0},
            {"id": "OBS-B05", "state": "online", "age_s": 0.1},
        ]}
        body = build_report(health, ["OBS-B01", "OBS-B02", "OBS-B03", "OBS-B04"], NOW)
        self.assertEqual(body["schemaVersion"], 1)
        st = {n["nodeUid"]: n["status"] for n in body["nodes"]}
        self.assertEqual(st, {"OBS-B01": "ONLINE", "OBS-B02": "DELAYED", "OBS-B03": "OFFLINE", "OBS-B04": "OFFLINE"})
        self.assertNotIn("OBS-B05", st)  # 지정하지 않은 보조 센서는 보내지 않는다
        b1 = body["nodes"][0]
        self.assertTrue(b1["lastReceivedAt"].endswith("Z"))
        self.assertIsNone(body["nodes"][3]["lastReceivedAt"])

    def test_unreachable_live_reports_offline(self):
        body = build_report(None, ["OBS-B01"], NOW)
        self.assertEqual(body["nodes"], [{"nodeUid": "OBS-B01", "status": "OFFLINE", "lastReceivedAt": None}])

    def test_health_without_thresholds_is_offline(self):
        body = build_report({"sensors": [{"id": "OBS-B01", "state": None, "age_s": 0.2}]}, ["OBS-B01"], NOW)
        self.assertEqual(body["nodes"][0]["status"], "OFFLINE")


if __name__ == "__main__":
    unittest.main()
