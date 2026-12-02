"""python3 -m unittest -v test_net_decode  (infra/sensor-forwarder 에서)

net_decode.py 는 Iot/tools/aiglass/net_udp.py 의 동기 사본이다. 원본이 있는 저장소에서는 같은 입력 바이트에 대해
두 결과가 같은지, 옮겨 온 함수의 소스가 같은지 확인한다. 원본이 없는 환경(설치본 등)은 건너뛰고 이유를 출력한다.
입력 데이터그램은 형식 확인용 임의 값이다(실측 아님, 토큰은 실제 주소에서 만든 값이 아님).
"""
from __future__ import annotations

import ast
import inspect
import json
import struct
import sys
import unittest
import zlib
from pathlib import Path

import net_decode as nd

IOT_TOOLS = Path(__file__).resolve().parents[2] / "Iot" / "tools"
try:
    sys.path.insert(0, str(IOT_TOOLS))
    from aiglass import net_udp as orig  # noqa: E402
    SKIP_WHY = ""
except ImportError as e:
    orig = None
    SKIP_WHY = f"원본 Iot/tools/aiglass/net_udp.py 를 불러올 수 없음({IOT_TOOLS}): {e}"
    print("test_net_decode: 원본 대조 건너뜀 —", SKIP_WHY, file=sys.stderr)
finally:
    if sys.path and sys.path[0] == str(IOT_TOOLS):
        sys.path.pop(0)
LIVE_PY = IOT_TOOLS / "aiglass" / "live.py"


def dgram(body: bytes, oid: str = "OBS-B01", flags: int = 0, ver: int = 1, boot: int = 0x3F2A, seq: int = 118,
          n_lines: int = 1, raw_len: int | None = None) -> bytes:
    raw = len(body) if raw_len is None else raw_len
    wire = zlib.compress(body)[2:-4] if flags & nd.FLAG_DEFLATE else body   # raw deflate
    o = oid.encode()
    return nd.HEADER.pack(b"AG", ver, flags, boot, seq, n_lines, raw, len(o)) + o + wire


def uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def zigzag(d: int) -> int:
    return (d << 1) ^ (d >> 63)


def bin_body() -> bytes:
    """이진 고정 형식: 텍스트 hb + 새 토큰·새 프로필 관측 + 재사용 관측 + 두 번째 토큰(회사 ID·tx·UUID·이름 패턴)."""
    hb = json.dumps({"type": "hb", "observer_id": "OBS-B01", "t_dev_ms": 515000}).encode()
    b = b"\x00" + uvarint(len(hb)) + hb
    b += bytes([0x01 | 0x80 | 0x40]) + uvarint(512340) + bytes.fromhex("aaaaaaaaaaaaaaaa") + struct.pack("<b", -61)
    b += bytes([0, 0])                                   # ADV_IND, 추가 필드 없음
    b += bytes([0x01]) + uvarint(zigzag(15)) + bytes([0]) + struct.pack("<b", -63) + bytes([0])
    b += bytes([0x01 | 0x80 | 0x40]) + uvarint(zigzag(-5)) + bytes.fromhex("bbbbbbbbbbbbbbbb") + struct.pack("<b", -70)
    b += bytes([3, 0x01 | 0x02 | 0x04 | (2 << 3)]) + struct.pack("<H", 0x004C) + struct.pack("<b", -8)
    b += bytes([4]) + b"FE2C"
    b += bytes([0x01]) + uvarint(zigzag(100)) + bytes([1]) + struct.pack("<b", -71) + bytes([1])
    return b


def bin_v3_body() -> bytes:
    """이진 + 상세 확장(ver 3, 펌웨어 0.5.8-net NETDETAIL ON): 속성 묶음 끝에 dx·dlen·[flags]·[name_len]·[mfg_len]·n_ad·타입."""
    b = bytes([0x01 | 0x80 | 0x40]) + uvarint(512340) + bytes.fromhex("aaaaaaaaaaaaaaaa") + struct.pack("<b", -61)
    b += bytes([0, 0])                                   # ADV_IND, 기본 필드 없음
    b += bytes([3, 7, 1, 0x0A])                          # nrpa, 길이 7, flags·이름·제조사 없음, AD 타입 1개(0A)
    b += bytes([0x01 | 0x80 | 0x40]) + uvarint(zigzag(20)) + bytes.fromhex("bbbbbbbbbbbbbbbb") + struct.pack("<b", -70)
    b += bytes([3, 0x01]) + struct.pack("<H", 0x004C)    # ADV_NONCONN_IND, 회사 ID
    b += bytes([1 | 0x08 | 0x10 | 0x20, 27, 0x1A, 9, 12, 3, 0x01, 0x09, 0xFF])  # random_static, flags·이름 9·제조사 12
    b += bytes([0x01]) + uvarint(zigzag(100)) + bytes([1]) + struct.pack("<b", -71) + bytes([1])  # 프로필 재사용
    return b


TEXT = (b'{"type":"hb","observer_id":"OBS-B01","modality":"ble","t_dev_ms":515000,"started":true}\n'
        b'{"type":"obs","observer_id":"OBS-B01","t_dev_ms":512340,"modality":"ble",'
        b'"device_token":"aaaaaaaaaaaaaaaa","rssi_dbm":-61,"channel":37}\n')
SHORT = b'{"t":512340,"d":"aaaaaaaaaaaaaaaa","r":-61,"p":"ADV_IND","ak":1}\n{"type":"hb","t_dev_ms":1}\n'

CASES = {
    "text": dgram(TEXT, n_lines=2),
    "text_bad_line": dgram(TEXT + b"not json\n\n", n_lines=3),
    "deflate": dgram(TEXT, flags=nd.FLAG_DEFLATE, n_lines=2),
    "short": dgram(SHORT, flags=nd.FLAG_SHORT, n_lines=2),
    "short_deflate": dgram(SHORT, flags=nd.FLAG_SHORT | nd.FLAG_DEFLATE, n_lines=2),
    "bin": dgram(bin_body(), flags=nd.FLAG_BIN, ver=2, n_lines=5),
    "bin_deflate": dgram(bin_body(), flags=nd.FLAG_BIN | nd.FLAG_DEFLATE, ver=2, n_lines=5),
    "bin_bad_text": dgram(b"\x00\x03abc", flags=nd.FLAG_BIN, ver=2),
    "bin_v3": dgram(bin_v3_body(), flags=nd.FLAG_BIN | nd.FLAG_DETAIL, ver=3, n_lines=3),
}
BAD = {
    "not_ag": b"XX" + CASES["text"][2:],
    "short_header": CASES["text"][:5],
    "bad_ver": dgram(TEXT, ver=9),
    "oid_cut": nd.HEADER.pack(b"AG", 1, 0, 1, 1, 1, 0, 20) + b"OBS",
    "len_mismatch": dgram(TEXT, raw_len=3),
    "bad_deflate": nd.HEADER.pack(b"AG", 1, nd.FLAG_DEFLATE, 1, 1, 1, 5, 1) + b"X" + b"\xff\xff\xff",
    "bin_unknown_record": dgram(b"\x02", flags=nd.FLAG_BIN, ver=2),
    "bin_varint_cut": dgram(b"\x01\x80", flags=nd.FLAG_BIN, ver=2),
    "bin_v3_ad_cut": dgram(bin_v3_body()[:18], flags=nd.FLAG_BIN | nd.FLAG_DETAIL, ver=3),
}


def as_tuple(dg) -> tuple:
    return (dg.observer_id, dg.boot_id, dg.seq, dg.flags, dg.n_lines, dg.raw_len, dg.wire_len,
            json.dumps(dg.messages, sort_keys=False), dg.bad_lines)


class DecodeTest(unittest.TestCase):
    """사본만으로 확인하는 동작(원본이 없어도 실행)."""

    def test_bin_restores_full_keys(self):
        dg = nd.parse(CASES["bin"])
        self.assertEqual([m["type"] for m in dg.messages], ["hb", "obs", "obs", "obs", "obs"])
        o = dg.messages[1:]
        self.assertEqual([m["t_dev_ms"] for m in o], [512340, 512355, 512350, 512450])
        self.assertEqual([m["device_token"] for m in o], ["aa" * 8, "aa" * 8, "bb" * 8, "bb" * 8])
        self.assertEqual(o[2]["ble_company_id"], "0x004C")
        self.assertEqual((o[2]["ble_tx_power_dbm"], o[2]["ble_service_uuids"], o[2]["ble_name_pattern"]),
                         ("-8", "FE2C", "P2"))
        self.assertEqual(o[3]["ble_pdu_type"], "ADV_NONCONN_IND")   # 사전 3번, 프로필 재사용

    def test_bin_v3_detail(self):
        o = nd.parse(CASES["bin_v3"]).messages
        self.assertEqual((o[0]["ble_addr_kind"], o[0]["ble_data_len"], o[0]["ble_ad_types"], o[0]["ble_flags"],
                          o[0]["ble_name_len"], o[0]["ble_mfg_len"]), ("nrpa", 7, "0A", "", "", 0))
        self.assertEqual((o[1]["ble_addr_kind"], o[1]["ble_data_len"], o[1]["ble_ad_types"], o[1]["ble_flags"],
                          o[1]["ble_name_len"], o[1]["ble_mfg_len"], o[1]["ble_company_id"]),
                         ("random_static", 27, "01;09;FF", "0x1A", "9", 12, "0x004C"))
        self.assertEqual(o[2]["ble_ad_types"], "01;09;FF")   # 프로필 재사용도 상세 유지

    def test_bin_v2_has_no_detail_keys(self):
        self.assertTrue(all("ble_data_len" not in m for m in nd.parse(CASES["bin"]).messages))

    def test_short_form_expanded(self):
        m = nd.parse(CASES["short"]).messages[0]
        self.assertEqual(list(m)[:7], ["type", "observer_id", "t_dev_ms", "modality", "device_token", "rssi_dbm",
                                       "channel"])
        self.assertEqual((m["ble_pdu_type"], m["ble_addr_kind"], m["channel"]), ("ADV_IND", 1, ""))

    def test_errors(self):
        for name, data in BAD.items():
            with self.subTest(name), self.assertRaises(nd.DatagramError):
                nd.parse(data)

    def test_datagram_lines_like_recorder(self):
        dg = nd.parse(CASES["text_bad_line"])
        dg.messages.append(["not", "dict"])
        dg.messages.append({"no_type": 1})
        port = nd.port_name(7777, dg.observer_id)
        lines = nd.datagram_lines(dg, port, 1794286860120)
        self.assertEqual(port, "udp:7777/OBS-B01")
        self.assertEqual(lines[0], {"t_host_ms": 1794286860120, "src": "dgram", "port": port, "observer_id": "OBS-B01",
                                    "boot_id": 0x3F2A, "seq": 118, "n_msgs": 4, "wire_len": len(CASES["text_bad_line"]),
                                    "raw_len": len(TEXT) + 10, "bad_lines": 1})
        self.assertEqual([ln["src"] for ln in lines], ["dgram", "node", "node"])
        self.assertEqual(lines[1], {"t_host_ms": 1794286860120, "src": "node", "msg": dg.messages[0], "port": port,
                                    "boot_id": 0x3F2A})
        json.dumps(lines)   # JSONL 로 쓸 수 있어야 한다


@unittest.skipIf(orig is None, SKIP_WHY)
class SyncWithIotTest(unittest.TestCase):
    """원본 net_udp.py 와 사본이 같은지."""

    def test_same_result_for_same_bytes(self):
        for name, data in CASES.items():
            with self.subTest(name):
                self.assertEqual(as_tuple(nd.parse(data)), as_tuple(orig.parse(data)))
        for name, data in BAD.items():
            with self.subTest(name):
                with self.assertRaises(orig.DatagramError) as a:
                    orig.parse(data)
                with self.assertRaises(nd.DatagramError) as b:
                    nd.parse(data)
                self.assertEqual(str(a.exception), str(b.exception))

    def test_same_source_and_tables(self):
        for fn in ("parse", "decode_bin", "_detail", "expand_short", "_varint"):
            with self.subTest(fn):
                self.assertEqual(inspect.getsource(getattr(nd, fn)), inspect.getsource(getattr(orig, fn)))
        for const in ("MAGIC", "FLAG_DEFLATE", "FLAG_SHORT", "FLAG_BIN", "FLAG_DETAIL", "VERSIONS", "ADDR_KINDS", "DX_FLAGS",
                      "DX_NAME", "DX_MFG", "DX_TRUNC", "PDU_NAMES", "SHORT_KEYS", "BASE_OBS_FIELDS"):
            with self.subTest(const):
                self.assertEqual(getattr(nd, const), getattr(orig, const))
        self.assertEqual(nd.HEADER.format, orig.HEADER.format)

    def test_line_fields_match_live_recorder(self):
        """live.py on_dgram·node_line 이 쓰는 키와 datagram_lines 의 키가 같은지(소스 구문 비교)."""
        if not LIVE_PY.exists():
            self.skipTest(f"live.py 없음: {LIVE_PY}")
        tree = ast.parse(LIVE_PY.read_text(encoding="utf-8"))
        funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        dgram_keys = node_keys = None
        for n in ast.walk(funcs["on_dgram"]):
            if isinstance(n, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "src" for k in n.keys):
                dgram_keys = {k.value for k in n.keys}
        node_keys = set()
        for n in ast.walk(funcs["node_line"]):
            if isinstance(n, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "src" for k in n.keys):
                node_keys |= {k.value for k in n.keys}
            if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id == "line" \
                    and isinstance(n.slice, ast.Constant):
                node_keys.add(n.slice.value)
        lines = nd.datagram_lines(nd.parse(CASES["text"]), "udp:7777/OBS-B01", 1)
        self.assertEqual(set(lines[0]), dgram_keys)
        self.assertEqual(set(lines[1]), node_keys)


if __name__ == "__main__":
    unittest.main()
