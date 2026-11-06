"""make live PORT=udp:<포트> (live.run_udp): 가짜 보드가 UDP 데이터그램(이진 고정 형식 ver 2)을 보내면
명령(STOP…START)을 그 보드 주소로 돌려보내고, 관측을 전체 키로 기록하며, seq 공백을 유실로 센다. 합성 데이터만 쓴다."""

import json
import socket
import struct
import threading
import time
import unittest

from aiglass import live, net_udp
from aiglass.common import load_config


class FakeRecorder:
    def __init__(self):
        self.recs = []

    def write(self, rec):
        self.recs.append(rec)


def varint(v: int) -> bytes:
    out = b""
    while v >= 0x80:
        out += bytes([v & 0x7F | 0x80])
        v >>= 7
    return out + bytes([v])


def bin_datagram(seq: int, t: int, oid: str = "OBS-T-BLE", boot: int = 5) -> bytes:
    """텍스트 hb 1줄 + 관측 1건(새 토큰, 새 속성: ADV_NONCONN_IND, CID 0xFFFF)."""
    hb = json.dumps({"type": "hb", "observer_id": oid, "t_dev_ms": t, "n_out": seq}).encode()
    body = b"\x00" + varint(len(hb)) + hb
    body += bytes([0x01 | 0x80 | 0x40]) + varint(t) + bytes.fromhex("0123456789abcdef") + struct.pack("<b", -47)
    body += bytes([net_udp.PDU_NAMES.index("ADV_NONCONN_IND"), 0x01]) + struct.pack("<H", 0xFFFF)
    hdr = struct.pack("<2sBBIIHHB", b"AG", 2, net_udp.FLAG_BIN, boot, seq, 2, len(body), len(oid)) + oid.encode()
    return hdr + body


class LiveUdpTest(unittest.TestCase):
    def test_udp_board(self):
        settings = live.live_settings(load_config("experiments/EXP-014-net-uplink/config.json"))
        rec = FakeRecorder()
        hub = live.Hub(settings, recorder=rec)
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        stop = threading.Event()
        th = threading.Thread(target=live.run_udp, args=(hub, f"udp:{port}", ["STOP", "FILTER ALL"], stop),
                              kwargs={"stats_s": 0.2}, daemon=True)
        th.start()
        time.sleep(0.3)
        board = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        board.settimeout(0.2)
        board.sendto(bin_datagram(0, 1000), ("127.0.0.1", port))
        cmds, end = [], time.time() + 3
        while time.time() < end and "START" not in cmds:
            try:
                cmds += board.recv(256).decode().split()
            except socket.timeout:
                pass
        self.assertIn("STOP", cmds)
        self.assertIn("START", cmds)
        board.sendto(bin_datagram(2, 1500), ("127.0.0.1", port))  # seq 1 유실
        time.sleep(0.8)
        stop.set()
        th.join(timeout=2)
        board.close()
        obs = [r["msg"] for r in rec.recs if r.get("src") == "node" and r["msg"].get("type") == "obs"]
        self.assertEqual(len(obs), 2)
        self.assertEqual(obs[0]["observer_id"], "OBS-T-BLE")
        self.assertEqual(obs[0]["device_token"], "0123456789abcdef")
        self.assertEqual(obs[0]["ble_company_id"], "0xFFFF")
        self.assertEqual(obs[0]["rssi_dbm"], -47)
        self.assertEqual(obs[1]["t_dev_ms"], 1500)
        stats = [r for r in rec.recs if r.get("src") == "udp_stats"]
        self.assertTrue(stats)
        self.assertEqual(stats[-1]["udp"]["OBS-T-BLE"]["datagrams_lost"], 1)
        self.assertIn("OBS-T-BLE", hub.status["udp"])


if __name__ == "__main__":
    unittest.main()
