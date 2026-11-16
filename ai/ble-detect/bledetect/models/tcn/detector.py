"""인과 TCN 탐지기(model_id `tcn`). docs/CONTRACT.md §6·§8·§10, 설정 configs/models/tcn.yaml.

입력(시점마다 C = F + 3 채널, 기본 F=9 → C=12):
    seq[F](특징기가 TRAIN 척도로 표준화, 관측 없는 칸 0; ±seq_clip 으로 자름)
    ‖ mask(1=관측 있음, 0=실제 비관측) ‖ tsl 표준화값((tsl − μ)/σ, μ·σ 는 TRAIN 에서만) ‖ pad(1=세션 시작 전 칸).
    pad=1 칸과 비관측(mask=0, pad=0) 칸은 pad 채널로 구분된다(둘 다 seq=0, mask=0 이어도 입력이 다르다).
출력: 마지막 시점(창 끝 bin) 로짓 하나 → raw_score = sigmoid(로짓) = 2-클래스 softmax 의 GLASSES 몫.
    보정하지 않았으므로 확률/confidence 가 아니다(score_type = "uncalibrated_softmax").

클래스 불균형: TRAIN 은 공통 표본 추출로 이미 OTHER ≤ 20 × 안경(§4). 그 위에 BCE 의 pos_weight = n_OTHER / n_GLASSES
    (`pos_weight: balanced`)로 두 클래스 손실 합을 같게 만든다. 이 때문에 점수의 기준 비율은 실제 비율(≈1:447)과 다르다 →
    임계값은 VAL 에서만 고른다.
조기 종료: 에폭마다 VAL 조기 종료 집합의 평균 정밀도(AP). VAL 전체(1.38M 창)를 매 에폭 추론하면 느려서, VAL 이
    `early_stop.full_if_le` 보다 크면 안경 창 전부 + 세션별 OTHER 창 `neg_frac` 비율(seed 고정, 세션 층화) 표본을 쓴다.
    최종 임계값·기권 띠는 선택된 모델의 **VAL 전체 예측**으로 고른다.
임계값 기준(VAL 만): 공통 경보 후처리(k-of-n)를 VAL 에 돌려 OTHER 토큰 오경보 사건/h ≤ `fa_budget_per_h` 인 후보 중
    (안경 토큰 경보 탐지율, 안경 창의 경보 활성 비율, 창 F1(기권=놓침)) 사전식 최대. 만족 후보가 없으면 오경보/h 최소.
기권 띠: [sigmoid(logit(thr) − w), thr) 의 점수는 ABSTAIN(경보 투표에서는 비후보, 해제 카운트는 그대로). w 는
    `abstain_band_logit` 후보 중 같은 사전식 기준 + 기권율 ≤ `max_abstain_rate` 로 VAL 에서 고른다(w=0 이면 기권 없음).
"""

from __future__ import annotations

import copy
import io
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn

from bledetect.alert import AlertParams, run_alerts
from bledetect.interface import Detector as Base
from bledetect.interface import WindowBatch, WindowSet
from bledetect.schema import ABSTAIN, GLASSES, OTHER

from .net import TCNNet, param_count

SCORE_TYPE = "uncalibrated_softmax"
DEFAULTS = {
    "seed": 20261114, "kernel_size": 3, "batch_size": 512, "max_epochs": 20, "patience": 3, "weight_decay": 1e-4,
    "pos_weight": "balanced", "seq_clip": 8.0, "param_budget": [5000, 30000], "max_configs": 6,
    "early_stop": {"neg_frac": 0.1, "full_if_le": 200_000, "seed": 20261114},
    "threshold": {"fa_budget_per_h": 1.0, "abstain_band_logit": [0.0, 1.0, 2.0], "max_abstain_rate": 0.02,
                  "n_pos_quantiles": 21, "n_neg_tail": 20},
    "search": [{"channels": 32, "lr": 0.002, "dropout": 0.1}],
    "score_chunk": 65536,
}


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def _logit(p: float) -> float:
    p = min(max(p, 1e-12), 1 - 1e-12)
    return math.log(p / (1 - p))


def average_precision(y: np.ndarray, s: np.ndarray) -> float:
    from sklearn.metrics import average_precision_score
    return float(average_precision_score(y, s)) if 0 < y.sum() < len(y) else float("nan")


class Detector(Base):
    """인과 TCN. fit 은 하이퍼파라미터 후보(≤ max_configs)마다 조기 종료로 학습해 VAL AP 최고를 고른다."""
    model_id = "tcn"
    version = "0.1.0"
    needs_training = True
    uses_label_source = False

    def __init__(self, cfg=None):
        super().__init__(cfg)
        self.p = _merge(DEFAULTS, {k: v for k, v in self.cfg.items() if k != "model_id"})
        self.net: TCNNet | None = None
        self.T: int | None = None
        self.in_ch: int | None = None
        self.arch: dict = {}
        self.norm: dict = {}
        self.threshold: float | None = None
        self.abstain_lo: float | None = None
        self.latency: dict = {}
        self.size_bytes = 0

    # ------------------------------------------------------------ 입력
    def _inputs(self, seq, mask, tsl, pad) -> np.ndarray:
        c = float(self.p["seq_clip"])
        s = np.clip(np.asarray(seq, np.float32), -c, c)
        t = (np.asarray(tsl, np.float32) - self.norm["tsl_mean"]) / self.norm["tsl_std"]
        return np.concatenate([s, np.asarray(mask, np.float32)[..., None], t[..., None],
                               np.asarray(pad, np.float32)[..., None]], axis=2).astype(np.float32)

    def _logits_arrays(self, seq, mask, tsl, pad) -> np.ndarray:
        n = len(seq)
        out = np.empty(n, np.float64)
        ch = int(self.p["score_chunk"])
        self.net.eval()
        with torch.no_grad():
            for a in range(0, n, ch):
                b = min(a + ch, n)
                x = torch.from_numpy(self._inputs(seq[a:b], mask[a:b], tsl[a:b], pad[a:b]))
                out[a:b] = self.net.forward_last(x).double().numpy()
        return out

    @staticmethod
    def _sigmoid(z: np.ndarray) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-np.clip(z, -700.0, 700.0)))  # 오버플로 경고 방지(값 동일)

    def scores_for(self, seq, mask, tsl, pad) -> np.ndarray:
        return self._sigmoid(self._logits_arrays(seq, mask, tsl, pad))

    # ------------------------------------------------------------ 학습
    def _build(self, hp: dict, seed: int) -> TCNNet:
        torch.manual_seed(seed)
        net = TCNNet(self.in_ch, self.T, int(hp["channels"]), int(self.p["kernel_size"]), float(hp["dropout"]))
        lo, hi = self.p["param_budget"]
        n = param_count(net)
        if not lo <= n <= hi:
            raise ValueError(f"파라미터 수 {n} 이 예산 [{lo}, {hi}] 밖입니다 (hp={hp})")
        return net

    def _es_indices(self, val: WindowSet, seed: int) -> tuple[np.ndarray, str]:
        es = self.p["early_stop"]
        y = val.y_binary
        n = len(y)
        if n <= int(es["full_if_le"]):
            return np.arange(n), "VAL 전체"
        rng = np.random.default_rng(int(es.get("seed", seed)))
        sess = val.meta["session_id"].astype(str).to_numpy()
        keep = y == 1
        for s in sorted(set(sess)):
            neg = np.flatnonzero((sess == s) & (y == 0))
            k = int(math.ceil(len(neg) * float(es["neg_frac"])))
            if k:
                keep[rng.choice(neg, size=k, replace=False)] = True
        return np.flatnonzero(keep), f"안경 창 전부 + 세션별 OTHER {es['neg_frac']} 표본(seed {es.get('seed', seed)})"

    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict:
        t_start = time.time()
        seed = int(self.p["seed"])
        res = cfg.get("resources", {})
        torch.set_num_threads(int(res.get("torch_threads", 4)))
        torch.use_deterministic_algorithms(True, warn_only=True)
        device = "cpu"  # GPU 미승인(오케스트레이터) — CPU 고정
        T = int(train.seq.shape[1])
        w = cfg.get("window")
        if w:
            T_cfg = int(round(float(w["window_s"]) / float(w["bin_s"])))
            assert T == T_cfg, f"창 길이 T={T} 이 window_s/bin_s={T_cfg} 와 다릅니다"
        self.T = T
        self.in_ch = int(train.seq.shape[2]) + 3
        search = list(self.p["search"])
        if not 1 <= len(search) <= int(self.p["max_configs"]):
            raise ValueError(f"하이퍼파라미터 후보 수 {len(search)} 는 1..{self.p['max_configs']} 여야 합니다")

        # 정규화: TRAIN 에서만(tsl). seq 는 특징기가 이미 TRAIN 척도로 표준화했다.
        tr_tsl = np.asarray(train.tsl, np.float32)
        self.norm = {"tsl_mean": float(tr_tsl.mean()), "tsl_std": float(max(tr_tsl.std(), 1e-6)),
                     "fitted_on": "train", "seq": f"특징기 TRAIN 표준화 + ±{self.p['seq_clip']} 자르기"}
        Xtr = torch.from_numpy(self._inputs(train.seq, train.mask, train.tsl, train.pad))
        ytr = torch.from_numpy(train.y_binary.astype(np.float32))
        n_pos = int(ytr.sum().item())
        n_neg = int(len(ytr) - n_pos)
        if n_pos == 0:
            raise RuntimeError("TRAIN 에 안경 창이 없습니다")
        pw = (n_neg / n_pos) if self.p["pos_weight"] == "balanced" else float(self.p["pos_weight"])

        es_idx, es_desc = self._es_indices(val, seed)
        yv_es = val.y_binary[es_idx]
        es_arr = [np.asarray(a[es_idx]) for a in (val.seq, val.mask, val.tsl, val.pad)]

        bs = int(self.p["batch_size"])
        results = []
        for ci, hp0 in enumerate(search):
            hp = {"channels": 32, "lr": 0.002, "dropout": 0.1, **hp0}
            t_cfg = time.time()
            self.net = self._build(hp, seed)
            self.arch = {"channels": int(hp["channels"]), "dropout": float(hp["dropout"]),
                         "kernel_size": int(self.p["kernel_size"])}
            opt = torch.optim.AdamW(self.net.parameters(), lr=float(hp["lr"]), weight_decay=float(self.p["weight_decay"]))
            lossf = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(pw, dtype=torch.float32))
            g = torch.Generator().manual_seed(seed)
            best = {"ap": -1.0, "epoch": 0, "state": None}
            hist, bad = [], 0
            for ep in range(1, int(self.p["max_epochs"]) + 1):
                self.net.train()
                perm = torch.randperm(len(Xtr), generator=g)
                tot = 0.0
                for a in range(0, len(perm), bs):
                    idx = perm[a:a + bs]
                    opt.zero_grad()
                    loss = lossf(self.net.forward_last(Xtr[idx]), ytr[idx])
                    loss.backward()
                    opt.step()
                    tot += float(loss.item()) * len(idx)
                ap = average_precision(yv_es, self._logits_arrays(*es_arr))
                hist.append({"epoch": ep, "train_loss": round(tot / len(Xtr), 6), "val_es_ap": ap})
                print(f"[tcn] cfg{ci} {hp} ep{ep} loss {tot / len(Xtr):.4f} val_es_ap {ap:.4f}", flush=True)
                if ap > best["ap"]:
                    best = {"ap": ap, "epoch": ep, "state": copy.deepcopy(self.net.state_dict())}
                    bad = 0
                else:
                    bad += 1
                    if bad >= int(self.p["patience"]):
                        break
            results.append({"config_index": ci, "hp": hp, "param_count": param_count(self.net),
                            "best_epoch": best["epoch"], "best_val_es_ap": best["ap"], "epochs_run": len(hist),
                            "wall_s": round(time.time() - t_cfg, 1), "history": hist, "_state": best["state"]})

        # 후보 선택: VAL 조기 종료 집합 AP 최고(같으면 파라미터 적은 쪽)
        sel = max(results, key=lambda r: (r["best_val_es_ap"], -r["param_count"]))
        hp = sel["hp"]
        self.net = self._build(hp, seed)
        self.net.load_state_dict(sel["_state"])
        self.net.eval()
        self.arch = {"channels": int(hp["channels"]), "dropout": float(hp["dropout"]),
                     "kernel_size": int(self.p["kernel_size"])}

        # VAL 전체 예측 → 임계값·기권 띠
        t_thr = time.time()
        sv = self.scores_for(val.seq, val.mask, val.tsl, val.pad)
        self._fit_cfg = cfg   # 통합: 경보 설정·세션 기간은 실행기가 넘긴 cfg 에서
        thr_rep = self._choose_threshold(sv, val)
        thr_rep["wall_s"] = round(time.time() - t_thr, 1)
        self.latency = self._measure_latency(val)
        self.size_bytes = len(self._state_bytes())
        for r in results:
            r.pop("_state", None)
        return {
            "budget": {"wall_s": round(time.time() - t_start, 1), "n_configs": len(results),
                       "max_configs": int(self.p["max_configs"]), "max_epochs": int(self.p["max_epochs"]),
                       "patience": int(self.p["patience"]), "batch_size": bs,
                       "epochs_total": int(sum(r["epochs_run"] for r in results)),
                       "torch_threads": torch.get_num_threads(), "device": device,
                       "early_stopping": {"metric": "average_precision", "set": es_desc, "n": int(len(es_idx)),
                                          "n_pos": int(yv_es.sum())}},
            "seed": seed,
            "params": {**hp, "kernel_size": int(self.p["kernel_size"]), "weight_decay": self.p["weight_decay"],
                       "optimizer": "AdamW", "pos_weight": pw, "pos_weight_rule": self.p["pos_weight"]},
            "param_count": param_count(self.net),
            "architecture": self.describe_arch(),
            "imbalance": {"train_pos": n_pos, "train_neg": n_neg, "train_sampling": "공통 neg_pos_ratio 표본(§4)",
                          "loss": f"BCEWithLogits pos_weight={pw:.3f}"},
            "normalization": self.norm,
            "search": results,
            "selected_config_index": sel["config_index"],
            "selection_rule": "VAL 조기 종료 집합 AP 최고(동률이면 파라미터 적은 쪽)",
            "chosen_threshold": thr_rep,
            "latency": self.latency,
            "score_type": SCORE_TYPE,
        }

    # ------------------------------------------------------------ 임계값
    def _choose_threshold(self, s: np.ndarray, val: WindowSet) -> dict:
        tp_ = self.p["threshold"]
        y = val.y["y_class"].to_numpy()
        yb = (y == GLASSES)
        meta = val.meta
        hours, hours_src = self._val_hours(val)
        ap = self._alert_params(val)
        cand = set(np.quantile(s[yb], np.linspace(0, 1, int(tp_["n_pos_quantiles"]))).tolist()) if yb.any() else set()
        cand |= set(np.quantile(s[~yb], 1 - np.logspace(-6, -1, int(tp_["n_neg_tail"]))).tolist())
        cand = sorted(c for c in cand if 0 < c < 1 or c == 1.0)
        sess = meta["session_id"].astype(str).to_numpy()
        src = meta["src_key"].astype(str).to_numpy()
        ends = meta["window_end"].to_numpy()
        tok_codes = pd.factorize(pd.Series(sess) + "\x00" + pd.Series(src))[0]
        gl_tok = np.unique(tok_codes[yb])
        n_gl_tok = len(gl_tok)

        def score(thr: float, w: float) -> dict:
            lo = self._sigmoid(_logit(thr) - w) if w > 0 else thr
            pred = np.where(s >= thr, GLASSES, np.where(s >= lo, ABSTAIN, OTHER))
            c = pred == GLASSES
            cnt = np.bincount(tok_codes, weights=c, minlength=tok_codes.max() + 1)
            sub = cnt[tok_codes] >= ap.k
            df = pd.DataFrame({"session_id": sess[sub], "src_key": src[sub], "window_end": ends[sub], "pc": pred[sub]})
            act_sub, ev = run_alerts(df, ap, pred_col="pc")
            active = np.zeros(len(s), bool)
            active[np.flatnonzero(sub)] = act_sub
            ycls = pd.Series(y[sub]).groupby([sess[sub], src[sub]]).first() if sub.any() else pd.Series(dtype=object)
            ev_y = [ycls.get((a, b)) for a, b in zip(ev["session_id"], ev["src_key"])] if len(ev) else []
            nfa = int(sum(v == OTHER for v in ev_y))
            det = len({(a, b) for (a, b), v in zip(zip(ev["session_id"], ev["src_key"]), ev_y) if v == GLASSES})
            tp = int((c & yb).sum()); fp = int((c & ~yb).sum()); fn = int((~c & yb).sum())
            f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
            return {"threshold": float(thr), "band_logit": float(w), "abstain_lo": float(lo),
                    "fa_events": nfa, "fa_per_h": nfa / hours if hours else float("nan"),
                    "glasses_token_detection": det / n_gl_tok if n_gl_tok else float("nan"),
                    "glasses_alert_active_frac": float(active[yb].mean()) if yb.any() else float("nan"),
                    "window_f1_abstain_as_miss": f1, "window_precision": tp / (tp + fp) if tp + fp else float("nan"),
                    "window_recall": tp / (tp + fn) if tp + fn else float("nan"),
                    "abstain_rate": float((pred == ABSTAIN).mean())}

        budget = float(tp_["fa_budget_per_h"])

        def key(r):
            return (r["glasses_token_detection"], r["glasses_alert_active_frac"], r["window_f1_abstain_as_miss"])

        def pick(rows):
            ok = [r for r in rows if r["fa_per_h"] <= budget]
            if ok:
                return max(ok, key=key), True
            return min(rows, key=lambda r: (r["fa_per_h"], tuple(-v for v in key(r)))), False

        rows0 = [score(t, 0.0) for t in cand]
        best0, feasible = pick(rows0)
        rows_b = [best0] + [score(best0["threshold"], float(w)) for w in tp_["abstain_band_logit"] if float(w) > 0]
        rows_b = [r for r in rows_b if r["abstain_rate"] <= float(tp_["max_abstain_rate"])] or [best0]
        best, feasible_b = pick(rows_b)
        if not feasible_b:
            best = best0
        self.threshold = float(best["threshold"])
        self.abstain_lo = float(best["abstain_lo"]) if best["band_logit"] > 0 else None
        return {"value": self.threshold, "abstain_band": [self.abstain_lo, self.threshold] if self.abstain_lo else None,
                "band_logit": best["band_logit"], "feasible_under_budget": bool(feasible),
                "criterion": (f"VAL 전체 예측 + 공통 경보 후처리(k={ap.k}/n={ap.n}). OTHER 토큰 오경보/h ≤ {budget} 인 후보 중 "
                              "(안경 토큰 경보 탐지율, 안경 창 경보 활성 비율, 창 F1(기권=놓침)) 사전식 최대; 없으면 오경보/h 최소. "
                              f"기권 띠 w∈{tp_['abstain_band_logit']}(로짓) 는 같은 기준 + 기권율 ≤ {tp_['max_abstain_rate']}."),
                "val_hours": hours, "val_hours_source": hours_src, "val_at_choice": best,
                "n_candidates": len(rows0), "band_rows": rows_b,
                "sweep_w0": [{k: r[k] for k in ("threshold", "fa_per_h", "glasses_token_detection",
                                                 "glasses_alert_active_frac", "window_f1_abstain_as_miss")} for r in rows0]}

    def _alert_params(self, val: WindowSet) -> AlertParams:
        c = getattr(self, "_fit_cfg", None) or {}
        if "alert" in c and "window" in c:
            return AlertParams.from_cfg(c["alert"], c["window"]["hop_s"])
        try:
            from bledetect.config import load_config
            c = load_config()
            return AlertParams.from_cfg(c["alert"], c["window"]["hop_s"])
        except Exception:  # noqa: BLE001
            return AlertParams()

    def _val_hours(self, val: WindowSet) -> tuple[float, str]:
        sids = val.meta["session_id"].astype(str).unique()
        sh = (getattr(self, "_fit_cfg", None) or {}).get("session_hours")
        if sh and all(s in sh for s in sids):
            return float(sum(sh[s] for s in sids)), "fit cfg session_hours (sessions.parquet duration_ms)"
        try:
            p = Path(val.info["featurizer"]).parents[2] / "labels" / "sessions.parquet"
            sess = pd.read_parquet(p).set_index("session_id")
            return float(sum(float(sess.loc[s, "duration_ms"]) for s in sids) / 3.6e6), "sessions.parquet duration_ms"
        except Exception:  # noqa: BLE001
            mx = val.meta.groupby("session_id")["window_end"].max()
            return float(mx.sum() / 3.6e6), "세션별 최대 window_end(근사)"

    # ------------------------------------------------------------ 예측
    def predict(self, batch: WindowBatch):
        if self.net is None or self.threshold is None:
            raise RuntimeError("tcn: 학습(fit) 또는 load 가 필요합니다")
        if batch.seq.shape[1] != self.T:
            raise ValueError(f"입력 T={batch.seq.shape[1]} ≠ 학습 T={self.T}")
        t = time.perf_counter()
        s = self.scores_for(batch.seq, batch.mask, batch.tsl, batch.pad)
        ab = (s >= self.abstain_lo) & (s < self.threshold) if self.abstain_lo is not None else None
        ms = (time.perf_counter() - t) * 1000
        return self.make_predictions(batch, s, self.threshold, SCORE_TYPE, ms, abstain=ab)

    def _measure_latency(self, ws: WindowSet, reps_single: int = 200, reps_batch: int = 20, bsz: int = 4096) -> dict:
        b1 = ws.as_batch().slice(0, 1)
        bb = ws.as_batch().slice(0, min(bsz, len(ws)))
        self.predict(b1)
        one = []
        for _ in range(reps_single):
            t = time.perf_counter(); self.predict(b1); one.append((time.perf_counter() - t) * 1000)
        many = []
        for _ in range(reps_batch):
            t = time.perf_counter(); self.predict(bb); many.append((time.perf_counter() - t) * 1000)
        q = lambda x, p: round(float(np.quantile(x, p)), 4)  # noqa: E731
        return {"single_window_ms": {"p50": q(one, .5), "p95": q(one, .95), "reps": reps_single},
                "batch_ms": {"size": len(bb), "p50": q(many, .5), "p95": q(many, .95), "reps": reps_batch,
                             "per_window_p50": round(q(many, .5) / max(len(bb), 1), 6)},
                "note": "predict() 전체(입력 조립 + 순전파 + Prediction 생성), CPU, torch_threads=" + str(torch.get_num_threads())}

    # ------------------------------------------------------------ 저장·설명
    def _state_bytes(self) -> bytes:
        buf = io.BytesIO()
        torch.save(self.net.state_dict(), buf)
        return buf.getvalue()

    def describe_arch(self) -> dict:
        if self.net is None:
            return {}
        return {"type": "causal TCN (왼쪽 덧대기만, 팽창 잔차 블록 × 2 conv)", "T": self.T, "in_channels": self.in_ch,
                "input": "seq[F] ‖ mask ‖ tsl(TRAIN 표준화) ‖ pad", "kernel_size": self.net.kernel_size,
                "dilations": list(self.net.dilations), "receptive_field": self.net.rf,
                "receptive_field_formula": "1 + 2·(k−1)·Σd",
                "receptive_field_excess": self.net.rf - self.T,
                "excess_note": "RF > T 인 초과 위치는 창 시작 이전이라 합성곱의 0 덧대기만 본다", **self.arch,
                "output": "마지막 시점 로짓 → sigmoid"}

    def save(self, path: Path) -> None:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        (path / "net.pt").write_bytes(self._state_bytes())
        self.size_bytes = (path / "net.pt").stat().st_size
        (path / "detector.json").write_text(json.dumps({
            "model_id": self.model_id, "version": self.version, "cfg": self.cfg, "T": self.T, "in_ch": self.in_ch,
            "arch": self.arch, "norm": self.norm, "threshold": self.threshold, "abstain_lo": self.abstain_lo,
            "latency": self.latency, "size_bytes": self.size_bytes}, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        path = Path(path)
        d = json.loads((path / "detector.json").read_text(encoding="utf-8"))
        obj = cls(d["cfg"])
        obj.model_id = d.get("model_id", cls.model_id)
        obj.T, obj.in_ch, obj.arch, obj.norm = d["T"], d["in_ch"], d["arch"], d["norm"]
        obj.threshold, obj.abstain_lo, obj.latency = d["threshold"], d["abstain_lo"], d.get("latency", {})
        obj.net = TCNNet(obj.in_ch, obj.T, obj.arch["channels"], obj.arch["kernel_size"], obj.arch["dropout"])
        obj.net.load_state_dict(torch.load(path / "net.pt", map_location="cpu", weights_only=True))
        obj.net.eval()
        obj.size_bytes = (path / "net.pt").stat().st_size
        return obj

    def describe(self) -> dict:
        return {"model_id": self.model_id, "version": self.version,
                "param_count": param_count(self.net) if self.net is not None else 0,
                "model_size_bytes": int(self.size_bytes or (len(self._state_bytes()) if self.net is not None else 0)),
                "score_type": SCORE_TYPE, "uses_label_source": self.uses_label_source,
                "receptive_field": self.net.rf if self.net is not None else None,
                "kernel_size": self.net.kernel_size if self.net is not None else None,
                "dilations": list(self.net.dilations) if self.net is not None else None,
                "T": self.T, "threshold": self.threshold, "abstain_band": [self.abstain_lo, self.threshold]
                if self.abstain_lo is not None else None, "latency": self.latency}
