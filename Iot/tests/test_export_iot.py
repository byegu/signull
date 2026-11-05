"""export_iot: 내보낼 파일 고르기·제3자 토큰 거름 (임시 파일로)."""

import tempfile
import unittest
from pathlib import Path

from aiglass import export_iot as e


class TestExportIot(unittest.TestCase):
    def test_wanted(self):
        base = Path("/x")
        self.assertTrue(e._wanted(Path("/x/main/main.c"), base, None))
        for p in ("/x/build_c3net/a.bin", "/x/build/a.c", "/x/__pycache__/a.py", "/x/EXP/runs/m.json", "/x/a.key",
                  "/x/a.jsonl", "/x/.hidden"):
            self.assertFalse(e._wanted(Path(p), base, None), p)
        self.assertFalse(e._wanted(Path("/x/a.csv"), base, {".md"}))

    def test_token_block(self):
        known = {e.SELFTEST, "a868e5946f76a2b1"}
        with tempfile.TemporaryDirectory() as d:
            def f(name, text):
                p = Path(d) / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
                return p
            self.assertEqual(e.token_block(f("ok.csv", "t\na868e5946f76a2b1\n29b21ed3e2545eab\n"), known), 0)
            self.assertEqual(e.token_block(f("bad.csv", "t\n0123456789abcdef\n"), known), 1)  # 데이터: 하나라도
            md = " ".join(f"{i:016x}" for i in range(1, 6))
            self.assertEqual(e.token_block(f("few.md", md), known), 0)  # 문서: 5 개까지 허용
            self.assertEqual(e.token_block(f("many.md", md + " 00000000000000ff"), known), 6)
            self.assertEqual(e.token_block(f("EXP-0000-example/x.csv", "0123456789abcdef"), known), 0)  # 합성
            self.assertEqual(e.token_block(f("long.csv", "a" * 64), known), 0)  # 해시(64 hex)는 토큰 아님


if __name__ == "__main__":
    unittest.main()
