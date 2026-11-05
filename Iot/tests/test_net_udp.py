"""tools/aiglass/net_udp.py: UDP 데이터그램 해석·짧은 형식 복원·유실 계산 (합성 데이터그램)."""

from __future__ import annotations

import json
import struct
import unittest
import zlib

from tools.aiglass import net_udp


def make_dg(lines: list[str], seq: int, flags: int = 0, oid: str = "OBS-T-BLE", boot_id: int = 7) -> bytes:
    body = ("\n".join(lines) + "\n").encode()
    raw_len = len(body)
    if flags & net_udp.FLAG_DEFLATE:
        c = zlib.compressobj(wbits=-15)
        body = c.compress(body) + c.flush()
    hdr = struct.pack("<2sBBIIHHB", b"AG", 1, flags, boot_id, seq, len(lines), raw_len, len(oid)) + oid.encode()
    return hdr + body


class TestParse(unittest.TestCase):
    def test_full_format(self):
        line = json.dumps({"type": "obs", "observer_id": "OBS-T-BLE", "t_dev_ms": 5, "rssi_dbm": -40})
        dg = net_udp.parse(make_dg([line, '{"type":"hb","n_out":3}'], seq=0))
        self.assertEqual(dg.observer_id, "OBS-T-BLE")
        self.assertEqual([m["type"] for m in dg.messages], ["obs", "hb"])

    def test_short_format_expands_to_full_keys(self):
        short = '{"t":1234,"d":"0123456789abcdef","r":-55,"p":"ADV_IND","m":"0xFFFF"}'
        dg = net_udp.parse(make_dg([short, '{"type":"hb"}'], seq=1, flags=net_udp.FLAG_SHORT))
        obs = dg.messages[0]
        self.assertEqual(obs["type"], "obs")
        self.assertEqual(obs["observer_id"], "OBS-T-BLE")
        self.assertEqual(obs["modality"], "ble")
        self.assertEqual(obs["t_dev_ms"], 1234)
        self.assertEqual(obs["ble_company_id"], "0xFFFF")
        self.assertEqual(obs["channel"], "")           # 빠진 빈 값 복원
        self.assertEqual(dg.messages[1], {"type": "hb"})  # obs 아닌 줄은 그대로

    def test_deflate(self):
        lines = ['{"t":%d,"d":"aaaaaaaaaaaaaaaa","r":-60}' % i for i in range(40)]
        raw = make_dg(lines, seq=2, flags=net_udp.FLAG_SHORT)
        z = make_dg(lines, seq=2, flags=net_udp.FLAG_SHORT | net_udp.FLAG_DEFLATE)
        self.assertLess(len(z), len(raw))
        dg = net_udp.parse(z)
        self.assertEqual(len(dg.messages), 40)
        self.assertEqual(dg.messages[-1]["t_dev_ms"], 39)

    def test_rejects_bad(self):
        with self.assertRaises(net_udp.DatagramError):
            net_udp.parse(b'{"type":"obs"}')
        bad = bytearray(make_dg(['{"type":"hb"}'], seq=0))
        bad[2] = 9  # 버전
        with self.assertRaises(net_udp.DatagramError):
            net_udp.parse(bytes(bad))


class TestSeqTracker(unittest.TestCase):
    def test_loss_duplicate_reorder(self):
        tr = net_udp.SeqTracker()
        for s in (0, 1, 3, 3, 2, 6):  # 2 늦게 옴, 3 중복, 4·5 유실
            tr.add(net_udp.parse(make_dg(['{"type":"hb"}'], seq=s)))
        sm = tr.summary()
        self.assertEqual(sm["datagrams_received"], 5)
        self.assertEqual(sm["duplicates"], 1)
        self.assertEqual(sm["reordered"], 1)
        self.assertEqual(sm["datagrams_lost"], 2)
        self.assertAlmostEqual(sm["datagram_delivery"], 5 / 7)

    def test_reboot_is_separate_stream(self):
        tr = net_udp.SeqTracker()
        tr.add(net_udp.parse(make_dg(['{"type":"hb"}'], seq=10, boot_id=1)))
        tr.add(net_udp.parse(make_dg(['{"type":"hb"}'], seq=0, boot_id=2)))
        self.assertEqual(tr.summary()["datagrams_lost"], 0)


if __name__ == "__main__":
    unittest.main()
