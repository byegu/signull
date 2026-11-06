"""펌웨어 이진 고정 형식(firmware/node_ble/main/bin_fmt.c) ↔ tools/aiglass/net_udp.decode_bin 왕복 검증.

PC gcc 로 C 인코더를 컴파일해 합성 관측을 staging → 데이터그램 내용(payload)으로 부호화하고,
Python 디코더로 풀어 원래 값과 같은지 본다. 관측 1건 평균 바이트(버퍼/전송)도 확인한다. gcc 없으면 건너뜀.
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

# 입력 한 줄: "O t tokhex rssi pdu cid txp npat uuids" (cid -1 = 없음, txp 999 = 없음, uuids "-" = 없음) 또는 "T <json>"
# 출력: 데이터그램마다 [u16 길이][payload], 마지막에 staged 바이트 수를 stderr 로
HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bin_fmt.h"
int main(int argc, char **argv) {
    static uint8_t staged[200000];
    size_t n = 0, cap = (size_t)atoi(argv[1]);
    char line[600];
    static char uu[64][BF_UUID_MAX + 1];
    int ui = 0;
    while (fgets(line, sizeof line, stdin)) {
        line[strcspn(line, "\n")] = 0;
        if (line[0] == 'T') { size_t w = bf_stage_text(staged + n, sizeof staged - n, line + 2, strlen(line + 2)); if (!w) return 4; n += w; continue; }
        unsigned long t; char tok[17]; int rssi, pdu, cid, txp, npat; char uuids[BF_UUID_MAX + 1];
        if (sscanf(line, "O %lu %16s %d %d %d %d %d %200s", &t, tok, &rssi, &pdu, &cid, &txp, &npat, uuids) != 8) return 5;
        bf_obs_t o = {0};
        o.t_ms = (uint32_t)t; o.rssi = (int8_t)rssi; o.pdu = (uint8_t)pdu;
        for (int i = 0; i < 8; i++) { unsigned v; sscanf(tok + 2 * i, "%2x", &v); o.tok[i] = (uint8_t)v; }
        if (cid >= 0) { o.pflags |= BF_PF_CID; o.cid = (uint16_t)cid; }
        if (txp != 999) { o.pflags |= BF_PF_TXP; o.txp = (int8_t)txp; }
        o.pflags |= (uint8_t)(npat << BF_PF_NPAT_SHIFT);
        if (strcmp(uuids, "-")) { strcpy(uu[ui % 64], uuids); o.uuids = uu[ui++ % 64]; o.uuid_len = (uint8_t)strlen(uuids); o.pflags |= BF_PF_UUID; }
        size_t w = bf_stage_obs(staged + n, sizeof staged - n, &o); if (!w) return 4; n += w;
    }
    fprintf(stderr, "%zu\n", n);
    size_t off = 0; static uint8_t out[8192];
    while (off < n) {
        uint16_t nrec; size_t plen = bf_encode(staged, n, &off, out, cap, &nrec);
        if (!nrec) { off = bf_skip(staged, n, off); continue; }
        uint16_t l = (uint16_t)plen; fwrite(&l, 2, 1, stdout); fwrite(out, 1, plen, stdout);
    }
    return 0;
}
"""

PDUS = list(range(len(net_udp.PDU_NAMES)))


def synth(n: int, n_dev: int, seed: int) -> tuple[list[str], list[dict]]:
    """합성 관측 n 건(기기 n_dev 대, 기기마다 고정 속성) + 사이사이 hb 텍스트 줄."""
    rnd = random.Random(seed)
    devs = []
    for _ in range(n_dev):
        devs.append({"tok": "%016x" % rnd.getrandbits(64), "pdu": rnd.choice(PDUS),
                     "cid": rnd.choice([-1, 0x004C, 0x0006, 0xFFFF]), "txp": rnd.choice([999, -8, 4]),
                     "npat": rnd.choice([0, 0, 0, 2]), "uuids": rnd.choice(["-", "-", "FE9F", "180F;FEAA"])})
    lines, expect = [], []
    t = 1_000_000
    for i in range(n):
        t += rnd.randint(0, 40)
        d = rnd.choice(devs)
        rssi = -rnd.randint(30, 100)
        lines.append(f"O {t} {d['tok']} {rssi} {d['pdu']} {d['cid']} {d['txp']} {d['npat']} {d['uuids']}")
        expect.append({"type": "obs", "t_dev_ms": t, "device_token": d["tok"], "rssi_dbm": rssi,
                       "ble_pdu_type": net_udp.PDU_NAMES[d["pdu"]],
                       "ble_company_id": "" if d["cid"] < 0 else "0x%04X" % d["cid"],
                       "ble_tx_power_dbm": "" if d["txp"] == 999 else str(d["txp"]),
                       "ble_name_pattern": "P%d" % d["npat"] if d["npat"] else "",
                       "ble_service_uuids": "" if d["uuids"] == "-" else d["uuids"]})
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

    def encode(self, lines: list[str], cap: int) -> tuple[list[bytes], int]:
        p = subprocess.run([self.exe, str(cap)], input="\n".join(lines).encode(), capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        out, i = [], 0
        while i < len(p.stdout):
            n = struct.unpack_from("<H", p.stdout, i)[0]
            out.append(p.stdout[i + 2:i + 2 + n])
            i += 2 + n
        return out, int(p.stderr.decode().split()[-1])

    def decode_all(self, payloads: list[bytes]) -> list[dict]:
        msgs = []
        for pl in payloads:
            m, bad = net_udp.decode_bin(pl, "OBS-T-BLE")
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


if __name__ == "__main__":
    unittest.main()
