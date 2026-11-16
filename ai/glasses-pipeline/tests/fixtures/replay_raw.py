"""실측 녹화(raw JSONL, 읽기 전용) → MQTT `up` 묶음(REPLAY) 변환기.

- 토큰 원문을 저장소에 복사하지 않는다: 실행할 때 원본 경로에서 읽고 메모리에서 묶음을 만든다.
  `--out` 은 저장소 밖 경로만 허용한다.
- 줄은 고치지 않는다(sensor-mqtt-contract §3 "items = JSONL 줄 그대로"). 묶음은 `t_host_ms` 1 s 단위, 2000줄·900 KiB 한도.
- `record_file` = 원본 파일 이름, `gw_boot_id` = `replay-<UTC>-<4hex>`(infra/sensor-forwarder/replay_publish.py 관례).
- `--drop-sync`: 운영 노트북은 SYNC 를 보내지 않으므로(01 §1.1) sync 줄을 빼고 포락선 시계 경로를 시험한다.
  (줄 내용은 그대로, 줄 선택만 바꾼다.)
- 원본이 없으면 `available()` 이 False → 시험은 skip 으로 표시한다.

사용 예(저장소 밖으로만 출력):
  python tests/fixtures/replay_raw.py --raw ~/aiglass/data/raw/EXP-020-wknn-map/live/20261113T030301Z.jsonl --stats
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path

RAW_ROOT = Path(os.environ.get("GLASSPIPE_RAW_ROOT", str(Path.home() / "aiglass/data/raw")))
REPO = Path(__file__).resolve().parents[4]
MAX_LINES = 2000
MAX_BYTES = 900 * 1024
# 연구실 맵 grid4_20261113_room2 와 같은 날 녹화(01 §1.1). 위치 e2e 기본 후보.
LAB_MAP_DAY_GLOB = "EXP-020-wknn-map/live/20261113T*.jsonl"


def available(pattern: str = LAB_MAP_DAY_GLOB) -> list[Path]:
    if not RAW_ROOT.is_dir():
        return []
    return sorted(RAW_ROOT.glob(pattern))


def read_lines(path: Path, drop_sync: bool = False, limit_s: float | None = None):
    """원본 줄(dict) 순회. 파싱 실패 줄은 건너뛴다(원본 녹화 문제는 여기서 판단하지 않음)."""
    t_first = None
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            th = d.get("t_host_ms")
            if isinstance(th, int):
                if t_first is None:
                    t_first = th
                if limit_s is not None and th - t_first > limit_s * 1000:
                    break
            if drop_sync and d.get("src") == "node" and isinstance(d.get("msg"), dict) \
                    and d["msg"].get("type") == "sync":
                continue
            yield d


def iter_batches(path: Path, gateway_id: str = "GW-REPLAY", drop_sync: bool = False,
                 limit_s: float | None = None, data_kind: str = "REPLAY", gw_boot_id: str | None = None):
    """(t_bin_end_ms, payload dict) 순회. payload 는 그대로 json.dumps 해 up 토픽에 발행한다."""
    boot = gw_boot_id or f"replay-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{secrets.token_hex(2)}"
    seq = 0
    line_no = 0
    cur: list[dict] = []
    cur_bytes = 0
    cur_bin = None
    record_from = 0

    def flush():
        nonlocal seq, cur, cur_bytes, record_from
        p = {"v": 1, "gateway_id": gateway_id, "gw_boot_id": boot, "seq": seq, "data_kind": data_kind,
             "record_file": path.name, "record_from": record_from,
             "t_publish_ms": (cur_bin + 1) * 1000 + 100, "items": cur}
        seq += 1
        out = ((cur_bin + 1) * 1000, p)
        cur, cur_bytes = [], 0
        return out

    for d in read_lines(path, drop_sync=drop_sync, limit_s=limit_s):
        th = d.get("t_host_ms")
        b = th // 1000 if isinstance(th, int) else cur_bin
        size = len(json.dumps(d, separators=(",", ":"), ensure_ascii=False).encode()) + 1
        if cur and (b != cur_bin or len(cur) >= MAX_LINES or cur_bytes + size > MAX_BYTES):
            yield flush()
            record_from = line_no
        if b is not None:
            cur_bin = b
        if not cur:
            record_from = line_no
        cur.append(d)
        cur_bytes += size
        line_no += 1
    if cur:
        yield flush()


def summarize(path: Path, drop_sync: bool = False, limit_s: float | None = None) -> dict:
    """녹화 구조 요약(토큰 원문 없이 개수만). 보고서용."""
    n_obs = 0
    toks, rxs = set(), set()
    n_sync = 0
    n_name_hint = 0
    first = last = None
    for d in read_lines(path, drop_sync=drop_sync, limit_s=limit_s):
        th = d.get("t_host_ms")
        if isinstance(th, int):
            first = th if first is None else first
            last = th
        m = d.get("msg") if d.get("src") == "node" else None
        if isinstance(m, dict):
            if m.get("type") == "obs":
                n_obs += 1
                toks.add(m.get("device_token"))
                rxs.add(m.get("observer_id"))
                if m.get("ble_name_pattern"):
                    n_name_hint += 1
            elif m.get("type") == "sync":
                n_sync += 1
    return {"file": path.name, "duration_s": None if first is None else round((last - first) / 1000, 1),
            "n_obs": n_obs, "n_tokens": len(toks), "receivers": sorted(r for r in rxs if r),
            "n_sync": n_sync, "n_obs_with_name_hint": n_name_hint}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--gateway", default="GW-REPLAY")
    ap.add_argument("--drop-sync", action="store_true")
    ap.add_argument("--limit-s", type=float)
    ap.add_argument("--stats", action="store_true", help="구조 요약만(토큰 없이) 출력")
    ap.add_argument("--out", type=Path, help="묶음 JSONL 출력 경로(저장소 밖만)")
    a = ap.parse_args(argv)
    if not a.raw.exists():
        print(f"SKIP: 원본 없음 {a.raw}", file=sys.stderr)
        return 0
    if a.stats:
        print(json.dumps(summarize(a.raw, a.drop_sync, a.limit_s), ensure_ascii=False))
        return 0
    if a.out is None:
        print("--out 또는 --stats 필요", file=sys.stderr)
        return 2
    if str(a.out.resolve()).startswith(str(REPO)):
        print("거부: 토큰이 든 묶음을 저장소 안에 쓰지 않습니다", file=sys.stderr)
        return 2
    n = 0
    with open(a.out, "w", encoding="utf-8") as f:
        for _, p in iter_batches(a.raw, a.gateway, a.drop_sync, a.limit_s):
            f.write(json.dumps(p, separators=(",", ":"), ensure_ascii=False) + "\n")
            n += 1
    print(f"{n} batches -> {a.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
