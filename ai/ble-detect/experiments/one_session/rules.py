"""경보 규칙 탐색(재학습 없음): pairs.py --dump 덤프로 후보 점수·거르기·경보 규칙을 바꿔 R5·P 를 다시 계산한다.

- 덤프에는 B 에서 (RSSI 를 뺀) 거르기 뒤 점수 ≥ 0.01 인 창이 있는 토큰의 모든 창과 모든 시행 창이 있다. 여기 없는 토큰은
  어떤 규칙에서도(점수 ≥ 0.01 이 필요) 경보를 낼 수 없으므로 FA 계산이 정확하다(RSSI 를 끄는 규칙 포함).
- 규칙 모수는 개발 쌍에서만 고른다(split_20261119.json). 쌍별 임계값 thr 은 A 에서 정한 값(pairs.csv)을 그대로 쓴다.
"""
from __future__ import annotations

import argparse
import itertools
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.alert import AlertParams

from .pairs import alerts, sid_file

DS = (1.0, 1.3, 1.5, 1.7, 2.0, 2.5, 3.0, 4.5)


def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def cusum_first(d: pd.DataFrame, s: np.ndarray, c: float, h: float) -> pd.Series:
    """토큰별 S_t = max(0, S_{t-1} + logit(s_t) − c), S ≥ h 인 첫 창 끝. 창 공백 > 30 s 면 S=0.
    거르기 실패(s=0)는 logit 하한(−13.8)이라 S 가 사실상 0 으로 돌아간다."""
    out = {}
    order = np.lexsort((d["window_end"].to_numpy(), d["src_key"].to_numpy()))
    src = d["src_key"].to_numpy()[order]
    e = d["window_end"].to_numpy()[order]
    z = logit(s[order]) - c
    S, prev, last_e = 0.0, None, None
    for i in range(len(src)):
        if src[i] != prev:
            S, prev, last_e = 0.0, src[i], None
            done = False
        if done:
            continue
        if last_e is not None and e[i] - last_e > 31_000:
            S = 0.0
        S = max(0.0, S + z[i])
        last_e = e[i]
        if S >= h:
            out[src[i]] = e[i]
            done = True
    return pd.Series(out, dtype=float)


def cusum_events(d, s, c, h) -> pd.Series:
    """FA 용: 토큰별 첫 경보 하나만 센다(사건 수 = 경보 토큰 수 — 1/1 사건 병합과 비슷한 보수적 근사가 아님에 주의)."""
    return cusum_first(d, s, c, h)


def room_threshold(full: pd.DataFrame, gs_full: np.ndarray, ends: np.ndarray, selfkeys: np.ndarray, k: int,
                   horizon_ms: int, exclude: set) -> np.ndarray:
    """R17 H20 방 적응 임계: 창 끝 E 직전 horizon 안에서 다른 토큰들의 (거르기 뒤) 최고 점수 중 k 번째 큰 값.
    라벨 없이 그 방에서 '안경처럼 보이는 주변 기기' 수준을 따라간다(인과적: E 이전 창만)."""
    fe = full["window_end"].to_numpy()
    fk = full["src_key"].to_numpy()
    o = np.argsort(fe, kind="stable")
    fe, fk, gs = fe[o], fk[o], gs_full[o]
    out = np.zeros(len(ends))
    excl_arr = np.isin(fk, list(exclude)) if exclude else np.zeros(len(fk), bool)
    for i, (e, sk) in enumerate(zip(ends, selfkeys)):
        lo, hi = np.searchsorted(fe, e - horizon_ms, "left"), np.searchsorted(fe, e, "left")
        if hi <= lo:
            continue
        if k == 1:
            m = (fk[lo:hi] != sk) & ~excl_arr[lo:hi]
            if m.any():
                out[i] = gs[lo:hi][m].max()
            continue
        sub = pd.Series(gs[lo:hi]).groupby(fk[lo:hi]).max()
        sub = sub[[x for x in sub.index if x != sk and x not in exclude]]
        if len(sub) >= k:
            out[i] = np.sort(sub.to_numpy())[-k]
    return out


def eval_rule(dump: pd.DataFrame, row: pd.Series, rule: dict) -> dict:
    out = {}
    room = rule.get("room")
    full0 = gsf = None
    accepted_full: dict = {}
    gk0 = set()
    for kind in ("full", "trial"):
        d = dump[dump["kind"] == kind]
        s = d["raw"].to_numpy(np.float64).copy()
        ok = d["ok_shape"].to_numpy() & (d["ok_ev"].to_numpy() if rule.get("ev", True) else True)
        r = rule.get("rssi", "abs")
        if r == "abs":
            ok &= d["ok_rssi"].to_numpy()
        elif r.startswith("shift"):
            # A 하한을 x dB 낮춘다: A 하한 = 덤프에 없으므로 row["rssi_lo"](a_bounds 로 계산)
            ok &= d["rssi_max_rx"].to_numpy(np.float64) >= row["rssi_lo"] - float(r[5:])
        elif r.startswith("absorrank"):
            ok &= d["ok_rssi"].to_numpy() | (d["rssi_rank"].to_numpy(np.float64) >= float(r[9:]))
        elif r.startswith("rank"):
            ok &= d["rssi_rank"].to_numpy(np.float64) >= float(rule["rssi"][4:])
        if "strong" in rule:
            # 비대칭 근거(H13): 한 사건(간격 없음) 창은 방 안 RSSI 순위 ≥ r 또는 수신기 ≥ m 대가 동시에 받았을 때만 즉시,
            # 아니면 두 번째 광고 사건(주기 확인 — 외형 범위가 주기 일치·짧은 간격을 검사)을 기다린다.
            r_, m_ = rule["strong"]
            one = d["pm_n"].to_numpy(np.float64) < 1
            nrx = d["n_receivers_seen"].to_numpy(np.float64)
            strong = (d["rssi_rank"].to_numpy(np.float64) >= r_) | (
                (nrx / row["n_rx"] >= m_) if m_ < 1 else (nrx >= m_))
            if rule.get("strong_abs"):
                sa = d["ok_rssi"].to_numpy()
                if "abs_rank" in rule:
                    sa = sa & (d["rssi_rank"].to_numpy(np.float64) >= rule["abs_rank"])
                if "abs_nrx" in rule:
                    sa = sa & (nrx >= rule["abs_nrx"])
                strong |= sa
            ok &= ~one | strong
        if rule.get("two_event"):
            # R17 H19 주기 잠금 2사건: 광고 사건이 하나뿐인 창은(선택적으로 매우 확실한 경우 말고는) 후보가 아니고,
            # 사건이 둘 이상이면 합친 간격의 P* 일치 비율이 match_min 이상이어야 한다(외형 범위보다 엄격)
            pm_n = d["pm_n"].to_numpy(np.float64)
            pmf = d["pm_match_frac"].to_numpy(np.float64)
            two = (pm_n >= 1) & (np.nan_to_num(pmf, nan=0.0) >= rule.get("match_min", 1.0))
            single_ok = np.zeros(len(d), bool)
            if rule.get("single"):
                sthr, srank = rule["single"]
                sr = d["rssi_rank"].to_numpy(np.float64) >= srank
                if rule.get("single_abs"):
                    sr |= d["ok_rssi"].to_numpy(bool)
                if rule.get("single_nrx"):
                    sr |= d["n_receivers_seen"].to_numpy(np.float64) >= rule["single_nrx"]
                single_ok = (pm_n < 1) & (d["raw"].to_numpy(np.float64) >= sthr) & sr
            ok &= two | single_ok
        if rule.get("rot"):
            # R16 주소 바뀜 이어짐: 같은 서명의 앞 토큰이 막 사라진 새 토큰 창은 후보에서 뺀다
            rp = d["rot_pred"].to_numpy(bool)
            if rule.get("rot_age_ms") and "rot_age_ms" in d.columns:   # R16 최종 덤프는 5 s 제한이 이미 들어 있음
                # 운영 버퍼(21 s) 안에서 계산할 수 있게 새 토큰 첫 관측 뒤 rot_age_ms 까지만 적용
                rp = rp & (d["rot_age_ms"].to_numpy(np.float64) <= rule["rot_age_ms"])
            ok &= ~rp
        if "fp" in rule:
            # R13 자리 지문 우도: 창 관측의 좌석 지문 적합도 fp ≥ τ (NaN = 근거 없음 → fp_nan 규칙)
            fp = d["fp"].to_numpy(np.float64)
            okfp = fp >= rule["fp"]
            if rule.get("fp_nan", "pass") == "pass":
                okfp |= np.isnan(fp)
            if rule.get("fp_only_one"):
                # 광고 사건이 하나뿐인(근거가 적은) 창에만 적용
                okfp |= d["pm_n"].to_numpy(np.float64) >= 1
            ok &= okfp
        s = s * ok
        thr = max(row["thr"], rule.get("thr_min", 0.0))
        if kind == "full":
            # 방 적응 임계의 통계는 이 규칙과 같은 거르기를 거친 전체(실제) 창 점수로 만든다
            full0, gsf = d, s.copy()
            gk0 = set(d.loc[d["y"] == 1, "src_key"])
        if room and rule.get("room_accept"):
            # R18: 운영 RoomThreshold 와 같은 계산(받아들인 토큰은 그 뒤 이력에서 뺌). 전체 창은 창 끝 순서대로 처리하고,
            # 시행 창은 전체 처리에서 받아들여진 시각(accepted_at)과 실제 안경 토큰 제외를 쓴다.
            from bledetect.oneshot import room_max_before
            hz = room[1]
            cand = np.flatnonzero(s >= thr)
            if len(cand):
                fe = full0["window_end"].to_numpy().astype(np.int64)
                fk = full0["src_key"].to_numpy().astype(str)
                ends = d["window_end"].to_numpy().astype(np.int64)
                srcs = d["src_key"].to_numpy().astype(str)
                s = s.copy()
                if kind == "full":
                    acc = {}
                    for e in np.unique(ends[cand]):
                        idx = cand[ends[cand] == e]
                        keep = []
                        for i in idx:
                            m = room_max_before(fe, fk, gsf, int(e), srcs[i], hz, accepted_at=acc)
                            keep.append(s[i] > min(m, 0.999999))
                        for i, kp in zip(idx, keep):
                            if kp:
                                acc.setdefault(srcs[i], int(e))
                            else:
                                s[i] = 0.0
                    accepted_full = acc
                else:
                    for i in cand:
                        m = room_max_before(fe, fk, gsf, int(ends[i]), srcs[i], hz, exclude=gk0,
                                            accepted_at=accepted_full)
                        if not s[i] > min(m, 0.999999):
                            s[i] = 0.0
            elif kind == "full":
                accepted_full = {}
        elif room:
            k_, hz, mg = room
            cand = np.flatnonzero(s >= thr)
            if len(cand):
                # room_noglass: 오경보 계산에서도 실제 안경 토큰을 방 통계에서 뺀다(안경이 없던 방을 흉내 — 수집 데이터는
                # 안경이 기록 내내 광고해 그 높은 점수가 주변 기기를 막는 인공물이 생긴다, R18)
                excl = gk0 if (kind == "trial" or rule.get("room_noglass")) else set()
                rt = room_threshold(full0, gsf, d["window_end"].to_numpy()[cand], d["src_key"].to_numpy()[cand], k_, hz,
                                    excl)
                s = s.copy()
                s[cand] = np.where(s[cand] > np.minimum(rt + mg, 0.999999), s[cand], 0.0)
        if rule["alert"] == "hybrid":
            # 한 창이 매우 확실하면(≥ thr_hi) 바로, 아니면 2/3
            hi = s >= rule["thr_hi"]
            e1 = alerts(d, np.where(hi, 1.0, 0.0), 0.5, AlertParams(k=1, n=1))
            k2, n2 = rule.get("kn2", (2, 3))
            e2 = alerts(d, s, thr, AlertParams(k=k2, n=n2))
            ev = pd.concat([e1, e2], ignore_index=True)
            first = ev.groupby("src_key")["start_ms"].min() if len(ev) else pd.Series(dtype=float)
            # 사건 수: 같은 토큰 두 규칙 사건은 10 s 안이면 하나로 본다(근사: 토큰별 시작 시각 10 s 묶음)
            if len(ev):
                ev = ev.sort_values(["src_key", "start_ms"])
                newe = (ev["src_key"] != ev["src_key"].shift()) | (ev["start_ms"] - ev.groupby("src_key")["end_ms"].shift().fillna(-1e18) >= 10_000)
                n_events = ev[newe.to_numpy()].groupby("src_key").size()
            else:
                n_events = pd.Series(dtype=float)
        elif rule["alert"] == "kofn":
            k, n = rule["kn"]
            ev = alerts(d, s, thr, AlertParams(k=k, n=n))
            first = ev.groupby("src_key")["start_ms"].min() if len(ev) else pd.Series(dtype=float)
            n_events = ev.groupby("src_key").size() if len(ev) else pd.Series(dtype=float)
        else:
            first = cusum_first(d, s, rule["c"], rule["h"])
            n_events = pd.Series(1, index=first.index)
        if kind == "full":
            gk = set(d.loc[d["y"] == 1, "src_key"])
            out["det"] = int(any(k in first.index for k in gk))
            out["fa"] = int(n_events[[k for k in n_events.index if k not in gk]].sum()) if len(n_events) else 0
        else:
            tri = d.groupby("src_key")["trial_start_ms"].first()
            out["lat"] = ((first.reindex(tri.index).astype(float) - tri.astype(float)) / 1000.0).to_numpy(np.float64)
    return out


def summarize(res: list[dict], pairs: pd.DataFrame) -> dict:
    det = sum(r["det"] for r in res)
    fa = sum(r["fa"] for r in res)
    lat = np.concatenate([r["lat"] for r in res])
    lat = np.where(np.isnan(lat), np.inf, lat)
    o = {"pairs": len(res), "P": det / max(det + fa, 1), "FA_h": fa / pairs["hours"].sum(),
         "det_frac": det / len(res)}
    for D in DS:
        o[f"R5@{D}"] = float(np.mean(lat + D <= 5.0))
    f = lat[np.isfinite(lat)]
    o["lat_p50"] = float(np.median(f)) if len(f) else np.nan
    o["lat_p90"] = float(np.percentile(lat, 90))
    # 쌍별
    pr = [r["det"] / (r["det"] + r["fa"]) if (r["det"] + r["fa"]) else 0.0 for r in res]
    r5 = [float(np.mean(np.where(np.isnan(r["lat"]), np.inf, r["lat"]) + 1.7 <= 5)) for r in res]
    o["P_pair_med"], o["P_pair_min"] = float(np.median(pr)), float(np.min(pr))
    o["R5@1.7_pair_med"], o["R5@1.7_pair_min"] = float(np.median(r5)), float(np.min(r5))
    return o


RULES = {
    "V0_abs_1of1": {"alert": "kofn", "kn": (1, 1)},
    "V1_norssi_1of1": {"alert": "kofn", "kn": (1, 1), "rssi": "none"},
    **{f"V2_rank{r}_1of1": {"alert": "kofn", "kn": (1, 1), "rssi": f"rank{r}"} for r in (0.7, 0.8, 0.9, 0.95)},
    **{f"V3_abs_thr{t}": {"alert": "kofn", "kn": (1, 1), "thr_min": t} for t in (0.9, 0.99, 0.999)},
    **{f"V4_abs_cusum_c{c}_h{h}": {"alert": "cusum", "c": c, "h": h} for c, h in itertools.product((0.0, 2.0, 4.0), (2.0, 5.0, 8.0))},
    "V5_abs_2of3": {"alert": "kofn", "kn": (2, 3)},
}


def a_rssi_lo(train: str) -> float:
    """Calibrated 와 같은 규칙의 A RSSI 하한(0.5 % 분위 − 3 dB, 실제 + 시행 안경 창)."""
    from .pairs import load_feat, load_trials
    t = load_feat(train)
    tr, _ = load_trials(train)
    v = np.concatenate([t.loc[t["y"] == 1, "rssi_max_rx"].to_numpy(np.float64),
                        tr["rssi_max_rx"].to_numpy(np.float64) if len(tr) else np.zeros(0)])
    return float(np.nanquantile(v, 0.005)) - 3.0


RULES.update({f"V6_shift{x}": {"alert": "kofn", "kn": (1, 1), "rssi": f"shift{x}"} for x in (3, 6, 9)})
RULES.update({f"V7_absorrank{r}": {"alert": "kofn", "kn": (1, 1), "rssi": f"absorrank{r}"} for r in (0.9, 0.95)})
RULES.update({f"V8_hybrid{t}": {"alert": "hybrid", "thr_hi": t} for t in (0.99, 0.999)})
RULES.update({f"V9_rank0.9_hybrid{t}": {"alert": "hybrid", "thr_hi": t, "rssi": "rank0.9"} for t in (0.99, 0.999)})
# R9: 비대칭 — 매우 확실하면 즉시, 아니면 연속 2 창(다음 광고까지만 기다림)
RULES.update({f"V10_{r}_hyb22_{t}": {"alert": "hybrid", "thr_hi": t, "kn2": (2, 2), "rssi": r}
              for r in ("abs", "absorrank0.9", "rank0.8") for t in (0.99, 0.999, 0.9999)})
RULES.update({f"V12_noev_{r}_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": r, "thr_min": t, "ev": False}
              for r in ("abs", "absorrank0.9", "absorrank0.8", "rank0.9", "none") for t in (0.5, 0.9, 0.99)})
RULES.update({f"V13_r{r}_m{m}_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": "none", "thr_min": t, "ev": False,
                                         "strong": (r, m)}
              for r in (0.8, 0.9, 0.95) for m in (2, 3, 9) for t in (0.5, 0.9, 0.99)})
RULES.update({f"V14_r{r}_m{m}_abs{int(sa)}_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": "none", "thr_min": t,
                                                     "ev": False, "strong": (r, m), "strong_abs": sa}
              for r in (0.9, 0.93, 0.95) for m in (3, 0.5, 0.75) for sa in (False, True) for t in (0.7, 0.9)})
RULES.update({f"V15_absrank{q}_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": "none", "thr_min": t, "ev": False,
                                         "strong": (0.95, 3), "strong_abs": True, "abs_rank": q}
              for q in (0.6, 0.7, 0.8, 0.85) for t in (0.9, 0.97)})
RULES.update({f"V15_absnrx2_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": "none", "thr_min": t, "ev": False,
                                     "strong": (0.95, 3), "strong_abs": True, "abs_nrx": 2} for t in (0.9, 0.97)})
# R13 자리 지문 우도 거르기 — RSSI 절대 하한 대신(none) 또는 함께(abs / absorrank)
RULES.update({f"V16_{r}_fp{tau}_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": r, "thr_min": t, "fp": tau}
              for r in ("none", "abs", "absorrank0.9") for tau in (-1.5, -2.0, -3.0, -4.5) for t in (0.5, 0.9)})
RULES.update({f"V17_{r}_fp{tau}_noev_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": r, "thr_min": t, "fp": tau, "ev": False}
              for r in ("none", "absorrank0.9") for tau in (-1.5, -2.0, -3.0) for t in (0.5, 0.9)})
RULES.update({"V18_V7_rot": {"alert": "kofn", "kn": (1, 1), "rssi": "absorrank0.9", "rot": True},
              "V18_none_rot": {"alert": "kofn", "kn": (1, 1), "rssi": "none", "rot": True},
              "V18_abs_rot": {"alert": "kofn", "kn": (1, 1), "rssi": "abs", "rot": True},
              "V18_V7_rot_noev": {"alert": "kofn", "kn": (1, 1), "rssi": "absorrank0.9", "rot": True, "ev": False}})
RULES.update({f"V19_{r}_rot_noev_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": r, "rot": True, "ev": False, "thr_min": t}
              for r in ("absorrank0.8", "absorrank0.85", "absorrank0.9", "absorrank0.95", "abs") for t in (0.5, 0.8, 0.9)})
RULES.update({f"V20_rot{a}_noev": {"alert": "kofn", "kn": (1, 1), "rssi": "absorrank0.9", "rot": True, "ev": False,
                                    "rot_age_ms": a} for a in (5000, 10000)})
_V20 = {"alert": "kofn", "kn": (1, 1), "rssi": "absorrank0.9", "rot": True, "ev": False, "rot_age_ms": 5000}
RULES.update({"V21_two": dict(_V20, two_event=True), "V21_two_m.5": dict(_V20, two_event=True, match_min=0.5)})
RULES.update({f"V21_two_single{t}_r{r}": dict(_V20, two_event=True, single=(t, r))
              for t in (0.99, 0.999, 0.9999) for r in (0.9, 0.95, 0.98)})
RULES.update({f"V22_s{t}_r{r}_a{int(a)}_n{n}": dict(_V20, two_event=True, single=(t, r), single_abs=a, single_nrx=n)
              for t in (0.5, 0.9, 0.97) for r in (0.7, 0.8, 0.85) for a in (False, True) for n in (0, 3)})
RULES.update({f"V23_room_k{k}_h{h}_m{m}": dict(_V20, room=(k, h * 1000, m))
              for k in (1, 2, 3) for h in (300, 900) for m in (0.0, 0.002)})
# R17: 방 적응 임계(k=1)로 정밀도 여유가 생겨 재현율을 막던 거르기를 푼다
RULES.update({f"V24_room{h}_{r}_t{t}": dict(_V20, room=(1, h * 1000, 0.0), rssi=r, thr_min=t)
              for h in (120, 300) for r in ("absorrank0.9", "absorrank0.8", "rank0.7", "none") for t in (0.0, 0.9)})
RULES.update({f"V25_room{h}_{r}_rot{int(ro)}": dict(_V20, room=(1, h * 1000, 0.0), rssi=r, rot=ro)
              for h in (30, 60, 120) for r in ("rank0.5", "rank0.6", "rank0.7", "absorrank0.7") for ro in (True, False)})
RULES.update({f"V27_noglass_room{h}_{r}": dict(_V20, room=(1, h * 1000, 0.0), rssi=r, rot=False, room_noglass=True)
              for h in (30, 300) for r in ("rank0.6", "absorrank0.9")})
RULES.update({f"V26_room{h}_{r}": dict(_V20, room=(1, h * 1000, 0.0), rssi=r, rot=False, room_accept=True)
              for h in (30, 60) for r in ("rank0.5", "rank0.6", "rank0.7")})
RULES.update({f"V11_{r}_thr{t}": {"alert": "kofn", "kn": (1, 1), "rssi": r, "thr_min": t}
              for r in ("absorrank0.9", "rank0.8", "none") for t in (0.9, 0.99, 0.999)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--rules", default=",".join(RULES))
    ap.add_argument("--out", default=None)
    ap.add_argument("--scope", choices=["all", "same_date", "cross_date"], default="all")
    a = ap.parse_args()
    root = Path("runs/oneshot") / a.tag
    pairs = pd.read_csv(root / "pairs.csv")
    if a.scope != "all":
        pairs = pairs[pairs["same_date"] == (a.scope == "same_date")].reset_index(drop=True)
    lo = {t: a_rssi_lo(t) for t in pairs["train"].unique()}
    from .pairs import n_rx
    pairs["n_rx"] = pairs["eval"].map(n_rx)
    pairs["rssi_lo"] = pairs["train"].map(lo)
    dumps = {}
    for _, row in pairs.iterrows():
        name = (f"{sid_file(row['train'])[:-8]}__TO__{sid_file(row['eval'])[:-8]}__{row['fset']}_{row['gate']}_"
                f"{row['k']}{row['n']}.parquet")
        dd = pd.read_parquet(root / "dump" / name)
        for side in ("dump_fp", "dump_rot"):
            fpp = root / side / name
            if fpp.exists():
                dd = pd.concat([dd, pd.read_parquet(fpp)], axis=1)
        dumps[(row["train"], row["eval"])] = (dd, row)
    rows = []
    for rn in a.rules.split(","):
        res = [eval_rule(d, r, RULES[rn]) for d, r in dumps.values()]
        rows.append({"rule": rn, **summarize(res, pairs)})
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in rows[-1].items()}, flush=True)
        pd.DataFrame(rows).to_csv(a.out or root / "rules.csv", index=False)   # 규칙마다 저장(중단 대비)


if __name__ == "__main__":
    main()
