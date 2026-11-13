"""python3 -m unittest -v test_replay_publish  (infra/sensor-forwarder 에서)

test_mqtt_lite.FakeBroker(가짜 브로커)와 실제 mqtt_lite.Client 로 재생 발행 규칙을 확인한다. 줄 내용은 임의 값(실측 아님).
"""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import mqtt_lite
import replay_publish as rp
from test_mqtt_lite import FakeBroker


def node(i: int) -> dict:
    return {"t_host_ms": 1794286860000 + i, "src": "node", "port": "udp:7777/OBS-B01", "boot_id": 7,
            "msg": {"type": "obs", "observer_id": "OBS-B01", "t_dev_ms": 500 + i, "device_token": "ab" * 8, "rssi_dbm": -60}}


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.b = FakeBroker()
        self.addCleanup(self.b.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.c = mqtt_lite.Client("127.0.0.1", self.b.port, "REPLAY-1-test", timeout=2.0)
        self.c.connect()
        self.addCleanup(self.c.close)

    def write(self, lines: list[str], name: str = "20261113T010203Z-ab12.jsonl") -> Path:
        p = Path(self.tmp.name) / name
        p.write_text("".join(t + "\n" for t in lines), encoding="utf-8")
        return p

    def ups(self) -> list[dict]:
        return [json.loads(p["payload"]) for p in self.b.all_publishes()]

    def test_publishes_original_lines_unchanged_with_original_file_and_line_numbers(self):
        lines = [json.dumps({"t_host_ms": 1794286859000, "src": "session", "gateway_id": "OBS-GW-1"})]
        lines += [json.dumps(node(i), separators=(",", ":")) for i in range(5)]
        path = self.write(lines)
        r = rp.replay(path, self.c, "local", "REPLAY-1", gw_boot_id="replay-20261113T020000Z-0001", log=lambda *a: None)
        ups = self.ups()
        self.assertEqual(len(ups), 1)
        up = ups[0]
        self.assertEqual(self.b.all_publishes()[0]["topic"], "signull/local/v1/gw/REPLAY-1/up")
        self.assertEqual((up["v"], up["gateway_id"], up["seq"], up["data_kind"]), (1, "REPLAY-1", 0, "REPLAY"))
        self.assertEqual((up["record_file"], up["record_from"]), (path.name, 0))
        # 원본 줄을 바이트 그대로(시각 포함) 싣는다
        raw = self.b.all_publishes()[0]["payload"].decode()
        for t in lines:
            self.assertIn(t, raw)
        self.assertEqual(up["items"][3]["t_host_ms"], 1794286860002)
        self.assertEqual(up["items"][3]["msg"]["t_dev_ms"], 502)
        self.assertEqual((r["batches"], r["items"], r["first_line"], r["last_line"]), (1, 6, 0, 5))

    def test_skipped_lines_split_batches_so_record_from_stays_the_original_line(self):
        lines = [json.dumps(node(0)), json.dumps(node(1)), "펌웨어 로그 줄", json.dumps(node(3)),
                 json.dumps({**node(4), "msg": {"type": "obs", "mac": "aa:bb:cc:dd:ee:ff"}}), json.dumps(node(5))]
        r = rp.replay(self.write(lines), self.c, "local", "REPLAY-1", log=lambda *a: None)
        ups = self.ups()
        self.assertEqual([(u["seq"], u["record_from"], len(u["items"])) for u in ups], [(0, 0, 2), (1, 3, 1), (2, 5, 1)])
        self.assertEqual([u["items"][0]["msg"]["t_dev_ms"] for u in ups], [500, 503, 505])
        self.assertEqual(r["skipped"], {"not_json": 1, "private": 1, "too_big": 0})
        self.assertNotIn("aa:bb", "".join(p["payload"].decode() for p in self.b.all_publishes()))

    def test_blank_lines_split_batches_and_keep_original_line_numbers(self):
        p = Path(self.tmp.name) / "blank.jsonl"
        p.write_text(json.dumps(node(0)) + "\n\n" + json.dumps(node(2)) + "\n   \n" + json.dumps(node(4)) + "\n",
                     encoding="utf-8")
        r = rp.replay(p, self.c, "local", "REPLAY-1", log=lambda *a: None)
        ups = self.ups()
        self.assertEqual([(u["record_from"], u["items"][0]["msg"]["t_dev_ms"]) for u in ups], [(0, 500), (2, 502), (4, 504)])
        self.assertEqual(r["skipped"], {"not_json": 0, "private": 0, "too_big": 0})

    def test_bad_bytes_bom_crlf_lone_cr_and_nan_only_skip_their_own_line(self):
        p = Path(self.tmp.name) / "bytes.jsonl"
        p.write_bytes(b"\xef\xbb\xbf" + json.dumps(node(0)).encode() + b"\r\n"   # 0: BOM + CRLF
                      + b'{"src":"node","x":"\xff\xfe"}\n'                       # 1: UTF-8 아님
                      + json.dumps(node(2)).encode() + b"\n"                      # 2
                      + b'{"t_host_ms":1,"src":"node","v":NaN}\n'                 # 3: NaN
                      + json.dumps(node(4)).replace(", ", ",\r").encode() + b"\n" # 4: 줄 안 단독 \r
                      + json.dumps(node(5)).encode())                             # 5: 끝 줄바꿈 없음
        r = rp.replay(p, self.c, "local", "REPLAY-1", log=lambda *a: None)
        ups = self.ups()
        self.assertEqual([(u["record_from"], [i["msg"]["t_dev_ms"] for i in u["items"]]) for u in ups],
                         [(0, [500]), (2, [502]), (4, [504, 505])])
        self.assertEqual(r["skipped"]["not_json"], 2)
        self.assertNotIn(b"\xef\xbb\xbf", b"".join(x["payload"] for x in self.b.all_publishes()))

    def test_main_refuses_non_replay_gateway_id_before_connecting(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = rp.main([str(self.write([json.dumps(node(0))])), "--broker", "127.0.0.1:1", "--env", "local",
                            "--gateway-id", "OBS-GW-1"])
        self.assertEqual(code, 2)
        self.assertIn("--allow-non-replay-id", err.getvalue())

    def test_main_refuses_prod(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            rp.main([str(self.write([json.dumps(node(0))])), "--broker", "127.0.0.1:1", "--env", "prod",
                     "--gateway-id", "REPLAY-1"])

    def test_large_files_are_split_by_item_and_byte_limits(self):
        lines = [json.dumps(node(i)) for i in range(7)]
        rp.replay(self.write(lines), self.c, "local", "REPLAY-1", max_items=3, log=lambda *a: None)
        self.assertEqual([(u["record_from"], len(u["items"])) for u in self.ups()], [(0, 3), (3, 3), (6, 1)])
        self.b.all_publishes().clear()
        size = len(rp.payload("REPLAY-1", "B", 1, "b.jsonl", 2, [lines[2], lines[3]], 1794286860000))  # 두 줄이 딱 들어가는 크기
        b2 = FakeBroker()
        self.addCleanup(b2.stop)
        c2 = mqtt_lite.Client("127.0.0.1", b2.port, "REPLAY-1-b", timeout=2.0)
        c2.connect()
        self.addCleanup(c2.close)
        rp.replay(self.write(lines[:4], "b.jsonl"), c2, "local", "REPLAY-1", gw_boot_id="B", max_bytes=size, log=lambda *a: None)
        self.assertEqual([(json.loads(p["payload"])["record_from"], len(json.loads(p["payload"])["items"]))
                          for p in b2.all_publishes()], [(0, 2), (2, 2)])

    def test_rejects_names_the_server_would_reject(self):
        with self.assertRaises(ValueError):
            rp.replay(self.write([json.dumps(node(0))], "기록 파일.jsonl"), self.c, "local", "REPLAY-1", log=lambda *a: None)
        with self.assertRaises(ValueError):
            rp.replay(self.write([json.dumps(node(0))]), self.c, "local", "REPLAY 1", log=lambda *a: None)
        self.assertEqual(self.b.all_publishes(), [])


if __name__ == "__main__":
    unittest.main()
