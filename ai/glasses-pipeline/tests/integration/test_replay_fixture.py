"""재생 픽스처(replay_raw) 자체 확인. 원본 녹화가 없으면 skip. 토큰 원문은 저장소에 쓰지 않는다."""
from __future__ import annotations

import json

import pytest

from fixtures import replay_raw

FILES = replay_raw.available()
pytestmark = pytest.mark.skipif(not FILES, reason=f"실측 원본 없음: {replay_raw.RAW_ROOT}")


def test_batches_follow_up_contract_and_keep_lines_unchanged():
    path = FILES[0]
    orig = list(replay_raw.read_lines(path, limit_s=30))
    got, prev_seq, line = [], -1, 0
    for _, p in replay_raw.iter_batches(path, limit_s=30):
        assert p["v"] == 1 and p["data_kind"] == "REPLAY" and p["record_file"] == path.name
        assert p["seq"] == prev_seq + 1
        assert p["record_from"] == line
        assert 1 <= len(p["items"]) <= replay_raw.MAX_LINES
        assert len(json.dumps(p).encode()) <= 1024 * 1024
        prev_seq = p["seq"]
        line += len(p["items"])
        got.extend(p["items"])
    assert got == orig


def test_drop_sync_removes_only_sync_lines():
    path = FILES[0]
    a = list(replay_raw.read_lines(path, limit_s=30))
    b = list(replay_raw.read_lines(path, limit_s=30, drop_sync=True))
    assert [x for x in a if not (x.get("src") == "node" and (x.get("msg") or {}).get("type") == "sync")] == b


def test_cli_refuses_output_inside_repo(tmp_path):
    inside = replay_raw.REPO / "ai/glasses-pipeline/tests/fixtures/_should_not_exist.jsonl"
    assert replay_raw.main(["--raw", str(FILES[0]), "--out", str(inside), "--limit-s", "2"]) == 2
    assert not inside.exists()
