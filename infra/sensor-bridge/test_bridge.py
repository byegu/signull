"""cd infra/sensor-bridge && python -m unittest -v

브로커 없이 변환과 응답 코드별 ACK·재시도를 확인한다. HTTP 는 로컬 http.server 가짜 서버를 쓴다.
"""
import http.server
import json
import threading
import unittest

from bridge import Config, Message, Relay, convert, iso_ms, make_client, parse_topic, put_batch

TOKEN = "test-token-for-unit"  # 시험 전용 값, 실제 키 아님
UP = {
    "v": 1, "gateway_id": "OBS-GW-1", "gw_boot_id": "20261110T050000Z", "seq": 42, "data_kind": "LIVE",
    "record_file": "20261110T050000Z.jsonl", "record_from": 1200, "t_publish_ms": 1794286861000,
    "items": [
        {"t_host_ms": 1794286860120, "src": "node", "port": "udp:17777", "boot_id": "3f2a",
         "msg": {"type": "hb", "observer_id": "OBS-B01", "t_dev_ms": 515000, "started": True}},
    ],
}
TOPIC = "signull/dev/v1/gw/OBS-GW-1/up"


class FakeService(http.server.BaseHTTPRequestHandler):
    """응답 코드 목록을 차례로 돌려주고 받은 요청을 남기는 가짜 서비스 서버."""
    responses: list = []
    received: list = []

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        type(self).received.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": json.loads(body)})
        status, payload = type(self).responses.pop(0) if type(self).responses else (200, {"data": {}})
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_):
        pass


class ConvertTest(unittest.TestCase):
    def test_renames_header_and_keeps_items(self):
        body = convert(UP)
        self.assertEqual(body, {
            "schemaVersion": 1, "gatewayId": "OBS-GW-1", "gwBootId": "20261110T050000Z", "seq": 42,
            "dataKind": "LIVE", "recordFile": "20261110T050000Z.jsonl", "recordFrom": 1200,
            "publishedAt": "2026-11-10T05:01:01.000Z", "items": UP["items"],
        })
        self.assertIs(body["items"], UP["items"])  # 원소는 고치지 않고 그대로

    def test_bad_publish_time_left_for_server(self):
        for bad in (None, "1794286861000", 1.5, True, 10 ** 20):
            self.assertIsNone(iso_ms(bad), bad)
        self.assertIsNone(convert({**UP, "t_publish_ms": "x"})["publishedAt"])
        self.assertIsNone(convert({})["schemaVersion"])  # 빠진 머리말도 그대로 넘겨 서버가 400 으로 거부

    def test_iso_ms_keeps_millis_utc(self):
        self.assertEqual(iso_ms(0), "1970-01-01T00:00:00.000Z")
        self.assertEqual(iso_ms(1794286861007), "2026-11-10T05:01:01.007Z")

    def test_parse_topic(self):
        self.assertEqual(parse_topic(TOPIC), ("dev", "OBS-GW-1", "up"))
        self.assertEqual(parse_topic("signull/dev/v1/gw/OBS-GW-1/status"), ("dev", "OBS-GW-1", "status"))
        self.assertIsNone(parse_topic("signull/dev/v1/gw/OBS-GW-1/cmd"))
        self.assertIsNone(parse_topic("signull/dev/v1/gw/a/b/up"))


class RelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeService)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeService.responses = []
        FakeService.received = []
        self.acks = []
        self.cfg = Config(env="dev", service_url=self.url, token=TOKEN, retry_initial=0.01, retry_max=0.04, http_timeout=2)
        self.relay = Relay(self.cfg, ack=lambda mid, qos: self.acks.append((mid, qos)))

    def msg(self, payload=UP, topic=TOPIC, mid=7):
        return Message(topic, json.dumps(payload).encode() if not isinstance(payload, bytes) else payload, mid, 1)

    def test_200_acks_and_sends_converted_body_with_token(self):
        FakeService.responses = [(200, {"data": {"duplicate": False, "accepted": 1, "rejected": [{"line": 1200, "reason": "unknown_node"}]}})]
        self.assertTrue(self.relay.handle(self.msg()))
        self.assertEqual(self.acks, [(7, 1)])
        req = FakeService.received[0]
        self.assertEqual(req["path"], "/internal/v1/sensor-batches")
        self.assertEqual(req["auth"], f"Bearer {TOKEN}")
        self.assertEqual(req["body"], convert(UP))
        self.assertEqual(self.relay.stats.counts["items_rejected"], 1)

    def test_200_duplicate_acks(self):
        FakeService.responses = [(200, {"data": {"duplicate": True}})]
        self.assertTrue(self.relay.handle(self.msg()))
        self.assertEqual(self.acks, [(7, 1)])
        self.assertEqual(self.relay.stats.counts["up_duplicate"], 1)

    def test_400_acks_without_retry(self):
        FakeService.responses = [(400, {"error": {"code": "INVALID_REQUEST", "details": {"reason": "bad_data_kind"}}})]
        with self.assertLogs("sensor-bridge", "WARNING") as logs:
            self.assertTrue(self.relay.handle(self.msg()))
        self.assertEqual(self.acks, [(7, 1)])
        self.assertEqual(len(FakeService.received), 1)
        self.assertIn("reason=bad_data_kind", "\n".join(logs.output))

    def test_409_acks_without_retry(self):
        FakeService.responses = [(409, {"error": {"code": "COMMAND_PAYLOAD_CONFLICT"}})]
        self.assertTrue(self.relay.handle(self.msg()))
        self.assertEqual(self.acks, [(7, 1)])
        self.assertEqual(len(FakeService.received), 1)

    def test_401_5xx_404_retry_then_ack_on_200(self):
        FakeService.responses = [(401, {}), (503, {}), (500, {}), (404, {}), (200, {"data": {"duplicate": False}})]
        self.assertTrue(self.relay.handle(self.msg()))
        self.assertEqual(len(FakeService.received), 5)
        self.assertEqual(self.acks, [(7, 1)])  # 성공한 뒤 한 번만
        self.assertEqual(self.relay.stats.counts["up_retry"], 4)

    def test_connection_failure_retries_without_ack_until_stop(self):
        cfg = Config(env="dev", service_url="http://127.0.0.1:9", token=TOKEN, retry_initial=0.01, retry_max=0.02, http_timeout=0.5)
        relay = Relay(cfg, ack=lambda mid, qos: self.acks.append((mid, qos)))
        threading.Timer(0.3, relay.stop.set).start()
        with self.assertLogs("sensor-bridge", "WARNING"):
            self.assertFalse(relay.handle(self.msg()))
        self.assertEqual(self.acks, [])  # ACK 하지 않아 브로커가 다음 연결에 다시 보낸다
        self.assertGreaterEqual(relay.stats.counts["up_retry"], 2)

    def test_retry_until_stop_on_persistent_5xx(self):
        FakeService.responses = [(502, {})] * 1000
        threading.Timer(0.2, self.relay.stop.set).start()
        self.assertFalse(self.relay.handle(self.msg()))
        self.assertEqual(self.acks, [])

    def test_topic_payload_mismatch_dropped_and_counted(self):
        with self.assertLogs("sensor-bridge", "WARNING"):
            self.assertTrue(self.relay.handle(self.msg(topic="signull/dev/v1/gw/OTHER-GW/up")))
        self.assertEqual(FakeService.received, [])
        self.assertEqual(self.acks, [(7, 1)])
        self.assertEqual(self.relay.stats.counts["topic_payload_mismatch"], 1)

    def test_bad_json_and_other_env_dropped(self):
        with self.assertLogs("sensor-bridge", "WARNING"):
            self.relay.handle(self.msg(payload=b"\xff not json"))
            self.relay.handle(self.msg(payload=[1, 2]))
            self.relay.handle(self.msg(topic="signull/prod/v1/gw/OBS-GW-1/up"))
        self.assertEqual(FakeService.received, [])
        self.assertEqual(len(self.acks), 3)

    def test_status_logged_not_sent(self):
        online = {"v": 1, "gateway_id": "OBS-GW-1", "state": "online"}
        offline = {"v": 1, "gateway_id": "OBS-GW-1", "state": "offline"}
        status_topic = "signull/dev/v1/gw/OBS-GW-1/status"
        self.relay.handle(self.msg(online, status_topic, 1))
        self.relay.handle(self.msg(offline, status_topic, 2))
        self.assertEqual(FakeService.received, [])
        self.assertEqual(self.acks, [(1, 1), (2, 1)])
        self.assertEqual(self.relay.stats.gateways, {"OBS-GW-1": "offline"})
        self.assertEqual(self.relay.stats.counts["status_online"], 1)

    def test_token_not_logged(self):
        FakeService.responses = [(500, {}), (400, {"error": {"details": {"reason": "no_items"}}})]
        with self.assertLogs("sensor-bridge", "INFO") as logs:
            self.relay.handle(self.msg())
        text = "\n".join(logs.output)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("OBS-B01", text)  # 원소 내용은 로그에 남기지 않는다


class PutBatchTest(unittest.TestCase):
    def test_connection_refused_is_none(self):
        with self.assertLogs("sensor-bridge", "WARNING"):
            self.assertEqual(put_batch("http://127.0.0.1:9", TOKEN, {}, 0.5), (None, None))


class ConfigTest(unittest.TestCase):
    def test_requires_env_and_token(self):
        with self.assertRaises(SystemExit):
            Config.from_env({"CONTROL_SERVICE_TOKEN": "x"})
        with self.assertRaises(SystemExit):
            Config.from_env({"SIGNULL_ENV": "dev"})

    def test_defaults(self):
        cfg = Config.from_env({"SIGNULL_ENV": "dev", "CONTROL_SERVICE_TOKEN": "x"})
        self.assertEqual((cfg.mqtt_host, cfg.mqtt_port, cfg.mqtt_username), ("mosquitto", 1883, "sensor-bridge"))
        self.assertEqual((cfg.keepalive, cfg.session_expiry), (30, 3600))
        self.assertEqual(cfg.service_url, "http://api:8080")
        self.assertEqual(cfg.mqtt_client_id, "signull-sensor-bridge-dev")


class MakeClientTest(unittest.TestCase):
    def test_mqtt5_manual_ack_session_expiry(self):
        import paho.mqtt.client as mqtt
        cfg = Config(env="dev", service_url="http://x", token=TOKEN, mqtt_password="pw-for-unit")
        client, props = make_client(cfg)
        self.assertEqual(client.protocol, mqtt.MQTTv5)
        self.assertTrue(client._manual_ack)  # 공개 접근자가 없어 내부 값으로 확인
        self.assertEqual(props.SessionExpiryInterval, 3600)
        self.assertEqual(props.ReceiveMaximum, 20)


if __name__ == "__main__":
    unittest.main()
