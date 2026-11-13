"""MQTT up 발행(mqtt_out) 테스트: 가짜 클라이언트로 페이로드 규칙·seq·분할·재발행·개인정보 차단·status,
live 원천별 data_kind 연결(demo = SYNTHETIC, replay = REPLAY — 77 실측 재생 지원).

브로커 없이 돈다. 실제 브로커(mosquitto) 수신 확인은 수동 절차(mqtt_out 머리말)다. 기록 줄은 모두 합성이다.
"""

import json
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

from aiglass import live, mqtt_lite, mqtt_out
from aiglass.common import ConfigError

EXP = "EXP-010-x01-signals"
TOK = "0123456789abcdef"   # 합성 토큰(실제 주소에서 만든 값 아님)


class FakeClient:
    """mqtt_lite.Client 대역. fail_at = 몇 번째 up PUBLISH(0부터)에서 PUBACK 없이 끊길지."""
    instances: list = []

    def __init__(self, host, port, client_id, **kw):
        self.host, self.port, self.client_id, self.kw = host, port, client_id, kw
        self.connected, self.max_packet_size, self.sent = False, None, []
        self.raw: list[bytes] = []   # up 으로 내보낸 바이트(PUBACK 을 못 받은 시도 포함 — 브로커는 받았을 수 있음)
        self.fail_at: set[int] = set()
        FakeClient.instances.append(self)

    def connect(self):
        self.connected = True

    def publish(self, topic, payload, qos=1, retain=False, timeout=None):
        if not self.connected:
            raise mqtt_lite.MqttError("연결되지 않음")
        n_up = sum(1 for t, *_ in self.sent if t.endswith("/up"))
        if topic.endswith("/up"):
            self.raw.append(bytes(payload))
        if topic.endswith("/up") and n_up in self.fail_at:
            self.fail_at.discard(n_up)
            self.connected = False
            raise mqtt_lite.PublishTimeout("PUBACK 시간 초과")
        self.sent.append((topic, json.loads(payload), qos, retain))

    def disconnect(self):
        self.sent.append(("DISCONNECT", None, 0, False))
        self.connected = False

    def close(self):
        self.connected = False


def node(i: int, **extra) -> dict:
    return {"t_host_ms": 1_700_000_000_000 + i, "src": "node", "port": "udp:17777", "boot_id": "3f2a",
            "msg": {"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": i, "modality": "ble",
                    "device_token": TOK, "rssi_dbm": -60, **extra}}


def make_out(**kw) -> mqtt_out.MqttOut:
    FakeClient.instances = []
    kw.setdefault("client_factory", FakeClient)
    kw.setdefault("log", lambda s: None)
    return mqtt_out.MqttOut("broker.test", 1884, "local", "LAB-GW-1", kw.pop("data_kind", "LIVE"), **kw)


def ups(client) -> list[dict]:
    return [p for t, p, *_ in client.sent if t.endswith("/up")]


class PayloadTest(unittest.TestCase):
    def test_payload_fields_topic_and_session_first(self):
        out = make_out(session={"experiment_id": "EXP-X"})
        out.connect()
        for i in range(3):
            self.assertTrue(out.put(node(i)))
        self.assertEqual(out.flush(), 1)
        c = FakeClient.instances[0]
        (p,) = ups(c)
        self.assertEqual(set(p), {"v", "gateway_id", "gw_boot_id", "seq", "data_kind", "record_file",
                                  "record_from", "t_publish_ms", "items"})
        self.assertEqual((p["v"], p["gateway_id"], p["seq"], p["data_kind"], p["record_from"]),
                         (1, "LAB-GW-1", 0, "LIVE", 0))
        self.assertEqual(p["record_file"], f"{p['gw_boot_id']}.jsonl")
        self.assertLessEqual(len(p["gw_boot_id"]), 32)
        self.assertEqual(p["items"][0]["src"], "session")
        self.assertEqual(p["items"][0]["data_kind"], "LIVE")
        self.assertEqual(p["items"][1:], [node(0), node(1), node(2)])  # 기록 줄을 고치지 않는다
        self.assertEqual(c.sent[0][0], "signull/local/v1/gw/LAB-GW-1/status")
        self.assertEqual((c.sent[0][1], c.sent[0][3]), ({"v": 1, "gateway_id": "LAB-GW-1", "state": "online"}, True))
        self.assertEqual(c.kw["will"].topic, "signull/local/v1/gw/LAB-GW-1/status")
        self.assertEqual(json.loads(c.kw["will"].payload)["state"], "offline")
        self.assertTrue(c.kw["will"].retain)
        self.assertEqual((c.kw["keepalive"], c.kw["clean_start"]), (30, True))

    def test_seq_continuous_and_record_from_follows_items(self):
        out = make_out()
        out.connect()
        for i in range(5):
            out.put(node(i))
            out.flush()
        ps = ups(FakeClient.instances[0])
        self.assertEqual([p["seq"] for p in ps], [0, 1, 2, 3, 4])
        nxt = 0
        for p in ps:
            self.assertEqual(p["record_from"], nxt)
            nxt += len(p["items"])
        self.assertEqual(nxt, 6)  # session + 5

    def test_split_by_max_items_and_bytes(self):
        out = make_out()
        out.connect()
        for i in range(4500):
            out.put(node(i))
        self.assertEqual(out.flush(), 3)
        ps = ups(FakeClient.instances[0])
        self.assertEqual([len(p["items"]) for p in ps], [2000, 2000, 501])
        self.assertEqual([p["record_from"] for p in ps], [0, 2000, 4000])
        small = make_out(max_bytes=2000)
        small.connect()
        for i in range(30):
            small.put(node(i))
        small.flush()
        ps = ups(FakeClient.instances[0])
        self.assertTrue(all(len(json.dumps(p, separators=(",", ":")).encode()) <= 2000 for p in ps))
        self.assertEqual(sum(len(p["items"]) for p in ps), 31)

    def test_reconnect_resends_from_confirmed_record_from_with_same_seq(self):
        out = make_out(batch_s=0.01)
        orig = FakeClient.__init__

        def init(self, *a, **kw):
            orig(self, *a, **kw)
            if len(FakeClient.instances) == 1:
                self.fail_at = {1}   # 첫 연결의 두 번째 up 에서 끊김
        with unittest.mock.patch.object(FakeClient, "__init__", init), \
                unittest.mock.patch.object(mqtt_out, "RETRY_S", (0.01,)):
            out.connect()
            out.put(node(0))
            out.flush()                       # seq 0: session + node0
            out.put(node(1))
            out.put(node(2))
            with self.assertRaises(mqtt_lite.MqttError):
                out.flush()                   # seq 1 PUBACK 없음
            out.start()
            deadline = time.time() + 5
            while time.time() < deadline and (len(FakeClient.instances) < 2 or not ups(FakeClient.instances[1])):
                time.sleep(0.01)
            out.close()
        second = ups(FakeClient.instances[1])
        self.assertEqual((second[0]["seq"], second[0]["record_from"]), (1, 2))
        self.assertEqual(second[0]["items"], [node(1), node(2)])
        self.assertEqual(second[0]["gw_boot_id"], ups(FakeClient.instances[0])[0]["gw_boot_id"])
        self.assertEqual(FakeClient.instances[1].sent[-2][1]["state"], "offline")   # 정상 종료: offline 후 끊음
        self.assertEqual(FakeClient.instances[1].sent[-1][0], "DISCONNECT")

    def test_timeout_retry_resends_identical_bytes(self):
        """PUBACK 시간 초과 뒤 재시도는 첫 시도와 같은 바이트(같은 t_publish_ms·items). 그 사이 줄은 다음 seq 로."""
        clock = iter(range(1_700_000_000, 1_700_100_000))
        with unittest.mock.patch.object(mqtt_out.time, "time", lambda: float(next(clock))):   # 부를 때마다 1초씩 흐름
            out = make_out()
            out.connect()
            FakeClient.instances[0].fail_at = {0}
            out.put(node(0))
            with self.assertRaises(mqtt_lite.MqttError):
                out.flush()                      # seq 0 PUBACK 시간 초과(브로커는 받았을 수 있음)
            out.put(node(1))                     # 확인을 기다리는 사이 들어온 줄
            out.put(node(2))
            out.connect()
            self.assertEqual(out.flush(), 2)
        first, second = FakeClient.instances
        self.assertEqual(second.raw[0], first.raw[0])   # 바이트까지 같음
        a, b = ups(second)
        self.assertEqual((a["seq"], a["record_from"], [it["src"] for it in a["items"]]), (0, 0, ["session", "node"]))
        self.assertEqual((b["seq"], b["record_from"], b["items"]), (1, 2, [node(1), node(2)]))
        self.assertEqual((out.stats["resent"], out.stats["sent_batches"], out.seq, len(out.buf)), (1, 2, 2, 0))

    def test_overflow_while_pending_keeps_batch_bytes(self):
        """확인 안 된 묶음의 줄이 넘침으로 buf 에서 밀려도 묶음은 그대로 다시 보내고, 유실로 세지 않는다."""
        out = make_out(max_buffer=3)
        out.connect()
        FakeClient.instances[0].fail_at = {0}
        out.put(node(0))
        out.put(node(1))                         # buf: session, node0, node1
        with self.assertRaises(mqtt_lite.MqttError):
            out.flush()                          # 0..2 묶음 확인 안 됨
        for i in range(2, 6):
            out.put(node(i))                     # 묶음에 든 3줄 + node2 가 밀려남
        self.assertEqual((out.base, out.stats["overflow"]), (4, 1))   # 진짜 유실은 node2 하나
        out.connect()
        self.assertEqual(out.flush(), 2)
        first, second = FakeClient.instances
        self.assertEqual(second.raw[0], first.raw[0])
        a, b = ups(second)
        self.assertEqual((a["seq"], a["record_from"], a["items"][1:]), (0, 0, [node(0), node(1)]))
        self.assertEqual((b["seq"], b["record_from"], b["items"]), (1, 4, [node(3), node(4), node(5)]))   # 3 은 틈

    def test_privacy_block_counts_and_skips(self):
        out = make_out()
        out.connect()
        self.assertFalse(out.put(node(0, mac="aa:bb:cc:dd:ee:ff")))      # 금지 키
        self.assertFalse(out.put(node(1, device_token="AABBCCDDEEFF")))   # MAC 형태 값
        self.assertFalse(out.put(node(2, ssid="x")))
        self.assertFalse(out.put({"t_host_ms": 1, "src": "host_cmd", "cmd": "START"}))  # 계약 밖 src
        self.assertTrue(out.put(node(3)))
        out.flush()
        (p,) = ups(FakeClient.instances[0])
        self.assertEqual(p["items"][1:], [node(3)])
        self.assertEqual(out.stats["blocked"], 3)

    def test_overflow_drops_oldest_and_counts(self):
        out = make_out(max_buffer=3)
        for i in range(5):
            out.put(node(i))
        self.assertEqual((out.base, out.stats["overflow"]), (3, 3))
        out.connect()
        out.flush()
        (p,) = ups(FakeClient.instances[0])
        self.assertEqual((p["record_from"], p["items"]), (3, [node(2), node(3), node(4)]))

    def test_spool_writes_local_jsonl(self):
        with tempfile.TemporaryDirectory() as d:
            out = make_out(spool_dir=Path(d) / "mqtt")
            out.put(node(0))
            out.stop.set()
            out.run()   # 연결된 적 없음 → 바로 종료, 파일 닫음
            lines = (Path(d) / "mqtt" / out.record_file).read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(x)["src"] for x in lines], ["session", "node"])

    def test_from_env(self):
        self.assertIsNone(mqtt_out.from_env({}, "serial"))
        env = {"AIGLASS_MQTT": "127.0.0.1:1884", "AIGLASS_GATEWAY_ID": "LAB-GW-1", "MQTT_PASS": "pw-test-only"}
        kinds = {s: mqtt_out.from_env(env, s, log=lambda s: None).data_kind for s in ("serial", "replay", "demo")}
        self.assertEqual(kinds, {"serial": "LIVE", "replay": "REPLAY", "demo": "SYNTHETIC"})
        o = mqtt_out.from_env(env, "demo", log=lambda s: None)
        self.assertEqual((o.env, o.topic_up, o.username, o.tls), ("local", "signull/local/v1/gw/LAB-GW-1/up", None, False))
        self.assertNotIn("pw-test-only", repr(o))
        for bad in ({**env, "AIGLASS_MQTT": "nohost"}, {**env, "AIGLASS_GATEWAY_ID": ""},
                    {**env, "AIGLASS_GATEWAY_ID": "a/b"}, {**env, "AIGLASS_MQTT_ENV": "staging"}):
            with self.assertRaises(ConfigError):
                mqtt_out.from_env(bad, "demo")
        with tempfile.TemporaryDirectory() as d:   # spool 은 LIVE 만
            self.assertIsNone(mqtt_out.from_env(env, "demo", spool_dir=Path(d), log=lambda s: None).spool)


@unittest.skipUnless(hasattr(live.Hub, "out_line"), "live.py 에 MQTT 연결이 없는 판(실험실 원본과 동기화 전)")
class LiveWiringTest(unittest.TestCase):
    def setUp(self):
        FakeClient.instances = []
        p = unittest.mock.patch.object(mqtt_lite, "Client", FakeClient)
        p.start()
        self.addCleanup(p.stop)
        env = {"AIGLASS_MQTT": "127.0.0.1:1884", "AIGLASS_GATEWAY_ID": "LAB-GW-1", "AIGLASS_MQTT_ENV": "local"}
        e = unittest.mock.patch.dict(os.environ, env)
        e.start()
        self.addCleanup(e.stop)

    def run_live(self, source: str, replay: str | None = None):
        from aiglass.common import load_config
        cfg = load_config(f"experiments/{EXP}/config.json")
        ready, stop = threading.Event(), threading.Event()
        hub = live.run(cfg, source, None, replay, 0, None, True, 1.0, ready=ready, stop=stop, record=False)
        self.addCleanup(hub.server.server_close)
        self.addCleanup(hub.server.shutdown)
        self.addCleanup(stop.set)
        return hub, stop

    def wait_items(self, pred, timeout=8.0) -> list[dict]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            ps = [p for c in FakeClient.instances for p in ups(c)]
            if pred(ps):
                return ps
            time.sleep(0.05)
        self.fail("기대한 up 묶음이 오지 않음")

    def test_no_mqtt_env_keeps_out_off(self):
        with unittest.mock.patch.dict(os.environ, {"AIGLASS_MQTT": ""}):
            hub, stop = self.run_live("demo")
        self.assertIsNone(hub.out)
        stop.set()

    def test_demo_publishes_synthetic(self):
        hub, stop = self.run_live("demo")
        ps = self.wait_items(lambda ps: any(it["src"] == "node" for p in ps for it in p["items"]))
        stop.set()
        hub.out.close()
        self.assertEqual({p["data_kind"] for p in ps}, {"SYNTHETIC"})
        self.assertEqual(ps[0]["items"][0]["source"], "demo (synthetic)")
        self.assertEqual(hub.out.spool, None)   # 합성은 파일을 남기지 않는다

    def test_replay_publishes_recorded_lines_as_replay(self):
        """S4-2: 저장된 JSONL 재생 → data_kind=REPLAY, 기록 줄을 순서대로 그대로, 위치 이동으로 다시 보내지 않음."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rec.jsonl"
            recs = [{"t_host_ms": 1_700_000_000_000, "src": "session", "experiment_id": EXP}]
            recs += [node(i * 50) for i in range(20)]
            recs.insert(5, {"t_host_ms": 1_700_000_000_120, "src": "marker", "state": "wearing"})
            recs.insert(8, {"t_host_ms": 1_700_000_000_200, "src": "dgram", "port": "udp:17777",
                            "observer_id": "OBS-B01", "boot_id": "3f2a", "seq": 7, "n_msgs": 1, "wire_len": 40,
                            "raw_len": 40, "bad_lines": 0})
            path.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
            hub, stop = self.run_live("replay", str(path))
            hub.player.control({"action": "speed", "speed": 16})
            hub.player.control({"action": "play"})
            want = sorted((r for r in recs if r["src"] != "session"), key=lambda r: r["t_host_ms"])
            ps = self.wait_items(lambda ps: sum(len(p["items"]) for p in ps) >= len(want) + 1)
            hub.player.control({"action": "seek", "pos_ms": 0})   # 되감기: 이미 보낸 줄은 다시 보내지 않음
            hub.player.control({"action": "play"})
            time.sleep(1.5)
            stop.set()
            hub.out.close()
        ps = [p for c in FakeClient.instances for p in ups(c)]
        self.assertEqual({p["data_kind"] for p in ps}, {"REPLAY"})
        items = [it for p in ps for it in p["items"]]
        self.assertEqual(items[0]["src"], "session")
        self.assertEqual(items[1:], want)
