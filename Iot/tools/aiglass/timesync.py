"""공통 시간 기준(SYNC) 분석 — 보드 시각 ↔ 기준 시각(노트북·게이트웨이) 오프셋 추정 (2026-11-05, 1단계).

펌웨어(aiglass_common): `SYNC <t_ref_ms> [src]` 를 받은 순간의 기기 시각을 붙여
    {"type":"sync","observer_id","t_ref_ms","t_dev_ms","src":"host"|"gw","n"}
로 답한다. 두 시각이 한 줄에 있으므로 답이 늦게 도착해도 된다.
- 표본 하나: d = t_dev_ms − t_ref_ms = (실제 오프셋) + (기준 → 보드 전달 지연 ≥ 0)
- 오프셋 추정 = min(d) (전달 지연이 가장 짧았던 표본). 퍼짐 = 중앙값 − 최솟값(전달 지연의 흔들림 크기).
- 드리프트: 시간 구간마다 min(d) 를 구해 기울기(ppm)를 낸다.
- 연결(BLE 경유 센서): 센서 → 게이트웨이(src gw) 와 게이트웨이 → 노트북(src host) 를 더해 센서 → 노트북.
  같은 센서에 노트북 직접(src host) 표본도 있으면 둘의 차이로 연결 계산의 오차를 본다.

make sync-check FILE=… : 기록(make live 또는 make ble-coex-run JSONL) → results/<EXP>/sync/<기록>/offsets.csv + manifest.
"""

from __future__ import annotations

import json
from pathlib import Path

from .common import ROOT, build_manifest, rel, results_dir, utc_now, write_csv, write_json
from .datasets import DataError


def samples_from_records(recs: list[dict]) -> list[dict]:
    """기록 줄에서 sync 표본을 꺼낸다. make live: src node, msg; make ble-coex-run: src sensor|gw, msg."""
    out = []
    for r in recs:
        m = r.get("msg")
        if not isinstance(m, dict) or m.get("type") != "sync":
            continue
        try:
            out.append({"observer_id": m.get("observer_id", ""), "boot_id": r.get("boot_id", ""),
                        "src": m.get("src", "host"), "t_ref_ms": int(m["t_ref_ms"]), "t_dev_ms": int(m["t_dev_ms"]),
                        "port": r.get("port", "")})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _q(v: list[float], p: float):
    if not v:
        return None
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def drift_ppm(samples: list[dict], bin_ms: int = 60_000) -> float | None:
    """구간별 min(d) 의 기울기(ppm). 구간이 2개 미만이면 None."""
    if len(samples) < 2:
        return None
    t0 = min(s["t_ref_ms"] for s in samples)
    bins: dict[int, int] = {}
    for s in samples:
        b = (s["t_ref_ms"] - t0) // bin_ms
        d = s["t_dev_ms"] - s["t_ref_ms"]
        bins[b] = min(bins.get(b, d), d)
    if len(bins) < 2:
        return None
    xs = [(b + 0.5) * bin_ms for b in bins]
    ys = list(bins.values())
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den) * 1e6 if den else None


def offsets(samples: list[dict]) -> list[dict]:
    """(observer_id, boot_id, src) 별 오프셋 추정."""
    groups: dict[tuple, list[dict]] = {}
    for s in samples:
        groups.setdefault((s["observer_id"], s["boot_id"], s["src"]), []).append(s)
    rows = []
    for (oid, boot, src), ss in sorted(groups.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        d = [s["t_dev_ms"] - s["t_ref_ms"] for s in ss]
        mn, md, dr = min(d), _q(d, 0.5), drift_ppm(ss)
        rows.append({"observer_id": oid, "boot_id": boot, "src": src, "n": len(d), "offset_ms": mn,
                     "spread_p50_ms": md - mn, "spread_p90_ms": _q(d, 0.9) - mn,
                     "drift_ppm": round(dr, 2) if dr is not None else ""})
    return rows


def chain(rows: list[dict]) -> list[dict]:
    """BLE 경유 센서(src gw)를 게이트웨이(src host) 오프셋과 이어 센서 → 노트북 오프셋을 낸다.
    게이트웨이는 observer_id 가 'GW' 를 포함하는 보드로 본다(node_gw 기본 OBS-GW-*). 같은 센서의 직접(src host) 값이 있으면 비교."""
    gw = [r for r in rows if r["src"] == "host" and "GW" in r["observer_id"]]
    if not gw:
        return []
    g = max(gw, key=lambda r: r["n"])  # 표본이 가장 많은 게이트웨이 부팅
    out = []
    for r in rows:
        if r["src"] != "gw":
            continue
        c = r["offset_ms"] + g["offset_ms"]  # (t_dev − t_gw) + (t_gw − t_host) = t_dev − t_host
        direct = [x for x in rows if x["src"] == "host" and x["observer_id"] == r["observer_id"]]
        d = max(direct, key=lambda x: x["n"]) if direct else None
        out.append({"observer_id": r["observer_id"], "via": g["observer_id"], "chain_offset_ms": c,
                    "direct_offset_ms": d["offset_ms"] if d else "", "chain_minus_direct_ms": c - d["offset_ms"] if d else "",
                    "n_sensor_gw": r["n"], "n_gw_host": g["n"]})
    return out


OFF_FIELDS = ["observer_id", "boot_id", "src", "n", "offset_ms", "spread_p50_ms", "spread_p90_ms", "drift_ppm"]
CHAIN_FIELDS = ["observer_id", "via", "chain_offset_ms", "direct_offset_ms", "chain_minus_direct_ms", "n_sensor_gw", "n_gw_host"]


def run(cfg: dict, files: list[str]) -> Path:
    recs, paths = [], []
    for f in files:
        p = Path(f) if Path(f).is_absolute() else ROOT / f
        if not p.exists():
            raise DataError(f"기록 파일이 없습니다: {f}")
        paths.append(p)
        with open(p, encoding="utf-8") as fh:
            recs += [json.loads(ln) for ln in fh if ln.strip()]
    ss = samples_from_records(recs)
    if not ss:
        raise DataError("기록에 sync 줄이 없습니다 — SYNC 를 지원하는 펌웨어(node_ble 0.5.5-net, node_wifi 0.5.1-ble, node_gw 0.3.0 이상)와 "
                        "SYNC 를 보내는 수집(make live, make ble-coex-run)으로 다시 기록하세요")
    rows = offsets(ss)
    ch = chain(rows)
    now = utc_now()
    out = results_dir(cfg["experiment_id"]) / "sync" / (paths[0].stem if len(paths) == 1 else f"{paths[0].stem}__+{len(paths) - 1}")
    out.mkdir(parents=True, exist_ok=True)
    outs = [write_csv(out / "offsets.csv", rows, OFF_FIELDS)]
    if ch:
        outs.append(write_csv(out / "chain.csv", ch, CHAIN_FIELDS))
    write_json(out / "run_manifest.json", build_manifest("sync-check", cfg, now, {p.name: p for p in paths}, outs))
    print(f"sync 표본 {len(ss)}개 → {rel(out)}")
    for r in rows:
        print(f"  {r['observer_id']:14s} src={r['src']:4s} n={r['n']:4d} 오프셋 {r['offset_ms']} ms, 퍼짐 p50 {r['spread_p50_ms']} / p90 {r['spread_p90_ms']} ms, 드리프트 {r['drift_ppm']} ppm")
    for c in ch:
        print(f"  연결 {c['observer_id']} via {c['via']}: {c['chain_offset_ms']} ms, 직접 {c['direct_offset_ms']} ms, 차이 {c['chain_minus_direct_ms']} ms")
    return out
