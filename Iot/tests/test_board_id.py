"""board_id: 이름 제안·중복 검사·대장 갱신 (보드 없이)."""

import tempfile
import unittest
from pathlib import Path

from aiglass import board_id, usb_attach
from aiglass.common import ConfigError

ROWS = [{"id": "OBS-W01", "hw": "aaaa0001", "chip": "esp32c5", "role": "wifi", "fw": "node_wifi-0.5.2-ble", "assigned_utc": "x"},
        {"id": "OBS-B01", "hw": "bbbb0001", "chip": "esp32c3", "role": "ble", "fw": "node_ble-0.5.6-net", "assigned_utc": "x"}]


class TestBoardId(unittest.TestCase):
    def test_role(self):
        self.assertEqual([board_id.role_of(f) for f in ("node_gw-0.3.1", "node_wifi-0.5.2-ble", "node_ble-0.5.6-net", "", None)],
                         ["gw", "wifi", "ble", "other", "other"])

    def test_next_id(self):
        self.assertEqual(board_id.next_id("wifi", ROWS), "OBS-W02")
        self.assertEqual(board_id.next_id("ble", ROWS, {"OBS-B02"}), "OBS-B03")
        self.assertEqual(board_id.next_id("gw", ROWS, {"OBS-GW-1"}), "OBS-GW-2")
        self.assertIsNone(board_id.next_id("other", ROWS))

    def test_check_new_and_same(self):
        self.assertEqual(board_id.check_assign("OBS-W02", "cccc0001", ROWS), [])
        self.assertEqual(board_id.check_assign("OBS-W01", "aaaa0001", ROWS), [])  # 같은 보드에 같은 ID 다시

    def test_check_blocks(self):
        for bad_id, hw in (("OBS W1", "cccc0001"), ("X" * 32, "cccc0001"), ("OBS-W03", ""), ("OBS-W03", "00000000")):
            with self.assertRaises(ConfigError):
                board_id.check_assign(bad_id, hw, ROWS)
        with self.assertRaises(ConfigError):  # 다른 보드의 ID
            board_id.check_assign("OBS-W01", "cccc0001", ROWS)
        with self.assertRaises(ConfigError):  # 이 보드는 이미 다른 ID
            board_id.check_assign("OBS-W09", "aaaa0001", ROWS)
        self.assertEqual(len(board_id.check_assign("OBS-W01", "cccc0001", ROWS, force=True)), 1)

    def test_apply_and_roundtrip(self):
        info = {"hw": "aaaa0001", "chip": "esp32c5", "fw": "node_wifi-0.5.2-ble"}
        rows = board_id.apply_assign("OBS-W05", info, ROWS, "2026-11-05T00:00:00Z")  # 이 보드 ID 변경(FORCE 뒤)
        self.assertEqual(sorted((r["id"], r["hw"]) for r in rows), [("OBS-B01", "bbbb0001"), ("OBS-W05", "aaaa0001")])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "boards.csv"
            board_id.save_registry(rows, p)
            self.assertEqual([r["id"] for r in board_id.load_registry(p)], ["OBS-B01", "OBS-W05"])
            self.assertEqual(board_id.load_registry(Path(d) / "none.csv"), [])

    def test_collector_record_fills_pending(self):
        with tempfile.TemporaryDirectory() as d:
            old = board_id.COLLECTORS
            board_id.COLLECTORS = Path(d)
            try:
                p = Path(d) / "OBS-B01.md"
                p.write_text(f"| 무선 어댑터 | {board_id.PENDING} |\n\n| 날짜 | 변경 |\n|---|---|\n", encoding="utf-8")
                board_id._collector_record("OBS-B01", {"hw": "bbbb0001", "chip": "esp32c3", "fw": "node_ble-0.5.6-net"},
                                           "2026-11-05T00:00:00Z")
                t = p.read_text(encoding="utf-8")
                self.assertNotIn(board_id.PENDING, t)
                self.assertIn("bbbb0001", t)
                self.assertTrue(t.rstrip().endswith("ID 저장(NVS) |"))
            finally:
                board_id.COLLECTORS = old


class TestUsbAttach(unittest.TestCase):
    def test_parse_list(self):
        txt = """Connected:
BUSID  VID:PID    DEVICE                                                        STATE
1-1    3151:4015  USB 입력 장치                                                     Not shared
1-3    303a:1001  USB 직렬 장치(COM9), USB JTAG/serial debug unit                   Attached
1-4    303a:1001  USB 직렬 장치(COM13), USB JTAG/serial debug unit                  Shared
2-1.2  303a:1001  USB 직렬 장치(COM14), USB JTAG/serial debug unit                  Not shared

Persisted:
GUID                                  DEVICE
"""
        b = [d for d in usb_attach.parse_list(txt) if d["vidpid"] == usb_attach.VIDPID]
        self.assertEqual([(d["busid"], d["state"]) for d in b], [("1-3", "Attached"), ("1-4", "Shared"), ("2-1.2", "Not shared")])


if __name__ == "__main__":
    unittest.main()
