"""make live 의 BLE 게이트웨이(node_gw) 줄 처리: {"type":"dg","b64":…} 를 센서별 가상 노드로 풀고,
처음 보이거나 재부팅(boot_id 변경)하면 "SEND <oid> <명령>" 으로 설정·START 를 보낸다. 합성 데이터그램만 쓴다."""

import base64
import json
import struct
import unittest
import zlib

from aiglass import live, net_udp
from aiglass.common import load_config


class FakeRecorder:
    def __init__(self):
        self.recs = []

    def write(self, rec):
        self.recs.append(rec)


def text_dg(lines, seq, boot, oid="OBS-T-WIFI", deflate=True) -> bytes:
    body = ("\n".join(json.dumps(x) for x in lines) + "\n").encode()
    raw_len = len(body)
    flags = 0
    if deflate:
        c = zlib.compressobj(wbits=-15)
        body = c.compress(body) + c.flush()
        flags = net_udp.FLAG_DEFLATE
    return struct.pack("<2sBBIIHHB", b"AG", 1, flags, boot, seq, len(lines), raw_len, len(oid)) + oid.encode() + body


def dg_line(raw: bytes, oid="OBS-T-WIFI") -> str:
    return json.dumps({"type": "dg", "link": 0, "oid": oid, "b64": base64.b64encode(raw).decode()})


class GatewayDemuxTest(unittest.TestCase):
    def setUp(self):
        settings = live.live_settings(load_config("experiments/EXP-016-c5-ble-uplink/config.json"))
        self.rec = FakeRecorder()
        self.hub = live.Hub(settings, recorder=self.rec)
        self.hub.gw_sensor_cmds = ["STOP", "CH 6", "START"]
        self.sent = []
        self.hub.nodes["/dev/gw"] = {"port": "/dev/gw", "send": lambda c, log=True: self.sent.append(c),
                                     "kill": lambda: None, "observer_id": "OBS-GW-1", "modality": "gw", "fw": "node_gw-0.1.1",
                                     "slot": False}

    def test_demux_and_commands(self):
        obs = {"type": "obs", "observer_id": "OBS-T-WIFI", "t_dev_ms": 1234, "modality": "wifi",
               "device_token": "00112233aabbccdd", "rssi_dbm": -61, "channel": 6, "wifi_frame_subtype": "beacon"}
        hb = {"type": "hb", "observer_id": "OBS-T-WIFI", "t_dev_ms": 1300, "modality": "wifi", "n_rx": 5}
        self.hub.node_line(dg_line(text_dg([obs, hb], seq=0, boot=7)), port="/dev/gw")
        self.assertEqual(self.sent, ["SEND OBS-T-WIFI STOP", "SEND OBS-T-WIFI CH 6", "SEND OBS-T-WIFI START"])
        node_recs = [r for r in self.rec.recs if r.get("src") == "node"]
        self.assertEqual([r["msg"]["type"] for r in node_recs], ["obs", "hb"])
        self.assertTrue(all(r["port"] == "/dev/gw/OBS-T-WIFI" for r in node_recs))
        self.assertEqual(node_recs[0]["boot_id"], 7)
        self.assertTrue(any(r.get("src") == "dgram" and r["seq"] == 0 for r in self.rec.recs))
        self.assertNotIn("dg", [r["msg"]["type"] for r in node_recs])  # base64 원문 줄은 기록하지 않음

        self.sent.clear()
        self.hub.node_line(dg_line(text_dg([hb], seq=1, boot=7)), port="/dev/gw")
        self.assertEqual(self.sent, [])  # 같은 부팅: 다시 보내지 않음
        self.hub.node_line(dg_line(text_dg([hb], seq=0, boot=8)), port="/dev/gw")
        self.assertIn("SEND OBS-T-WIFI START", self.sent)  # 재부팅: 다시 설정

        # 가상 노드로 보내는 명령은 게이트웨이 SEND 로
        self.sent.clear()
        self.hub.nodes["/dev/gw/OBS-T-WIFI"]["send"]("CH 11")
        self.assertEqual(self.sent, ["SEND OBS-T-WIFI CH 11"])

    def test_bad_datagram_counted(self):
        self.hub.node_line(json.dumps({"type": "dg", "b64": base64.b64encode(b"xx").decode()}), port="/dev/gw")
        self.assertEqual(self.hub.status.get("gw_bad"), 1)


if __name__ == "__main__":
    unittest.main()
