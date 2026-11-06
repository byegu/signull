"""위치 추정 평가(EXP-012 형식): 모서리 BLE 노드 RSSI → 송신기 위치 → 정답 격자점과의 오차.

입력: `make live` 기록(data/raw/<EXP>/live/*.jsonl) 여러 개(노드마다 따로 켠 live 기록을 함께 넣는다).
정답: 기록 안의 상태 표시(marker) 이름 = config `localization.points` 의 점 이름(예 P11). 그 밖의 상태(moving 등)는 구간을 끊기만 한다.

정의 (값은 모두 config `localization` 에서 읽는다):
- 대상 관측: observer_id ∈ anchors, ble_company_id ∈ target.company_ids (기준 비컨 0xFFFF 등), rssi_dbm 있음.
- 방문(visit): 같은 점 표시가 연속한 한 구간. 점마다 시간 순으로 1, 2, … 번호. 표시 직후 settle_s 는 버린다.
- 창: 방문 구간을 window_s 로 자른 완전한 창. 센서별 관측이 min_obs_per_anchor 이상인 센서가 min_anchors 이상이면 유효.
- 센서 값 v_a = 창 안 RSSI 중앙값(dBm). 채널 정보(+ch): 센서·채널별 중앙값 m_ac.
- 채널 보정값 off_ac = 학습 창들의 평균(m_ac − v_a). 채널 보정 센서 값 = mean_c(m_ac − off_ac).
- 방법 (변형 이름 = 방법, 채널 사용 시 뒤에 "+ch"):
  wcentroid  가중 중심, 가중치 10^(v/20) (보정 불필요; +ch 는 채널 보정 값 사용)
  pathloss   센서별 v = A − 10·n·log10(d) 최소제곱 적합 → 격자 탐색으로 Σ(관측−모델)² 최소 위치 (+ch: 센서·채널별 모델)
  knn        점별 평균 지문(센서별 v; +ch: 센서·채널별 m)과 RMS dB 거리, 가까운 k 점의 1/거리 가중 평균
- 학습/시험: 방문 번호로 한 번에 하나씩 빼는 교차검증(leave-one-visit-out). 방문이 1회뿐이면 보정이 필요한 방법은 n/a.
- 오차 = 추정과 정답의 평면 거리(m). 사분면 = quadrant_split 기준 4구역, 정답과 추정 사분면이 같으면 맞음.
- 요약: 유효 창 비율(coverage), 오차 중앙값·p90·평균·RMSE, 사분면 정확도. 95% CI = 점 단위 군집 부트스트랩(seed 고정).
비교(`compare`): 두 단계의 같은 변형끼리, 그리고 같은 단계 안 변형끼리(예 B 의 pathloss vs pathloss+ch) 중앙 오차 차이와
점 단위 짝지은 부트스트랩 95% CI. 차이 < 0 이면 두 번째가 더 정확.
채널 값 출처: obs 의 `channel`(비어 있지 않으면) 또는 `ble_rx_chan`(node_ble CHAN_PROBE, 실기 검증 전 가설).
"""

from __future__ import annotations

import json
import math
import random
import shutil
from collections import defaultdict
from pathlib import Path

from .common import (ROOT, SYNTHETIC_BANNER, ConfigError, build_manifest, rel, resolve, results_dir, run_id,
                     utc_now, write_csv, write_json)
from .datasets import DataError
from .live_summary import segments
from .svg import grouped_bar_chart
from .svg_loc import cdf_chart, position_map

METHODS = ("wcentroid", "pathloss", "knn")
WINDOW_FIELDS = ["variant", "point", "visit", "t_start_s", "x_true", "y_true", "x_est", "y_est", "error_m",
                 "quadrant_true", "quadrant_est", "quadrant_ok", "n_anchors", "n_obs"]
SUMMARY_FIELDS = ["variant", "method", "uses_channel", "n_windows", "n_valid_windows", "coverage", "error_median_m",
                  "error_median_ci_lo", "error_median_ci_hi", "error_p90_m", "error_mean_m", "error_rmse_m",
                  "quadrant_acc", "quadrant_acc_ci_lo", "quadrant_acc_ci_hi", "n_points", "note"]
POINT_FIELDS = ["variant", "point", "x_true", "y_true", "n_windows", "x_est_mean", "y_est_mean", "error_median_m",
                "quadrant_acc"]
COMPARE_FIELDS = ["comparison", "variant_a", "variant_b", "phase_a", "phase_b", "median_a_m", "median_b_m",
                  "diff_median_m", "diff_ci_lo", "diff_ci_hi", "rel_change", "p90_a_m", "p90_b_m",
                  "quadrant_acc_a", "quadrant_acc_b", "n_points_paired", "verdict"]


# ---------- 설정 ----------

def settings(cfg: dict) -> dict:
    loc = cfg.get("localization")
    if not isinstance(loc, dict):
        raise ConfigError(f"{cfg.get('_config_path')}: `localization` 설정이 없습니다. "
                          "experiments/EXP-012-loc-chanprobe/config.json 의 localization 블록을 참고하세요")
    need = ["area_m", "anchors", "points", "target", "window_s", "settle_s", "min_anchors", "phases"]
    miss = [k for k in need if k not in loc]
    if miss:
        raise ConfigError(f"localization 키 누락: {', '.join(miss)}")
    if len(loc["anchors"]) < 3:
        raise ConfigError("localization.anchors 는 3개 이상이어야 합니다")
    s = dict(loc)
    s.setdefault("min_obs_per_anchor", 1)
    s.setdefault("methods", list(METHODS))
    s.setdefault("knn_k", 3)
    s.setdefault("grid_step_m", 0.05)
    s.setdefault("target_z_m", 1.2)
    s.setdefault("bootstrap", 2000)
    s.setdefault("seed", 12)
    s.setdefault("channel_field_verified", False)
    bad = [m for m in s["methods"] if m not in METHODS]
    if bad:
        raise ConfigError(f"알 수 없는 방법 {bad}. 사용 가능: {', '.join(METHODS)}")
    s["company_ids"] = {c.upper().replace("0X", "0x") for c in s["target"].get("company_ids", [])}
    if not s["company_ids"]:
        raise ConfigError("localization.target.company_ids 가 비었습니다 (예: [\"0xFFFF\"] 기준 비컨)")
    return s


# ---------- 기록 읽기 ----------

def _chan(msg: dict):
    for k in ("channel", "ble_rx_chan"):
        v = msg.get(k)
        if v not in (None, ""):
            try:
                c = int(v)
            except (TypeError, ValueError):
                continue
            if 0 <= c <= 39:
                return c
    return None


def load_records(files: list[str], s: dict) -> tuple[list[dict], list[dict], dict]:
    """→ (대상 관측 [{t, a, rssi, ch}], 표시 [{t_host_ms, state}], 통계)."""
    obs, markers, seen = [], [], set()
    st = {"files": [], "n_node_obs": 0, "n_target_obs": 0, "n_with_channel": 0, "n_markers": 0}
    for f in files:
        p = resolve(f)
        if not p.exists():
            found = sorted(p.parent.glob("*.jsonl")) if p.parent.exists() else []
            hint = "\n  ".join(rel(x) for x in found) or "(없음)"
            raise DataError(f"기록 파일이 없습니다: {f}\n같은 폴더의 기록:\n  {hint}")
        st["files"].append(rel(p))
        with p.open(encoding="utf-8") as fh:
            for i, ln in enumerate(fh, 1):
                try:
                    rec = json.loads(ln)
                except json.JSONDecodeError as e:
                    raise DataError(f"{rel(p)}:{i} JSON 오류 ({e})") from e
                if rec.get("src") == "marker":
                    key = (rec["state"], rec["t_host_ms"] // 50)  # 여러 화면의 같은 표시는 하나로
                    if key not in seen:
                        seen.add(key)
                        markers.append({"t_host_ms": rec["t_host_ms"], "state": rec["state"]})
                    continue
                msg = rec.get("msg") or {}
                if rec.get("src") != "node" or msg.get("type") != "obs":
                    continue
                st["n_node_obs"] += 1
                a = msg.get("observer_id")
                cid = (msg.get("ble_company_id") or "").upper().replace("0X", "0x")
                if a not in s["anchors"] or cid not in s["company_ids"] or msg.get("rssi_dbm") in (None, ""):
                    continue
                ch = _chan(msg)
                st["n_target_obs"] += 1
                st["n_with_channel"] += ch is not None
                obs.append({"t": rec["t_host_ms"], "a": a, "rssi": float(msg["rssi_dbm"]), "ch": ch})
    st["n_markers"] = len(markers)
    if not obs:
        raise DataError(f"대상 관측이 0건입니다. anchors({', '.join(s['anchors'])}) 의 obs 중 Company ID "
                        f"{sorted(s['company_ids'])} 가 있는지, make live 의 ID= 가 anchors 이름과 같은지 확인하세요")
    obs.sort(key=lambda o: o["t"])
    return obs, markers, st


def windows(obs: list[dict], markers: list[dict], s: dict) -> list[dict]:
    """점 표시 구간 → 창 목록 [{point, visit, t0, by_anchor{a: [(rssi, ch)]}}]."""
    t_end = obs[-1]["t"]
    segs = segments(markers, obs[0]["t"], t_end)
    visits: dict[str, int] = defaultdict(int)
    w_ms, settle = int(s["window_s"] * 1000), int(s["settle_s"] * 1000)
    out, j = [], 0
    for seg in segs:
        if seg["state"] not in s["points"]:
            continue
        visits[seg["state"]] += 1
        t = seg["start"] + settle
        while t + w_ms <= seg["end"]:
            while j < len(obs) and obs[j]["t"] < t:
                j += 1
            k, by = j, defaultdict(list)
            while k < len(obs) and obs[k]["t"] < t + w_ms:
                by[obs[k]["a"]].append((obs[k]["rssi"], obs[k]["ch"]))
                k += 1
            out.append({"point": seg["state"], "visit": visits[seg["state"]], "t0": t, "by_anchor": dict(by)})
            t += w_ms
    return out


# ---------- 특징 ----------

def median(v: list[float]):
    if not v:
        return None
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def features(win: dict, s: dict) -> tuple[dict, dict]:
    """→ (센서 값 {a: v}, 센서·채널 값 {(a, c): m}). 관측 부족 센서는 뺀다."""
    va, vac = {}, {}
    for a, lst in win["by_anchor"].items():
        if len(lst) < s["min_obs_per_anchor"]:
            continue
        va[a] = median([r for r, _ in lst])
        byc = defaultdict(list)
        for r, c in lst:
            if c is not None:
                byc[c].append(r)
        for c, rs in byc.items():
            vac[(a, c)] = median(rs)
    return va, vac


def channel_offsets(train: list[dict]) -> dict:
    acc = defaultdict(list)
    for w in train:
        for (a, c), m in w["vac"].items():
            if a in w["va"]:
                acc[(a, c)].append(m - w["va"][a])
    return {k: sum(v) / len(v) for k, v in acc.items()}


def equalized(w: dict, off: dict) -> dict:
    out = {}
    for a in w["va"]:
        vals = [m - off[(a2, c)] for (a2, c), m in w["vac"].items() if a2 == a and (a2, c) in off]
        out[a] = sum(vals) / len(vals) if vals else w["va"][a]
    return out


# ---------- 방법 ----------

def dist(p: tuple, a: dict, z: float) -> float:
    return max(0.1, math.sqrt((p[0] - a["x"]) ** 2 + (p[1] - a["y"]) ** 2 + (z - a.get("z", z)) ** 2))


def wcentroid(vals: dict, anchors: dict) -> tuple:
    ws = {a: 10 ** (v / 20) for a, v in vals.items()}
    tot = sum(ws.values())
    return (sum(ws[a] * anchors[a]["x"] for a in ws) / tot, sum(ws[a] * anchors[a]["y"] for a in ws) / tot)


def fit_pathloss(samples: list[tuple[float, float]]):
    """[(d, rssi)] → (A, n). log10 d 가 모두 같으면 None."""
    if len(samples) < 2:
        return None
    xs = [-10 * math.log10(d) for d, _ in samples]
    ys = [r for _, r in samples]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1e-9:
        return None
    n = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return my - n * mx, n


def grid(s: dict, step: float | None = None, center: tuple | None = None, half: float | None = None) -> list[tuple]:
    """구역 격자. center/half 를 주면 그 주변 정사각형(구역 안으로 잘라냄)."""
    (x0, x1), (y0, y1) = s["area_m"]["x"], s["area_m"]["y"]
    if center is not None:
        x0, x1 = max(x0, center[0] - half), min(x1, center[0] + half)
        y0, y1 = max(y0, center[1] - half), min(y1, center[1] + half)
    st = step or s["grid_step_m"]
    nx, ny = int(round((x1 - x0) / st)), int(round((y1 - y0) / st))
    return [(x0 + i * st, y0 + j * st) for i in range(nx + 1) for j in range(ny + 1)]


def pathloss_locate(obs_vals: dict, models: dict, anchors: dict, s: dict, z: float):
    """거친 격자(4×grid_step) → 최적점 주변 세밀 격자(grid_step) 2단 탐색."""
    terms = [(k[0] if isinstance(k, tuple) else k, models[k], v) for k, v in obs_vals.items() if k in models]
    if len({a for a, _, _ in terms}) < 3:
        return None

    def cost(p):
        e = 0.0
        for a, (A, n), v in terms:
            r = v - (A - 10 * n * math.log10(dist(p, anchors[a], z)))
            e += r * r
        return e

    coarse = 4 * s["grid_step_m"]
    bp = min(grid(s, coarse), key=cost)
    return min(grid(s, None, bp, coarse), key=cost)


def knn_locate(feat: dict, prints: dict, pts: dict, k: int):
    cand = []
    for lab, fp in prints.items():
        common = [key for key in feat if key in fp]
        if len(common) < 3:
            continue
        d = math.sqrt(sum((feat[key] - fp[key]) ** 2 for key in common) / len(common))
        cand.append((d, lab))
    if not cand:
        return None
    cand.sort()
    near = cand[:k]
    ws = [1 / (d + 0.5) for d, _ in near]
    return (sum(w * pts[l]["x"] for w, (_, l) in zip(ws, near)) / sum(ws),
            sum(w * pts[l]["y"] for w, (_, l) in zip(ws, near)) / sum(ws))


# ---------- 평가 ----------

def quadrant(x: float, y: float, q: dict) -> str:
    return ("E" if x >= q["x"] else "W") + ("N" if y >= q["y"] else "S")


def estimate(wins: list[dict], s: dict, use_ch: bool) -> dict[str, list[dict]]:
    """변형별 창 결과. 교차검증 = 방문 번호 하나씩 빼기."""
    anchors, pts, z = s["anchors"], s["points"], s["target_z_m"]
    q = s.get("quadrant_split_m", {"x": sum(s["area_m"]["x"]) / 2, "y": sum(s["area_m"]["y"]) / 2})
    folds = sorted({w["visit"] for w in wins})
    res: dict[str, list[dict]] = defaultdict(list)
    suffix = "+ch" if use_ch else ""
    for f in folds:
        test = [w for w in wins if w["visit"] == f]
        train = [w for w in wins if w["visit"] != f and len(w["va"]) >= s["min_anchors"]]
        off = channel_offsets(train) if use_ch else {}
        models, prints = {}, {}
        if train:
            samples = defaultdict(list)
            fp_acc = defaultdict(lambda: defaultdict(list))
            for w in train:
                p = (pts[w["point"]]["x"], pts[w["point"]]["y"])
                vals = w["vac"] if use_ch else w["va"]
                for key, v in vals.items():
                    a = key[0] if isinstance(key, tuple) else key
                    samples[key].append((dist(p, anchors[a], z), v))
                    fp_acc[w["point"]][key].append(v)
            for key, smp in samples.items():
                m = fit_pathloss(smp)
                if m:
                    models[key] = m
            prints = {lab: {k: sum(v) / len(v) for k, v in d.items()} for lab, d in fp_acc.items()}
        for w in test:
            truth = pts[w["point"]]
            base = {"point": w["point"], "visit": w["visit"], "t_start_s": w["t0"] / 1000,
                    "x_true": truth["x"], "y_true": truth["y"], "n_anchors": len(w["va"]),
                    "n_obs": sum(len(v) for v in w["by_anchor"].values())}
            valid = len(w["va"]) >= s["min_anchors"] and (not use_ch or w["vac"])
            for m in s["methods"]:
                est = None
                if valid:
                    if m == "wcentroid":
                        if not use_ch:
                            est = wcentroid(w["va"], anchors)
                        elif off:
                            est = wcentroid(equalized(w, off), anchors)
                    elif m == "pathloss" and models:
                        est = pathloss_locate(w["vac"] if use_ch else w["va"], models, anchors, s, z)
                    elif m == "knn" and prints:
                        est = knn_locate(w["vac"] if use_ch else w["va"], prints, pts, s["knn_k"])
                row = {**base, "variant": m + suffix}
                if est:
                    err = math.hypot(est[0] - truth["x"], est[1] - truth["y"])
                    qt, qe = quadrant(truth["x"], truth["y"], q), quadrant(est[0], est[1], q)
                    row.update(x_est=est[0], y_est=est[1], error_m=err, quadrant_true=qt, quadrant_est=qe,
                               quadrant_ok=int(qt == qe))
                res[m + suffix].append(row)
    return res


def pct(v: list[float], p: float):
    if not v:
        return None
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def cluster_boot(rows: list[dict], stat, n: int, seed: int):
    by = defaultdict(list)
    for r in rows:
        by[r["point"]].append(r)
    labs = sorted(by)
    if len(labs) < 2:
        return None, None
    rng = random.Random(seed)
    vals = []
    for _ in range(n):
        smp = [r for l in (rng.choice(labs) for _ in labs) for r in by[l]]
        v = stat(smp)
        if v is not None:
            vals.append(v)
    return (pct(vals, 0.025), pct(vals, 0.975)) if vals else (None, None)


def _med_err(rows):
    return median([r["error_m"] for r in rows if r.get("error_m") is not None])


def _qacc(rows):
    q = [r["quadrant_ok"] for r in rows if r.get("quadrant_ok") is not None]
    return sum(q) / len(q) if q else None


def summarize(res: dict, s: dict) -> tuple[list[dict], list[dict]]:
    summ, per_point = [], []
    for var, rows in res.items():
        ok = [r for r in rows if r.get("error_m") is not None]
        errs = [r["error_m"] for r in ok]
        lo, hi = cluster_boot(ok, _med_err, s["bootstrap"], s["seed"])
        qlo, qhi = cluster_boot(ok, _qacc, s["bootstrap"], s["seed"])
        note = "" if ok else "추정 없음 (방문 1회뿐이거나 센서·채널 정보 부족)"
        summ.append({"variant": var, "method": var.split("+")[0], "uses_channel": int(var.endswith("+ch")),
                     "n_windows": len(rows), "n_valid_windows": len(ok),
                     "coverage": len(ok) / len(rows) if rows else None,
                     "error_median_m": median(errs), "error_median_ci_lo": lo, "error_median_ci_hi": hi,
                     "error_p90_m": pct(errs, 0.9), "error_mean_m": sum(errs) / len(errs) if errs else None,
                     "error_rmse_m": math.sqrt(sum(e * e for e in errs) / len(errs)) if errs else None,
                     "quadrant_acc": _qacc(ok), "quadrant_acc_ci_lo": qlo, "quadrant_acc_ci_hi": qhi,
                     "n_points": len({r["point"] for r in ok}), "note": note})
        byp = defaultdict(list)
        for r in rows:
            byp[r["point"]].append(r)
        for lab, lst in sorted(byp.items()):
            o = [r for r in lst if r.get("error_m") is not None]
            per_point.append({"variant": var, "point": lab, "x_true": s["points"][lab]["x"],
                              "y_true": s["points"][lab]["y"], "n_windows": len(o),
                              "x_est_mean": sum(r["x_est"] for r in o) / len(o) if o else None,
                              "y_est_mean": sum(r["y_est"] for r in o) / len(o) if o else None,
                              "error_median_m": _med_err(o), "quadrant_acc": _qacc(o)})
    order = {v: i for i, v in enumerate(variant_order(s))}
    summ.sort(key=lambda r: order.get(r["variant"], 99))
    return summ, per_point


def variant_order(s: dict) -> list[str]:
    return [m for m in s["methods"]] + [m + "+ch" for m in s["methods"]]


# ---------- 명령: locate ----------

def phase_dir(cfg: dict, phase: str) -> Path:
    return results_dir(cfg["experiment_id"]) / "locate" / phase


def _sub(text: str, foot: str) -> str:
    return f"{text} · {foot}" if foot else text


def _footer(s: dict, has_ch: bool) -> str:
    if has_ch and not s["channel_field_verified"]:
        return "⚠ +ch 채널 값은 실기 검증 전 가설"
    return ""


def run(cfg: dict, phase: str, files: list[str]) -> Path:
    s = settings(cfg)
    if phase not in s["phases"]:
        raise ConfigError(f"알 수 없는 단계 '{phase}'. localization.phases: {', '.join(s['phases'])}")
    obs, markers, st = load_records(files, s)
    wins = windows(obs, markers, s)
    if not wins:
        raise DataError(f"점 표시 구간이 없습니다. 기록의 상태 표시 이름이 localization.points "
                        f"({', '.join(list(s['points'])[:6])} …) 와 같은지, 각 구간이 settle_s+window_s "
                        f"({s['settle_s'] + s['window_s']} s) 보다 긴지 확인하세요 (표시 {st['n_markers']}개)")
    for w in wins:
        w["va"], w["vac"] = features(w, s)
    has_ch = st["n_with_channel"] > 0
    want_ch = bool(s["phases"][phase].get("channel_info"))
    if want_ch and not has_ch:
        raise DataError(f"단계 {phase} 는 channel_info=true 인데 기록에 채널 값이 없습니다. "
                        "node_ble 을 CONFIG_AIGLASS_CHAN_PROBE=y 로 빌드하고 make live DETAIL=1 로 기록했는지 확인하세요")
    res = dict(estimate(wins, s, False))
    if has_ch:
        res.update(estimate(wins, s, True))
    summ, per_point = summarize(res, s)
    rows = [r for v in variant_order(s) for r in res.get(v, [])]
    now = utc_now()
    synthetic = cfg.get("data_status") != "real"
    base = phase_dir(cfg, phase)
    out = base / "runs" / run_id(now)
    outputs = [write_csv(out / "windows.csv", rows, WINDOW_FIELDS),
               write_csv(out / "summary.csv", summ, SUMMARY_FIELDS),
               write_csv(out / "by_point.csv", per_point, POINT_FIELDS)]
    outputs += phase_plots(out / "plots", cfg, s, phase, summ, per_point, res, synthetic, has_ch)
    manifest = build_manifest("locate", cfg, now, {f"record_{i}": resolve(f) for i, f in enumerate(files)}, outputs)
    manifest.update(definitions=__doc__, phase=phase, phase_info=s["phases"][phase], stats=st,
                    n_windows=len(wins), visits={p: max(w["visit"] for w in wins if w["point"] == p)
                                                 for p in {w["point"] for w in wins}},
                    channel_field_verified=s["channel_field_verified"])
    outputs.append(write_json(out / "run_manifest.json", manifest))
    latest = base / "latest"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    if synthetic:
        print(SYNTHETIC_BANNER)
    print(f"[{phase}] 기록 {len(files)}개 · 대상 관측 {st['n_target_obs']}건(채널 값 {st['n_with_channel']}) · "
          f"창 {len(wins)}개 → {rel(out)}/")
    print(f"  {'변형':<14}{'유효/전체':>11}{'중앙(m)':>9}{'95% CI':>15}{'p90':>7}{'사분면':>8}")
    for r in summ:
        if r["error_median_m"] is None:
            print(f"  {r['variant']:<14}{r['n_valid_windows']:>5}/{r['n_windows']:<5}  n/a — {r['note']}")
            continue
        ci = (f"{r['error_median_ci_lo']:.2f}–{r['error_median_ci_hi']:.2f}"
              if r["error_median_ci_lo"] is not None else "-")
        print(f"  {r['variant']:<14}{r['n_valid_windows']:>5}/{r['n_windows']:<5}{r['error_median_m']:>9.2f}"
              f"{ci:>15}{r['error_p90_m']:>7.2f}{r['quadrant_acc']:>8.2f}")
    if has_ch and not s["channel_field_verified"]:
        print("  주의: +ch 변형은 ble_rx_chan(컨트롤러 헤더 0번 바이트)이 수신 채널이라는 가설에 기댐 — 실기 검증 전")
    return out


def phase_plots(d: Path, cfg, s, phase, summ, per_point, res, synthetic, has_ch) -> list[Path]:
    outs = []
    exp = cfg["experiment_id"]
    ok = [r for r in summ if r["error_median_m"] is not None]
    foot = _footer(s, has_ch)
    if not ok:
        return outs
    series = {r["variant"]: [x["error_m"] for x in res[r["variant"]] if x.get("error_m") is not None] for r in ok}
    outs.append(cdf_chart(d / "error_cdf.svg", f"{exp} [{phase}] 위치 오차 누적분포",
                          series, subtitle=f"창 {s['window_s']} s · 방문 단위 교차검증", footer=foot,
                          synthetic=synthetic))
    cats = [r["variant"] for r in ok]
    outs.append(write_csv(d / "error_summary.csv", ok, SUMMARY_FIELDS))
    outs.append(grouped_bar_chart(
        d / "error_summary.svg", f"{exp} [{phase}] 방법별 위치 오차", cats, ["중앙값", "p90"],
        [[r["error_median_m"] for r in ok], [r["error_p90_m"] for r in ok]], unit="m", synthetic=synthetic,
        intervals=[[(r["error_median_ci_lo"], r["error_median_ci_hi"]) for r in ok], [None] * len(ok)],
        counts=[[r["n_valid_windows"] for r in ok]] * 2,
        subtitle=_sub("막대 = 오차(m), 수염 = 중앙값 95% CI(점 단위 부트스트랩)", foot)))
    outs.append(grouped_bar_chart(
        d / "quadrant_acc.svg", f"{exp} [{phase}] 사분면 정확도", cats, ["사분면 정확도"],
        [[r["quadrant_acc"] for r in ok]], unit="ratio", synthetic=synthetic,
        intervals=[[(r["quadrant_acc_ci_lo"], r["quadrant_acc_ci_hi"]) for r in ok]],
        counts=[[r["n_valid_windows"] for r in ok]], subtitle=_sub("수염 = 95% CI(점 단위 부트스트랩)", foot)))
    q = s.get("quadrant_split_m")
    for var in cats:
        pts = [{"label": p["point"], "x": p["x_true"], "y": p["y_true"], "ex": p["x_est_mean"],
                "ey": p["y_est_mean"], "err": p["error_median_m"] or 0, "n": p["n_windows"]}
               for p in per_point if p["variant"] == var]
        outs.append(position_map(d / f"map_{var.replace('+', '_')}.svg", f"{exp} [{phase}] {var}: 실제 vs 추정",
                                 s["area_m"], s["anchors"], pts, quadrant=q, synthetic=synthetic,
                                 subtitle="원 = 정답 점, 점 = 창별 추정의 평균", footer=foot))
    return outs


# ---------- 명령: compare ----------

def _load_latest(cfg: dict, phase: str) -> tuple[list[dict], list[dict], dict]:
    d = phase_dir(cfg, phase) / "latest"
    if not (d / "windows.csv").exists():
        raise DataError(f"단계 {phase} 결과가 없습니다 ({rel(d)}). 먼저 make locate EXP={cfg['experiment_id']} "
                        f"PHASE={phase} FILE=\"…jsonl …\" 를 실행하세요")
    import csv
    with (d / "windows.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["error_m"] = float(r["error_m"]) if r["error_m"] else None
        r["quadrant_ok"] = int(r["quadrant_ok"]) if r["quadrant_ok"] else None
    with (d / "summary.csv").open(encoding="utf-8") as f:
        summ = list(csv.DictReader(f))
    man = json.loads((d / "run_manifest.json").read_text(encoding="utf-8"))
    return rows, summ, man


def paired_diff(ra: list[dict], rb: list[dict], n: int, seed: int):
    """점 단위 짝지은 부트스트랩: 같은 점 집합을 뽑아 median_b − median_a."""
    ba, bb = defaultdict(list), defaultdict(list)
    for r in ra:
        if r.get("error_m") is not None:
            ba[r["point"]].append(r["error_m"])
    for r in rb:
        if r.get("error_m") is not None:
            bb[r["point"]].append(r["error_m"])
    labs = sorted(set(ba) & set(bb))
    if not labs:
        return None, None, None, 0
    diff = median([e for l in labs for e in bb[l]]) - median([e for l in labs for e in ba[l]])
    if len(labs) < 2:
        return diff, None, None, len(labs)
    rng = random.Random(seed)
    vals = []
    for _ in range(n):
        pick = [rng.choice(labs) for _ in labs]
        vals.append(median([e for l in pick for e in bb[l]]) - median([e for l in pick for e in ba[l]]))
    return diff, pct(vals, 0.025), pct(vals, 0.975), len(labs)


def compare(cfg: dict, phase_a: str | None = None, phase_b: str | None = None) -> Path:
    s = settings(cfg)
    comp = s.get("compare", {})
    phase_a = phase_a or comp.get("a")
    phase_b = phase_b or comp.get("b")
    if not phase_a or not phase_b:
        raise ConfigError("비교할 단계를 A= B= 로 주거나 localization.compare.a/b 를 설정하세요")
    ra, sa, ma = _load_latest(cfg, phase_a)
    rb, sb, mb = _load_latest(cfg, phase_b)
    by = lambda rows: {v: [r for r in rows if r["variant"] == v] for v in {r["variant"] for r in rows}}
    va, vb = by(ra), by(rb)
    pairs = []
    for v in variant_order(s):  # 같은 변형: 단계 A vs 단계 B (환경·날짜·펌웨어 차이 전체)
        if v in va and v in vb:
            pairs.append(("between_phases", phase_a, v, phase_b, v))
    for m in s["methods"]:  # 단계 B 안: 채널 무시 vs 채널 사용 (같은 데이터, 채널 정보 효과만)
        if m in vb and m + "+ch" in vb:
            pairs.append(("channel_effect", phase_b, m, phase_b, m + "+ch"))
        if m in va and m + "+ch" in vb:  # 펌웨어 수정 전(무시) vs 후(사용): 사용자가 묻는 전체 효과
            pairs.append(("before_after", phase_a, m, phase_b, m + "+ch"))
    src = {phase_a: va, phase_b: vb}
    rows = []
    for kind, pa, a, pb, b in pairs:
        A, B = src[pa][a], src[pb][b]
        d, lo, hi, n = paired_diff(A, B, s["bootstrap"], s["seed"])
        ma_, mb_ = _med_err(A), _med_err(B)
        verdict = "n/a"
        if d is not None and lo is not None:
            verdict = "B 가 더 정확" if hi < 0 else ("A 가 더 정확" if lo > 0 else "차이 불확실(CI 가 0 포함)")
        rows.append({"comparison": kind, "phase_a": pa, "variant_a": a, "phase_b": pb, "variant_b": b,
                     "median_a_m": ma_, "median_b_m": mb_, "diff_median_m": d, "diff_ci_lo": lo, "diff_ci_hi": hi,
                     "rel_change": (d / ma_) if d is not None and ma_ else None,
                     "p90_a_m": pct([r["error_m"] for r in A if r.get("error_m") is not None], 0.9),
                     "p90_b_m": pct([r["error_m"] for r in B if r.get("error_m") is not None], 0.9),
                     "quadrant_acc_a": _qacc(A), "quadrant_acc_b": _qacc(B), "n_points_paired": n,
                     "verdict": verdict})
    if not rows:
        raise DataError(f"{phase_a} 와 {phase_b} 사이에 비교할 수 있는 변형이 없습니다 (각 단계 summary.csv 확인)")
    now = utc_now()
    synthetic = cfg.get("data_status") != "real"
    out = results_dir(cfg["experiment_id"]) / "locate" / "compare" / f"{phase_a}__vs__{phase_b}" / run_id(now)
    outputs = [write_csv(out / "comparison.csv", rows, COMPARE_FIELDS)]
    outputs += compare_plots(out / "plots", cfg, s, phase_a, phase_b, va, vb, rows, synthetic)
    manifest = build_manifest("locate-compare", cfg, now,
                              {f"{phase_a}_windows": phase_dir(cfg, phase_a) / "latest" / "windows.csv",
                               f"{phase_b}_windows": phase_dir(cfg, phase_b) / "latest" / "windows.csv"}, outputs)
    manifest.update(definitions=__doc__, source_runs={phase_a: ma["run_id"], phase_b: mb["run_id"]},
                    channel_field_verified=s["channel_field_verified"])
    outputs.append(write_json(out / "run_manifest.json", manifest))
    if synthetic:
        print(SYNTHETIC_BANNER)
    print(f"비교 {phase_a}(run {ma['run_id']}) vs {phase_b}(run {mb['run_id']}) → {rel(out)}/")
    names = {"between_phases": "단계 간 같은 방법", "channel_effect": "B 안 채널 효과", "before_after": "수정 전→후"}
    for r in rows:
        if r["diff_median_m"] is None:
            continue
        ci = f"[{r['diff_ci_lo']:+.2f}, {r['diff_ci_hi']:+.2f}]" if r["diff_ci_lo"] is not None else "[CI 없음]"
        rel_c = f"{r['rel_change'] * 100:+.0f}%" if r["rel_change"] is not None else ""
        print(f"  {names[r['comparison']]:<14} {r['phase_a']}:{r['variant_a']:<12} {r['median_a_m']:.2f} m → "
              f"{r['phase_b']}:{r['variant_b']:<12} {r['median_b_m']:.2f} m  차이 {r['diff_median_m']:+.2f} m "
              f"{rel_c} {ci}  {r['verdict']}")
    return out


def compare_plots(d: Path, cfg, s, pa, pb, va, vb, rows, synthetic) -> list[Path]:
    exp = cfg["experiment_id"]
    outs = []
    foot = _footer(s, any(v.endswith("+ch") for v in vb))
    methods = [m for m in s["methods"] if m in va or m in vb or m + "+ch" in vb]
    series_def = [(f"{pa} (채널 무시)", va, ""), (f"{pb} (채널 무시)", vb, ""), (f"{pb} (+ch)", vb, "+ch")]

    def stat(src, v, f):
        rr = src.get(v)
        return f(rr) if rr else None

    vals = [[stat(src, m + suf, _med_err) for m in methods] for _, src, suf in series_def]
    cis = [[(cluster_boot([r for r in src.get(m + suf, []) if r.get("error_m") is not None], _med_err,
                          s["bootstrap"], s["seed"]) if src.get(m + suf) else None) for m in methods]
           for _, src, suf in series_def]
    outs.append(write_csv(d / "median_error.csv",
                          [{"method": m, **{name: vals[i][j] for i, (name, _, _) in enumerate(series_def)}}
                           for j, m in enumerate(methods)], ["method"] + [n for n, _, _ in series_def]))
    outs.append(grouped_bar_chart(
        d / "median_error.svg", f"{exp} 위치 오차 중앙값: 수정 전 vs 후", methods, [n for n, _, _ in series_def],
        vals, unit="m", synthetic=synthetic, intervals=cis,
        subtitle=_sub("낮을수록 정확 · 수염 = 95% CI(점 단위 부트스트랩)", foot)))
    qv = [[stat(src, m + suf, _qacc) for m in methods] for _, src, suf in series_def]
    outs.append(grouped_bar_chart(
        d / "quadrant_acc.svg", f"{exp} 사분면 정확도: 수정 전 vs 후", methods, [n for n, _, _ in series_def],
        qv, unit="ratio", synthetic=synthetic, subtitle=_sub("높을수록 정확", foot)))
    for m in methods:
        ser = {}
        for name, src, suf in series_def:
            e = [r["error_m"] for r in src.get(m + suf, []) if r.get("error_m") is not None]
            if e:
                ser[name] = e
        if ser:
            outs.append(cdf_chart(d / f"cdf_{m}.svg", f"{exp} {m}: 위치 오차 누적분포 (수정 전 vs 후)", ser,
                                  subtitle="왼쪽·위로 갈수록 정확", footer=foot, synthetic=synthetic))
    dr = [r for r in rows if r["diff_median_m"] is not None]
    if dr:
        tag = {"between_phases": "A→B 동일", "channel_effect": "B 채널효과", "before_after": "수정 전→후"}
        labels = [f"{r['variant_b']}\n{tag[r['comparison']]}" for r in dr]
        outs.append(grouped_bar_chart(
            d / "diff_median.svg", f"{exp} 중앙 오차 변화 (B − A, 음수 = 개선)", labels, ["중앙 오차 차이"],
            [[r["diff_median_m"] for r in dr]], unit="m", synthetic=synthetic,
            intervals=[[(r["diff_ci_lo"], r["diff_ci_hi"]) if r["diff_ci_lo"] is not None else None for r in dr]],
            subtitle=_sub("수염 = 점 단위 짝지은 부트스트랩 95% CI · A→B 동일 = 환경 차이 대조", foot)))
    return outs
