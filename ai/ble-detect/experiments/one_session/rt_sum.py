"""실시간 재생(rt_replay.py) 결과 요약: runs/oneshot/rt/<녹화>_<번들>_<묶음>.json.

- 첫 경보 = 시행 시작 → 그 시행 트랙의 첫 사건이 가짜 api 에 도착한 벽시계 시간(alert_lat_s).
- 자리 확정 = 시행 시작 → 첫 CONFIRMED 사건(confirm_lat_s), '그 뒤' = 확정 − 첫 경보.
- 탐지율 = 시행 중 경보가 난 비율. 정밀도 = 시행 트랙 수 / 분석기가 만든 전체 트랙 수(status.track_events.created) —
  안경이 아닌 기기 트랙이 오경보다. 오경보/h = (전체 − 시행 트랙) / 재생 벽시계 시간.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np


def pct(v, q):
    return round(float(np.percentile(v, q)), 2) if len(v) else None


def main(root: str = "runs/oneshot/rt") -> None:
    agg = defaultdict(lambda: {"rows": [], "created": 0, "wall": 0.0})
    for p in sorted(Path(root).glob("*_*_*.json")):
        rec, model, _ = p.stem.split("_")
        d = json.loads(p.read_text())
        a = agg[(rec, model)]
        a["rows"] += d["rows"]
        a["created"] += int(d["status"]["processing"]["track_events"].get("created", 0))
        a["wall"] += float(d["wall_s"])
    out = {}
    for (rec, model), a in sorted(agg.items()):
        rs = a["rows"]
        al = [r["alert_lat_s"] for r in rs if r["alert_lat_s"] is not None]
        cf = [r["confirm_lat_s"] for r in rs if r["confirm_lat_s"] is not None]
        after = [r["confirm_lat_s"] - r["alert_lat_s"] for r in rs
                 if r["confirm_lat_s"] is not None and r["alert_lat_s"] is not None]
        det = len(al)
        fa = max(a["created"] - det, 0)
        o = {"trials": len(rs), "detected": det, "det_rate": round(det / max(len(rs), 1), 3),
             "precision": round(det / max(a["created"], 1), 3), "fa_tracks": fa,
             "fa_per_h": round(fa / max(a["wall"], 1) * 3600, 2),
             "alert_p50": pct(al, 50), "alert_max": round(max(al), 2) if al else None,
             "alert_le5": round(float(np.mean(np.array(al) <= 5.0)) * det / max(len(rs), 1), 3) if al else 0.0,
             "after_alert_confirm_p50": pct(after, 50), "after_alert_confirm_max": round(max(after), 2) if after else None,
             "confirm_p50": pct(cf, 50), "confirm_max": round(max(cf), 2) if cf else None,
             "seat_correct": sum(1 for r in rs if r["correct"]), "wall_s": round(a["wall"], 1)}
        out[f"{rec}_{model}"] = o
        print(rec, model, o)
    Path(root, "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:])
