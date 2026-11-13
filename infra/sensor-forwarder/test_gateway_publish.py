"""python3 -m unittest -v test_gateway_publish  (infra/sensor-forwarder 에서)

test_mqtt_lite.FakeBroker(가짜 브로커)와 실제 mqtt_lite.Client 로 발행 규칙을 확인한다. 줄 내용은 임의 값(실측 아님).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import gateway_publish as gp
import mqtt_lite
from test_mqtt_lite import FakeBroker

IOT_TOOLS = Path(__file__).resolve().parents[2] / "Iot" / "tools"


def line(i: int) -> dict:
    return {"t_host_ms": 1794286860000 + i, "src": "node", "port": "udp:7777/OBS-B01", "boot_id": 7,
            "msg": {"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": i, "device_token": "ab" * 8, "rssi_dbm": -60}}


class Base(unittest.TestCase):
    def setUp(self):
        self.b = FakeBroker()
        self.addCleanup(self.b.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = {"env": "local", "gateway_id": "OBS-GW-1", "host": "127.0.0.1", "port": self.b.port, "tls": False,
                    "username": "gw1", "password": "pw-test"}

    def pub(self, **kw) -> gp.GatewayPublisher:
        kw.setdefault("reconnect_s", (0.0, 0.0))
        kw.setdefault("publish_timeout", 2.0)
        p = gp.GatewayPublisher(self.cfg, Path(self.tmp.name), {"listen_port": 7777}, gw_boot_id="20261113T000000Z-ab12",
                                log=lambda *a: None, **kw)
        self.addCleanup(lambda: p.client and p.client.close())
        self.addCleanup(p.recorder.close)
        return p

    def step(self, p: gp.GatewayPublisher) -> None:
        """스레드 없이 한 주기: 큐 → 파일, 연결, 발행."""
        p._drain_queue()
        if p._ensure_connected():
            try:
                p._flush()
            except mqtt_lite.MqttError as e:
                p._drop(str(e))

    def ups(self) -> list[dict]:
        return [json.loads(x["payload"]) for x in self.b.all_publishes() if x["topic"].endswith("/up")]


class TopicTest(unittest.TestCase):
    def test_topic_and_validation(self):
        self.assertEqual(gp.topic("prod", "OBS-GW-1", "up"), "signull/prod/v1/gw/OBS-GW-1/up")
        for env, gid in (("stage", "G"), ("dev", ""), ("dev", "a/b"), ("dev", "x" * 33), ("dev", "G+")):
            with self.subTest(env=env, gid=gid), self.assertRaises(ValueError):
                gp.topic(env, gid, "up")
        self.assertLessEqual(len(gp.new_boot_id()), 32)

    def test_private_detection(self):
        self.assertFalse(gp.has_private(line(1)))
        for bad in ({"msg": {"MAC": "x"}}, {"msg": {"v": "AA:BB:CC:DD:EE:FF"}}, {"x": ["aabbccddeeff"]},
                    {"name": "x"}, {"msg": {"ssid": ""}}):
            with self.subTest(bad=bad):
                self.assertTrue(gp.has_private(bad))


class PublishTest(Base):
    def test_seq_continuous_and_record_from_contiguous(self):
        p = self.pub()
        for k in range(3):
            p.add_lines([line(k * 10 + i) for i in range(10)])
            self.step(p)
        ups = self.ups()
        self.assertEqual([u["seq"] for u in ups], [0, 1, 2])
        self.assertEqual(ups[0]["record_from"], 0)
        self.assertEqual(ups[0]["items"][0]["src"], "session")
        for a, b in zip(ups, ups[1:]):
            self.assertEqual(b["record_from"], a["record_from"] + len(a["items"]))
        u = ups[0]
        self.assertEqual({k for k in u}, {"v", "gateway_id", "gw_boot_id", "seq", "data_kind", "record_file",
                                          "record_from", "t_publish_ms", "items"})
        self.assertEqual((u["v"], u["gateway_id"], u["data_kind"], u["record_file"]),
                         (1, "OBS-GW-1", "LIVE", "20261113T000000Z-ab12.jsonl"))
        file_lines = [json.loads(x) for x in p.recorder.path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([i for u in ups for i in u["items"]], file_lines)   # 줄을 고치지 않고 그대로
        c = self.b.conns[0].connect
        self.assertEqual((c["username"], c["password"], c["keepalive"], c["clean_start"]), ("gw1", "pw-test", 30, True))
        self.assertEqual(p.snapshot()["backlog_lines"], 0)

    def test_split_at_2000(self):
        p = self.pub()
        p.add_lines([line(i) for i in range(4500)])
        self.step(p)
        ups = self.ups()
        self.assertEqual([len(u["items"]) for u in ups], [2000, 2000, 501])
        self.assertEqual([u["record_from"] for u in ups], [0, 2000, 4000])
        self.assertTrue(all(len(json.dumps(u)) < gp.MAX_PAYLOAD for u in ups))

    def test_split_by_bytes(self):
        p = self.pub(max_payload=4000)
        p.add_lines([line(i) for i in range(50)])
        self.step(p)
        ups = self.ups()
        self.assertGreater(len(ups), 1)
        self.assertTrue(all(len(x["payload"]) <= 4000 for x in self.b.all_publishes()))
        self.assertEqual(sum(len(u["items"]) for u in ups), 51)

    def test_resend_same_batch_after_disconnect(self):
        p = self.pub()
        p.add_lines([line(i) for i in range(5)])
        self.step(p)                       # 1: status online, 2: up seq 0
        self.b.drop_after = 3              # 3번째 PUBLISH(up seq 1) 는 받고 PUBACK 없이 끊는다
        p.add_lines([line(i) for i in range(5, 9)])
        self.step(p)
        self.assertFalse(p.snapshot()["connected"])
        self.assertEqual(p.seq, 1)         # PUBACK 을 못 받았으므로 seq 그대로
        p.add_lines([line(i) for i in range(9, 12)])
        self.step(p)                       # 다시 연결 → 같은 묶음(seq 1) → 새 줄(seq 2)
        self.step(p)
        ups = self.ups()
        self.assertEqual([u["seq"] for u in ups], [0, 1, 1, 2])
        self.assertEqual(ups[1], ups[2])   # 겹친 재발행은 같은 내용
        self.assertEqual(ups[2]["record_from"], ups[1]["record_from"])
        self.assertEqual(ups[3]["record_from"], ups[2]["record_from"] + len(ups[2]["items"]))
        self.assertEqual(p.snapshot()["resent"], 1)
        got = [i["msg"]["t_dev_ms"] for u in ups[:1] + ups[2:] for i in u["items"] if i["src"] == "node"]
        self.assertEqual(got, list(range(12)))

    def test_status_online_and_will_offline(self):
        p = self.pub()
        self.step(p)
        st = gp.topic("local", "OBS-GW-1", "status")
        self.assertEqual(json.loads(self.b.retained[st]), {"v": 1, "gateway_id": "OBS-GW-1", "state": "online"})
        will = self.b.conns[0].connect["will"]
        self.assertEqual((will["topic"], will["qos"], will["retain"]), (st, 1, True))
        self.assertEqual(json.loads(will["payload"])["state"], "offline")
        p.client.close()                    # 비정상 종료 → 브로커가 Will 발행
        self.assertTrue(self.b.wait(lambda: json.loads(self.b.retained[st])["state"] == "offline"))

    def test_stop_publishes_offline_and_disconnects(self):
        p = self.pub()
        p.start()
        p.add_lines([line(i) for i in range(3)])
        self.assertTrue(self.b.wait(lambda: sum(len(u["items"]) for u in self.ups()) == 4, 5))
        p.add_lines([line(3)])
        p.stop(timeout=3)
        st = gp.topic("local", "OBS-GW-1", "status")
        self.assertEqual(json.loads(self.b.retained[st])["state"], "offline")
        self.assertTrue(self.b.conns[-1].closed.wait(2))
        self.assertEqual(self.b.will_published, [])        # 정상 종료라 Will 이 아님
        self.assertEqual(sum(len(u["items"]) for u in self.ups()), 5)   # 종료 직전 줄까지 보냄

    def test_forbidden_lines_not_recorded_or_published(self):
        p = self.pub()
        p.add_lines([line(0), {**line(1), "mac": "x"}, {"t_host_ms": 1, "src": "node", "msg": {"type": "obs",
                     "device_token": "AA:BB:CC:DD:EE:FF"}}, line(2)])
        self.step(p)
        self.assertEqual(p.snapshot()["blocked"], 2)
        text = p.recorder.path.read_text(encoding="utf-8")
        self.assertNotIn("AA:BB", text)
        self.assertNotIn('"mac"', text)
        items = [i for u in self.ups() for i in u["items"]]
        self.assertEqual([i.get("msg", {}).get("t_dev_ms") for i in items[1:]], [0, 2])

    def test_broker_down_keeps_recording(self):
        self.b.stop()
        p = self.pub()
        p.add_lines([line(i) for i in range(3)])
        self.step(p)
        s = p.snapshot()
        self.assertFalse(s["connected"])
        self.assertTrue(s["error"])
        self.assertNotIn("pw-test", s["error"])
        self.assertEqual((s["recorded_lines"], s["backlog_lines"]), (4, 4))

    def test_refused_credentials(self):
        self.b.connack_reason = 0x86
        p = self.pub()
        self.step(p)
        self.assertIn("0x86", p.snapshot()["error"])


    def test_update_credentials_reconnects_with_new_password(self):
        """207: 자격 증명만 바꾸면 정상 종료(Will 없음) 뒤 새 값으로 바로 다시 연결하고 seq·gw_boot_id 는 이어진다."""
        pw = {"gw1": "pw-test"}
        self.b.auth = lambda u, p: 0 if pw.get(u) == p else 0x86
        refused = []
        p = self.pub(reconnect_s=(30.0, 30.0), on_auth_refused=lambda: refused.append(1))
        p.add_lines([line(0)])
        self.step(p)
        pw["gw1"] = "pw-new"
        p.update_credentials({"password": "pw-new", "gateway_id": "ignored"})
        p.add_lines([line(1)])
        self.step(p)                        # 재시도 간격(30 s)을 기다리지 않는다
        self.assertEqual([c.connect["password"] for c in self.b.conns], ["pw-test", "pw-new"])
        self.assertTrue(self.b.conns[0].closed.wait(2))
        self.assertEqual(self.b.will_published, [])
        self.assertEqual([u["seq"] for u in self.ups()], [0, 1])
        self.assertEqual({u["gw_boot_id"] for u in self.ups()}, {"20261113T000000Z-ab12"})
        self.assertEqual(p.gateway_id, "OBS-GW-1")
        self.assertEqual(refused, [])

    def test_auth_refused_callback(self):
        self.b.connack_reason = 0x86
        refused = []
        p = self.pub(on_auth_refused=lambda: refused.append(1))
        self.step(p)
        self.assertEqual(refused, [1])
        self.b.connack_reason = 0x88        # 서버 사용 불가는 인증 거부가 아니다
        self.step(p)
        self.assertEqual(refused, [1])

class SyncWithIotSchemaTest(unittest.TestCase):
    def test_forbidden_keys_and_mac_re_same_as_schema(self):
        sys.path.insert(0, str(IOT_TOOLS))
        try:
            from aiglass import schema
        except ImportError as e:
            msg = f"원본 Iot/tools/aiglass/schema.py 를 불러올 수 없음({IOT_TOOLS}): {e}"
            print("test_gateway_publish: 원본 대조 건너뜀 —", msg, file=sys.stderr)
            self.skipTest(msg)
        finally:
            sys.path.remove(str(IOT_TOOLS))
        self.assertEqual(gp.FORBIDDEN_KEYS, schema.FORBIDDEN_COLUMNS)
        self.assertEqual(gp.MAC_RE.pattern, schema.MAC_RE.pattern)


if __name__ == "__main__":
    unittest.main()
