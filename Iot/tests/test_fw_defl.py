"""펌웨어 작은 deflate 압축기(firmware/components/aiglass_common/defl_fixed.c) 왕복 검증.

PC 의 gcc 로 C 파일을 컴파일해 여러 입력을 압축하고, Python 표준 zlib(raw deflate, wbits=-15)으로 풀어
원본과 같은지 본다. gcc 가 없으면 건너뛴다. 합성 입력만 쓴다(실측 데이터 아님).
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "firmware" / "components" / "aiglass_common" / "defl_fixed.c"
INC = ROOT / "firmware" / "components" / "aiglass_common" / "include"

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include "defl_fixed.h"
int main(int argc, char **argv) {
    static unsigned char in[8192], out[8192];
    size_t cap = (size_t)atoi(argv[1]);
    size_t n = fread(in, 1, sizeof in, stdin);
    size_t m = df_compress(in, n, out, cap);
    fwrite(out, 1, m, stdout);
    return m ? 0 : 3;
}
"""


def _synthetic_lines(n: int, seed: int) -> bytes:
    """obs 줄과 비슷한 모양의 합성 JSON 줄 (토큰·값은 난수)."""
    rnd = random.Random(seed)
    toks = ["%016x" % rnd.getrandbits(64) for _ in range(12)]
    out = []
    for i in range(n):
        out.append('{"t":%d,"d":"%s","r":%d,"p":"ADV_IND","m":"0x%04X"}' % (
            1000 + i * 37, rnd.choice(toks), -rnd.randint(30, 95), rnd.choice([0x004C, 0x0006, 0xFFFF])))
    return ("\n".join(out) + "\n").encode()


@unittest.skipUnless(shutil.which("gcc"), "gcc 없음")
class TestFirmwareDeflate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        h = Path(cls.tmp) / "h.c"
        h.write_text(HARNESS)
        cls.exe = os.path.join(cls.tmp, "df")
        subprocess.run(["gcc", "-O2", "-Wall", "-Werror", "-I", str(INC), str(SRC), str(h), "-o", cls.exe],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_df(self, data: bytes, cap: int = 8192) -> tuple[int, bytes]:
        p = subprocess.run([self.exe, str(cap)], input=data, capture_output=True)
        return p.returncode, p.stdout

    def test_roundtrip_various(self):
        rnd = random.Random(7)
        cases = [b"", b"a", b"ab", b"abc" * 1, b"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                 bytes(rnd.getrandbits(8) for _ in range(1500)),  # 압축 안 되는 입력
                 b"x" * 4096, _synthetic_lines(10, 1), _synthetic_lines(60, 2)[:4096]]
        for data in cases:
            with self.subTest(n=len(data)):
                rc, comp = self.run_df(data)
                self.assertEqual(rc, 0)
                self.assertEqual(zlib.decompress(comp, -15), data)

    def test_compresses_obs_like_lines(self):
        data = _synthetic_lines(60, 3)[:4000]
        rc, comp = self.run_df(data)
        self.assertEqual(rc, 0)
        self.assertEqual(zlib.decompress(comp, -15), data)
        self.assertLess(len(comp), len(data) * 0.6)  # 반복 키·토큰이 많은 줄은 크게 줄어야 함

    def test_output_cap_reports_failure(self):
        rnd = random.Random(9)
        data = bytes(rnd.getrandbits(8) for _ in range(2000))  # 압축 안 되는 입력
        rc, comp = self.run_df(data, cap=500)
        self.assertEqual(rc, 3)
        self.assertEqual(comp, b"")

    def test_rejects_too_long_input(self):
        rc, _ = self.run_df(b"y" * 4097)
        self.assertEqual(rc, 3)


if __name__ == "__main__":
    unittest.main()
