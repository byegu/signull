"""펌웨어 이진 고정 형식(firmware/node_ble/main/bin_fmt.c) ↔ tools/aiglass/net_udp.decode_bin 왕복 검증.

PC gcc 로 C 인코더를 컴파일해 합성 관측을 staging → 데이터그램 내용(payload)으로 부호화하고,
Python 디코더로 풀어 원래 값과 같은지 본다. 관측 1건 평균 바이트(버퍼/전송)도 확인한다. gcc 없으면 건너뜀.
0.5.8: 상세 확장(ver 3, NETDETAIL ON) 왕복과, 상세를 끈 ver 2 가 상세 없는 입력과 바이트 단위로 같은지(0.5.7 호환)도 본다.
"""

from __future__ import annotations

import os
import random
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.aiglass import net_udp

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "firmware" / "node_ble" / "main" / "bin_fmt.c"

# 입력 한 줄: "O t tokhex rssi pdu cid txp npat uuids dx dlen flags nlen mlen adhex"
#   (cid -1 = 없음, txp 999 = 없음, uuids "-" = 없음, adhex "-" = AD 없음, 예 "01ff") 또는 "T <json>"
# 인자: cap detail(0|1, 부호화 ver 3) stage(0|1, 버퍼에 상세를 쌓음, 기본 = detail)
# 출력: 데이터그램마다 [u16 길이][payload], 마지막에 staged 바이트 수를 stderr 로
HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bin_fmt.h"
int main(int argc, char **argv) {
    static uint8_t staged[200000];
    size_t n = 0, cap = (size_t)atoi(argv[1]);
    int detail = argc > 2 ? atoi(argv[2]) : 0;
    int stage = argc > 3 ? atoi(argv[3]) : detail;
    char line[600];
    static char uu[64][BF_UUID_MAX + 1];
    int ui = 0;
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        if (line[0] == 'T') { size_t w = bf_stage_text(staged + n, sizeof staged - n, line + 2, strlen(line + 2)); if (!w) return 4; n += w; continue; }
        unsigned long t; char tok[17]; int rssi, pdu, cid, txp, npat; char uuids[BF_UUID_MAX + 1];
        int dx, dlen, flg, nlen, mlen; char adhex[2 * BF_AD_MAX + 8];
        if (sscanf(line, "O %lu %16s %d %d %d %d %d %200s %d %d %d %d %d %40s", &t, tok, &rssi, &pdu, &cid, &txp, &npat, uuids,
                   &dx, &dlen, &flg, &nlen, &mlen, adhex) != 14) return 5;
        bf_obs_t o = {0};
        o.t_ms = (uint32_t)t; o.rssi = (int8_t)rssi; o.pdu = (uint8_t)pdu;
        for (int i = 0; i < 8; i++) { unsigned v; sscanf(tok + 2 * i, "%2x", &v); o.tok[i] = (uint8_t)v; }
        if (cid >= 0) { o.pflags |= BF_PF_CID; o.cid = (uint16_t)cid; }
        if (txp != 999) { o.pflags |= BF_PF_TXP; o.txp = (int8_t)txp; }
        o.pflags |= (uint8_t)(npat << BF_PF_NPAT_SHIFT);
        if (strcmp(uuids, "-")) { strcpy(uu[ui % 64], uuids); o.uuids = uu[ui++ % 64]; o.uuid_len = (uint8_t)strlen(uuids); o.pflags |= BF_PF_UUID; }
        o.dx = (uint8_t)dx; o.dlen = (uint8_t)dlen; o.flags = (uint8_t)flg; o.name_len = (uint8_t)nlen; o.mfg_len = (uint8_t)mlen;
        if (strcmp(adhex, "-")) for (size_t i = 0; adhex[2 * i] && i < BF_AD_MAX; i++) { unsigned v; sscanf(adhex + 2 * i, "%2x", &v); o.ad[o.n_ad++] = (uint8_t)v; }
        size_t w = bf_stage_obs(staged + n, sizeof staged - n, &o, stage); if (!w) return 4; n += w;
    }
    fprintf(stderr, "%zu\n", n);
    size_t off = 0; static uint8_t out[8192];
    while (off < n) {
        uint16_t nrec; size_t plen = bf_encode(staged, n, &off, out, cap, &nrec, detail);
        if (!nrec) { off = bf_skip(staged, n, off); continue; }
        uint16_t l = (uint16_t)plen; fwrite(&l, 2, 1, stdout); fwrite(out, 1, plen, stdout);
    }
    return 0;
}
"""

PDUS = list(range(len(net_udp.PDU_NAMES)))


AD_CHOICES = [[], [0x01, 0xFF], [0x01, 0x03, 0x09, 0xFF], [0xFF], [0x01, 0x16, 0x08], list(range(1, 21))]  # 마지막: 20개 > BF_AD_MAX


def detail_expect(d: dict) -> dict:
    """합성 기기 상세 → net_udp 가 복원해야 하는 키."""
    dx = d["dx"]
    return {"ble_addr_kind": net_udp.ADDR_KINDS[dx & 7], "ble_data_len": d["dlen"],
            "ble_flags": "0x%02X" % d["flags"] if dx & net_udp.DX_FLAGS else "",
            "ble_name_len": str(d["nlen"]) if dx & net_udp.DX_NAME else "",
            "ble_mfg_len": d["mlen"] if dx & net_udp.DX_MFG else 0,
            "ble_data_trunc": 1 if dx & net_udp.DX_TRUNC else 0,
            "ble_ad_types": ";".join("%02X" % t for t in d["ad"][:16])}


def synth(n: int, n_dev: int, seed: int, detail_keys: bool = False, no_detail: bool = False) -> tuple[list[str], list[dict]]:
    """합성 관측 n 건(기기 n_dev 대, 기기마다 고정 속성) + 사이사이 hb 텍스트 줄.

    detail_keys: 기대값에 상세 키를 넣는다(ver 3 으로 부호화할 때). no_detail: 상세 입력을 모두 0 으로(0.5.7 형 입력).
    """
    rnd = random.Random(seed)
    devs = []
    for _ in range(n_dev):
        ad = rnd.choice(AD_CHOICES)
        dx = rnd.randrange(5) | (net_udp.DX_FLAGS if 0x01 in ad else 0) | rnd.choice([0, net_udp.DX_NAME]) \
            | rnd.choice([0, net_udp.DX_MFG]) | rnd.choice([0, 0, 0, net_udp.DX_TRUNC])
        devs.append({"tok": "%016x" % rnd.getrandbits(64), "pdu": rnd.choice(PDUS),
                     "cid": rnd.choice([-1, 0x004C, 0x0006, 0xFFFF]), "txp": rnd.choice([999, -8, 4]),
                     "npat": rnd.choice([0, 0, 0, 2]), "uuids": rnd.choice(["-", "-", "FE9F", "180F;FEAA"]),
                     "dx": dx, "dlen": rnd.randint(0, 31), "flags": rnd.choice([0x06, 0x1A, 0x02]),
                     "nlen": rnd.randint(1, 29), "mlen": rnd.randint(2, 27), "ad": ad})
        if no_detail:
            devs[-1].update(dx=0, dlen=0, flags=0, nlen=0, mlen=0, ad=[])
    lines, expect = [], []
    t = 1_000_000
    for i in range(n):
        t += rnd.randint(0, 40)
        d = rnd.choice(devs)
        rssi = -rnd.randint(30, 100)
        adhex = bytes(d["ad"]).hex() or "-"
        lines.append(f"O {t} {d['tok']} {rssi} {d['pdu']} {d['cid']} {d['txp']} {d['npat']} {d['uuids']} "
                     f"{d['dx']} {d['dlen']} {d['flags']} {d['nlen']} {d['mlen']} {adhex}")
        expect.append({"type": "obs", "t_dev_ms": t, "device_token": d["tok"], "rssi_dbm": rssi,
                       "ble_pdu_type": net_udp.PDU_NAMES[d["pdu"]],
                       "ble_company_id": "" if d["cid"] < 0 else "0x%04X" % d["cid"],
                       "ble_tx_power_dbm": "" if d["txp"] == 999 else str(d["txp"]),
                       "ble_name_pattern": "P%d" % d["npat"] if d["npat"] else "",
                       "ble_service_uuids": "" if d["uuids"] == "-" else d["uuids"],
                       **(detail_expect(d) if detail_keys else {})})
        if i % 50 == 49:
            lines.append('T {"type":"hb","n_out":%d}' % i)
            expect.append({"type": "hb", "n_out": i})
    return lines, expect


@unittest.skipUnless(shutil.which("gcc"), "gcc 없음")
class TestBinFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        h = Path(cls.tmp) / "h.c"
        h.write_text(HARNESS)
        cls.exe = os.path.join(cls.tmp, "bf")
        subprocess.run(["gcc", "-O2", "-Wall", "-Werror", "-I", str(SRC.parent), str(SRC), str(h), "-o", cls.exe],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def encode(self, lines: list[str], cap: int, detail: int = 0, stage: int | None = None) -> tuple[list[bytes], int]:
        stage = detail if stage is None else stage
        p = subprocess.run([self.exe, str(cap), str(detail), str(stage)], input="\n".join(lines).encode(),
                           capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        out, i = [], 0
        while i < len(p.stdout):
            n = struct.unpack_from("<H", p.stdout, i)[0]
            out.append(p.stdout[i + 2:i + 2 + n])
            i += 2 + n
        return out, int(p.stderr.decode().split()[-1])

    def decode_all(self, payloads: list[bytes], detail: bool = False) -> list[dict]:
        msgs = []
        for pl in payloads:
            m, bad = net_udp.decode_bin(pl, "OBS-T-BLE", detail=detail)
            self.assertEqual(bad, 0)
            msgs += m
        return msgs

    def test_roundtrip(self):
        lines, expect = synth(600, 20, 1)
        payloads, _ = self.encode(lines, 1350)
        self.assertGreater(len(payloads), 1)  # 여러 데이터그램 + 데이터그램마다 사전 재시작
        got = self.decode_all(payloads)
        self.assertEqual(len(got), len(expect))
        for g, e in zip(got, expect):
            for k, v in e.items():
                self.assertEqual(g[k], v, (k, g, e))
            if g["type"] == "obs":
                self.assertEqual(g["observer_id"], "OBS-T-BLE")
                self.assertEqual(g["modality"], "ble")
                self.assertEqual(g["channel"], "")

    def test_each_datagram_decodes_alone(self):
        lines, expect = synth(300, 10, 2)
        payloads, _ = self.encode(lines, 400)
        total = sum(len(self.decode_all([p])) for p in payloads)  # 하나씩 따로 풀어도 됨
        self.assertEqual(total, len(expect))

    def test_sizes(self):
        """관측 1건 평균: 버퍼(staging) ≈ 20 B, 전송(payload)은 반복 기기면 훨씬 작다."""
        lines, expect = synth(1000, 15, 3)
        lines = [l for l in lines if l.startswith("O")]
        payloads, staged = self.encode(lines, 1350)
        per_stage = staged / len(lines)
        per_wire = sum(len(p) for p in payloads) / len(lines)
        self.assertLess(per_stage, 24)
        self.assertLess(per_wire, 9)

    def test_dictionary_overflow_starts_new_datagram(self):
        lines, expect = synth(400, 300, 4)  # 기기 300대 > 데이터그램당 토큰 128
        payloads, _ = self.encode(lines, 8000)
        self.assertGreater(len(payloads), 1)
        self.assertEqual(len(self.decode_all(payloads)), len(expect))

    def test_v2_has_no_detail_keys(self):
        """상세를 쌓아도 ver 2(NETDETAIL OFF) 로 부호화하면 상세 키가 없다."""
        lines, _ = synth(200, 10, 5)
        got = self.decode_all(self.encode(lines, 1350, detail=0, stage=1)[0])
        self.assertTrue(all("ble_data_len" not in g for g in got if g["type"] == "obs"))

    def test_v2_bytes_independent_of_detail(self):
        """ver 2 데이터그램 내용은 상세 입력·버퍼 형식과 무관하다(= 0.5.7 과 같은 바이트, 같은 사전 번호)."""
        a, _ = synth(300, 12, 6)
        b, _ = synth(300, 12, 6, no_detail=True)
        self.assertNotEqual(a, b)
        ref = self.encode(b, 1350, 0, stage=0)[0]
        self.assertEqual(self.encode(a, 1350, 0, stage=0)[0], ref)
        self.assertEqual(self.encode(a, 1350, 0, stage=1)[0], ref)

    def test_v3_without_staged_detail(self):
        """NETDETAIL 을 켠 직후(버퍼에 상세 없는 관측) ver 3 으로 보내면 주소 종류 빈 값·길이 0 으로 풀린다."""
        lines, expect = synth(60, 5, 10)
        got = self.decode_all(self.encode(lines, 1350, detail=1, stage=0)[0], detail=True)
        obs = [g for g in got if g["type"] == "obs"]
        self.assertEqual(len(got), len(expect))
        self.assertTrue(all(g["ble_addr_kind"] == "" and g["ble_data_len"] == 0 and g["ble_ad_types"] == "" for g in obs))

    def test_detail_roundtrip(self):
        lines, expect = synth(600, 20, 7, detail_keys=True)
        payloads, _ = self.encode(lines, 1352, detail=1)
        self.assertTrue(all(len(p) <= 1352 for p in payloads))  # 머리말 ≤ 48 B 더해도 DG_MAX 1400 이내
        got = self.decode_all(payloads, detail=True)
        self.assertEqual(len(got), len(expect))
        for g, e in zip(got, expect):
            for k, v in e.items():
                self.assertEqual(g[k], v, (k, g, e))

    def test_detail_each_datagram_decodes_alone(self):
        lines, expect = synth(300, 40, 8, detail_keys=True)
        payloads, _ = self.encode(lines, 400, detail=1)
        self.assertGreater(len(payloads), 3)
        self.assertEqual(sum(len(self.decode_all([p], detail=True)) for p in payloads), len(expect))

    def test_detail_sizes(self):
        """상세는 속성(기기)마다 한 번만 실린다 → 반복 기기면 관측당 전송 증가가 작다."""
        lines, _ = synth(1000, 15, 3)
        lines = [l for l in lines if l.startswith("O")]
        p2, staged = self.encode(lines, 1350, 0)
        p3, _ = self.encode(lines, 1350, 1)
        w2 = sum(map(len, p2)) / len(lines)
        w3 = sum(map(len, p3)) / len(lines)
        self.assertLess(staged / len(lines), 40)
        self.assertLess(w3 - w2, 2.0)

    def test_full_datagram_v3_parse_and_old_parser_rejects(self):
        """ver 3 머리말 + 내용 → parse 가 상세까지 복원. ver 2 만 아는 파서 규칙(ver ∉ (1, 2) → 오류)은 잘못 풀지 않고 거른다."""
        lines, expect = synth(50, 5, 9, detail_keys=True)
        lines = [l for l in lines if l.startswith("O")]
        expect = [e for e in expect if e["type"] == "obs"]
        (pl,), _ = self.encode(lines, 1352, 1)
        oid = b"OBS-T-BLE"
        dg = struct.pack("<2sBBIIHHB", b"AG", 3, net_udp.FLAG_BIN | net_udp.FLAG_DETAIL, 1, 0, len(lines), len(pl),
                         len(oid)) + oid + pl
        self.assertLessEqual(len(dg), 1400)
        got = net_udp.parse(dg).messages
        self.assertEqual([g["ble_ad_types"] for g in got], [e["ble_ad_types"] for e in expect])
        self.assertNotIn(dg[2], (1, 2))  # 0.5.7 용 파서(net_udp ≤ 0.5.7, sensor-forwarder net_decode)는 DatagramError 로 버림


if __name__ == "__main__":
    unittest.main()
