"""GRU 탐지기(단방향 소형 GRU, 인과). docs/CONTRACT.md §8, 모델 담당자 안내.

- 입력: WindowBatch.seq/mask/tsl/pad 만 사용(tabular·raw_obs·name_pattern_id 미사용 → uses_label_source=False).
- 출력: raw_score = 2-클래스 softmax 의 GLASSES 몫(보정 전, score_type="uncalibrated_softmax").
- 불균형: 클래스 가중 교차 엔트로피(balanced: w_c = N / (2·N_c), TRAIN 표본 기준).
- 탐색: 설정 `search` 의 조합(≤ 6)마다 ≤ max_epochs 에폭, val 조기 종료(patience). 조기 종료·조합 선택은
  결정적 val 부분표본(안경 창 전부 + 세션별 같은 비율로 뽑은 OTHER 창)의 평균 정밀도(AP)로 한다.
- 임계값·기권 구간: 고른 모델의 **val 전체** 예측으로만 정한다(test 미사용).
  임계값 = val 창 GLASSES F1 최대 점수. 기권 = [abstain_lo, threshold) — 임계값 바로 아래 칸으로
  val 창의 `abstain_val_frac` 이하가 들어가도록 잡는다(경계 근처 불확실 구간).
"""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn

from bledetect.interface import Detector as Base
from bledetect.interface import WindowBatch, WindowSet

from .net import GRUNet, build_inputs, fit_norm_stats, param_count

SCORE_TYPE = "uncalibrated_softmax"

DEFAULTS = {
    "seed": 20261114,
    "hidden": 64,
    "num_layers": 1,
    "dropout": 0.1,
    "lr": 1e-3,
    "weight_decay": 1e-4,
    "batch_size": 512,
    "max_epochs": 20,
    "patience": 3,
    "grad_clip": 1.0,
    "class_weight": "balanced",       # balanced | none
    "search": None,                   # [{hidden, lr, ...}, ...] ≤ 6. None 이면 위 값 1개
    "max_configs": 6,
    "val_es_neg_max": 300000,         # 조기 종료용 val 부분표본의 OTHER 창 상한(안경 창은 전부)
    "abstain_val_frac": 0.005,        # 기권 구간에 들어갈 val 창 비율 상한(0 이면 기권 없음)
    "infer_batch": 16384,
    "min_params": 5000,
    "max_params": 30000,
}


def average_precision(y: np.ndarray, s: np.ndarray) -> float:
    """평균 정밀도(양성마다 그 순위까지의 정밀도 평균, 점수 내림차순). 양성이 없으면 nan."""
    y = np.asarray(y).astype(bool)
    if y.sum() == 0:
        return float("nan")
    o = np.argsort(-s, kind="stable")
    yt = y[o]
    tp = np.cumsum(yt)
    prec = tp / np.arange(1, len(yt) + 1)
    return float(prec[yt].mean())


def choose_threshold(y: np.ndarray, s: np.ndarray, abstain_frac: float) -> dict:
    """val 전체 창으로 F1 최대 임계값과 그 아래 기권 구간을 고른다(예측: s ≥ thr → GLASSES)."""
    y = np.asarray(y).astype(bool)
    s = np.asarray(s, np.float64)
    n, P = len(y), int(y.sum())
    if P == 0 or n == 0:
        return {"threshold": 0.5, "abstain_lo": None, "criterion": "fallback_0.5 (val 양성 없음)"}
    o = np.argsort(-s, kind="stable")
    ss, yy = s[o], y[o]
    tp = np.cumsum(yy)
    fp = np.cumsum(~yy)
    last = np.r_[ss[1:] != ss[:-1], True]          # 동점 묶음의 마지막 위치에서만 자를 수 있다
    idx = np.flatnonzero(last)
    f1 = 2 * tp[idx] / (2 * tp[idx] + fp[idx] + (P - tp[idx]))
    k = idx[int(np.argmax(f1))]
    thr = float(ss[k])
    best = {"f1": float(f1.max()), "precision": float(tp[k] / (k + 1)), "recall": float(tp[k] / P),
            "n_pred_glasses": int(k + 1)}
    lo = None
    band = {"n": 0, "glasses": 0, "other": 0}
    m = int(np.floor(abstain_frac * n))
    if m > 0 and k + 1 < n:
        j = min(k + m, n - 1)                       # 임계값 아래 m 개
        cand = ss[j]
        if j + 1 < n and ss[j + 1] == cand:         # 동점이 상한을 넘기면 한 칸 위 값으로
            above = ss[k + 1:j + 1]
            higher = above[above > cand]
            cand = float(higher.min()) if len(higher) else None
        if cand is not None and cand < thr:
            lo = float(cand)
            inb = (s >= lo) & (s < thr)
            band = {"n": int(inb.sum()), "glasses": int((inb & y).sum()), "other": int((inb & ~y).sum())}
    return {"threshold": thr, "abstain_lo": lo, "val_at_threshold": best, "val_abstain_band": band,
            "criterion": "val 전체 창 GLASSES F1 최대(s ≥ thr). 기권 = [abstain_lo, thr), val 창의 "
                         f"≤ {abstain_frac} 비율이 들어가도록 임계값 바로 아래에서 잡음"}


def stratified_val_subsample(y: np.ndarray, sessions: np.ndarray, neg_max: int, seed: int) -> np.ndarray:
    """조기 종료용 결정적 val 부분표본: 양성 전부 + 세션별 같은 비율로 무작위(seed) 음성. 정렬된 인덱스."""
    y = np.asarray(y).astype(bool)
    neg = np.flatnonzero(~y)
    if len(neg) <= neg_max:
        return np.arange(len(y))
    frac = neg_max / len(neg)
    rng = np.random.default_rng(seed)
    keep = [np.flatnonzero(y)]
    sess_neg = sessions[neg]
    for sid in sorted(set(sess_neg.tolist())):
        ids = neg[sess_neg == sid]
        k = int(round(frac * len(ids)))
        if k:
            keep.append(rng.choice(ids, size=k, replace=False))
    return np.sort(np.concatenate(keep))


def _softmax_glasses(logits: torch.Tensor) -> np.ndarray:
    d = (logits[:, 1] - logits[:, 0]).double().numpy()
    return 1.0 / (1.0 + np.exp(-d))


class Detector(Base):
    """단방향 소형 GRU 탐지기. raw_score = 보정 전 softmax(GLASSES)."""
    model_id = "gru"
    version = "0.1.0"
    needs_training = True
    uses_label_source = False

    def __init__(self, cfg: dict | None = None):
        super().__init__(cfg)
        self.p = {**DEFAULTS, **{k: v for k, v in self.cfg.items() if k in DEFAULTS}}
        self.net: GRUNet | None = None
        self.arch: dict | None = None
        self.stats: dict | None = None
        self.threshold: float | None = None
        self.abstain_lo: float | None = None
        self.latency: dict = {}

    # ---------- 내부 도우미 ----------
    def _make_net(self, n_in: int, hidden: int, num_layers: int, dropout: float) -> GRUNet:
        return GRUNet(n_in, hidden, num_layers, dropout)

    def _inputs(self, b) -> np.ndarray:
        return build_inputs(b.seq, b.mask, b.tsl, b.pad, self.stats)

    @torch.no_grad()
    def _scores_arrays(self, seq, mask, tsl, pad) -> np.ndarray:
        self.net.eval()
        out = []
        bs = int(self.p["infer_batch"])
        for a in range(0, len(seq), bs):
            x = torch.from_numpy(build_inputs(seq[a:a + bs], mask[a:a + bs], tsl[a:a + bs], pad[a:a + bs], self.stats))
            out.append(_softmax_glasses(self.net(x)))
        return np.concatenate(out) if out else np.zeros(0)

    def scores(self, batch: WindowBatch) -> np.ndarray:
        """raw_score 배열(보정 전 softmax GLASSES 몫)."""
        return self._scores_arrays(batch.seq, batch.mask, batch.tsl, batch.pad)

    def _train_one(self, hp: dict, X: torch.Tensor, Y: torch.Tensor, Xv: torch.Tensor, Yv: np.ndarray,
                   class_w: torch.Tensor, seed: int, ckpt: Path, log: list) -> dict:
        torch.manual_seed(seed)
        net = self._make_net(X.shape[2], int(hp["hidden"]), int(hp.get("num_layers", 1)), float(hp["dropout"]))
        pc = param_count(net)
        if not (self.p["min_params"] <= pc <= self.p["max_params"]):
            raise ValueError(f"파라미터 수 {pc} 가 예산 [{self.p['min_params']}, {self.p['max_params']}] 밖입니다: {hp}")
        opt = torch.optim.AdamW(net.parameters(), lr=float(hp["lr"]), weight_decay=float(hp["weight_decay"]))
        lossf = nn.CrossEntropyLoss(weight=class_w)
        gen = torch.Generator().manual_seed(seed)
        bs = int(self.p["batch_size"])
        best, best_ep, bad, t0 = -np.inf, -1, 0, time.time()
        epochs = []
        for ep in range(int(self.p["max_epochs"])):
            te = time.time()
            net.train()
            perm = torch.randperm(len(X), generator=gen)
            tot = 0.0
            for a in range(0, len(X), bs):
                i = perm[a:a + bs]
                opt.zero_grad(set_to_none=True)
                loss = lossf(net(X[i]), Y[i])
                loss.backward()
                if self.p["grad_clip"]:
                    nn.utils.clip_grad_norm_(net.parameters(), float(self.p["grad_clip"]))
                opt.step()
                tot += float(loss.detach()) * len(i)
            net.eval()
            with torch.no_grad():
                lv = torch.cat([net(Xv[a:a + 16384]) for a in range(0, len(Xv), 16384)])
                vloss = float(lossf(lv, torch.from_numpy(Yv.astype(np.int64))))
            ap = average_precision(Yv, _softmax_glasses(lv))
            ap_cmp = -vloss if np.isnan(ap) else ap
            row = {"config": hp, "epoch": ep + 1, "train_loss": tot / len(X), "val_es_loss": vloss, "val_es_ap": ap,
                   "epoch_s": round(time.time() - te, 2)}
            epochs.append(row)
            log.append(row)
            print(f"[gru] {hp} ep{ep + 1} train {row['train_loss']:.4f} val_loss {vloss:.4f} val_AP {ap:.4f} "
                  f"({row['epoch_s']} s)", flush=True)
            if ap_cmp > best:
                best, best_ep, bad = ap_cmp, ep + 1, 0
                torch.save(net.state_dict(), ckpt)
            else:
                bad += 1
                if bad >= int(self.p["patience"]):
                    break
        net.load_state_dict(torch.load(ckpt, weights_only=True))
        return {"net": net, "param_count": pc, "best_epoch": best_ep, "epochs_run": len(epochs),
                "best_val_es_metric": float(best), "wall_s": round(time.time() - t0, 1), "checkpoint": str(ckpt)}

    # ---------- 계약 메서드 ----------
    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict:
        t_all = time.time()
        p = self.p
        seed = int(p["seed"])
        torch.manual_seed(seed)
        np.random.seed(seed)
        run_dir = Path(run_dir)
        ck_dir = run_dir / "checkpoints"
        ck_dir.mkdir(parents=True, exist_ok=True)
        # 정규화 통계: TRAIN 만
        self.stats = fit_norm_stats(train.seq, train.mask, train.tsl, train.pad)
        X = torch.from_numpy(build_inputs(train.seq, train.mask, train.tsl, train.pad, self.stats))
        ytr = train.y_binary.astype(np.int64)
        Y = torch.from_numpy(ytr)
        n_pos, n_neg = int(ytr.sum()), int(len(ytr) - ytr.sum())
        if p["class_weight"] == "balanced" and n_pos and n_neg:
            w = [len(ytr) / (2 * n_neg), len(ytr) / (2 * n_pos)]
        else:
            w = [1.0, 1.0]
        class_w = torch.tensor(w, dtype=torch.float32)
        # 조기 종료용 val 부분표본
        yv = val.y_binary.astype(np.int64)
        sub = stratified_val_subsample(yv, val.meta["session_id"].to_numpy(), int(p["val_es_neg_max"]), seed)
        Xv = torch.from_numpy(build_inputs(val.seq[sub], val.mask[sub], val.tsl[sub], val.pad[sub], self.stats))
        Yv = yv[sub]
        # 탐색 조합
        base_hp = {k: p[k] for k in ("hidden", "num_layers", "dropout", "lr", "weight_decay")}
        grid = [{**base_hp, **g} for g in (p["search"] or [{}])]
        if len(grid) > int(p["max_configs"]):
            raise ValueError(f"탐색 조합 {len(grid)} > max_configs {p['max_configs']}")
        log, results = [], []
        for ci, hp in enumerate(grid):
            r = self._train_one(hp, X, Y, Xv, Yv, class_w, seed, ck_dir / f"config{ci}_best.pt", log)
            results.append({**{k: v for k, v in r.items() if k != "net"}, "config": hp, "config_index": ci})
            r["config_index"] = ci
            if ci == 0 or r["best_val_es_metric"] > best_r["best_val_es_metric"]:
                best_r = r
        (run_dir / "fit_log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1, default=float),
                                              encoding="utf-8")
        self.net = best_r["net"]
        hp = grid[best_r["config_index"]]
        self.arch = {"n_in": int(X.shape[2]), "hidden": int(hp["hidden"]), "num_layers": int(hp.get("num_layers", 1)),
                     "dropout": float(hp["dropout"])}
        torch.save(self.net.state_dict(), ck_dir / "best.pt")
        del X, Y, Xv
        # 임계값·기권: val 전체
        t_v = time.time()
        sv = self._scores_arrays(val.seq, val.mask, val.tsl, val.pad)
        val_full_s = time.time() - t_v
        thr = choose_threshold(yv, sv, float(p["abstain_val_frac"]))
        self.threshold, self.abstain_lo = thr["threshold"], thr["abstain_lo"]
        self.latency = self.measure_latency(val)
        return {
            "budget": {"wall_s": round(time.time() - t_all, 1), "n_configs_tried": len(grid),
                       "epochs_per_config": [r["epochs_run"] for r in results],
                       "epochs_total": int(sum(r["epochs_run"] for r in results)),
                       "max_epochs": int(p["max_epochs"]), "patience": int(p["patience"]),
                       "batch_size": int(p["batch_size"]), "torch_threads": torch.get_num_threads(), "device": "cpu",
                       "val_full_predict_s": round(val_full_s, 1)},
            "seed": seed,
            "params": {**self.arch, "lr": hp["lr"], "weight_decay": hp["weight_decay"], "optimizer": "AdamW",
                       "grad_clip": p["grad_clip"], "class_weight": p["class_weight"], "class_weights": w,
                       "train_pos": n_pos, "train_neg": n_neg, "input_channels": list(train.seq_features) +
                       ["mask", "tsl_norm", "pad"]},
            "param_count": best_r["param_count"],
            "configs": results,
            "selected_config_index": best_r["config_index"],
            "early_stopping": {"metric": "val 부분표본 평균 정밀도(AP), 높을수록 좋음",
                               "val_subsample": {"n": int(len(sub)), "pos": int(Yv.sum()), "neg": int(len(sub) - Yv.sum()),
                                                 "neg_max": int(p["val_es_neg_max"]), "seed": seed,
                                                 "method": "안경 창 전부 + 세션별 같은 비율 무작위 OTHER(결정적)"}},
            "chosen_threshold": thr,
            "norm_stats": {"fitted_on": "train", **{k: self.stats[k] for k in ("n_obs_cells", "n_nonpad_cells")}},
            "latency_ms": self.latency,
            "checkpoint": str(ck_dir / "best.pt"),
            "fit_log": str(run_dir / "fit_log.json"),
        }

    def predict(self, batch: WindowBatch):
        t = time.perf_counter()
        s = self.scores(batch)
        ab = None
        if self.abstain_lo is not None and self.threshold is not None:
            ab = (s >= self.abstain_lo) & (s < self.threshold)
        ms = (time.perf_counter() - t) * 1000
        return self.make_predictions(batch, s, self.threshold, SCORE_TYPE, ms, abstain=ab)

    def measure_latency(self, ws: WindowSet, n_single: int = 200, batch: int = 4096, n_batch: int = 10) -> dict:
        """predict() 지연(ms): 창 1개 반복, 배치(batch) 반복. CPU·torch 스레드 설정 그대로."""
        n = len(ws)
        if n == 0:
            return {}
        rng = np.random.default_rng(0)
        single = []
        for i in rng.integers(0, n, min(n_single, n)):
            b = ws.as_batch().slice(int(i), int(i) + 1)
            t = time.perf_counter()
            self.predict(b)
            single.append((time.perf_counter() - t) * 1000)
        bt = []
        bsz = min(batch, n)
        for _ in range(n_batch):
            a = int(rng.integers(0, max(n - bsz, 0) + 1))
            b = ws.as_batch().slice(a, a + bsz)
            t = time.perf_counter()
            self.predict(b)
            bt.append((time.perf_counter() - t) * 1000)
        q = lambda v, x: float(np.quantile(v, x))  # noqa: E731
        return {"single_window": {"p50": q(single, .5), "p95": q(single, .95), "n": len(single)},
                "batch": {"size": bsz, "p50": q(bt, .5), "p95": q(bt, .95), "per_window_p50": q(bt, .5) / bsz,
                          "n": len(bt)},
                "threads": torch.get_num_threads(), "note": "predict() 전체(입력 구성+추론+Prediction 생성)"}

    def save(self, path: Path) -> None:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        torch.save(self.net.state_dict(), path / "weights.pt")
        meta = {"model_id": self.model_id, "version": self.version, "cfg": self.cfg, "arch": self.arch,
                "stats": self.stats, "threshold": self.threshold, "abstain_lo": self.abstain_lo,
                "latency": self.latency, "score_type": SCORE_TYPE}
        (path / "detector.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        path = Path(path)
        d = json.loads((path / "detector.json").read_text(encoding="utf-8"))
        obj = cls(d["cfg"])
        obj.model_id = d.get("model_id", cls.model_id)
        obj.arch, obj.stats = d["arch"], d["stats"]
        obj.threshold, obj.abstain_lo = d["threshold"], d["abstain_lo"]
        obj.latency = d.get("latency", {})
        obj.net = GRUNet(obj.arch["n_in"], obj.arch["hidden"], obj.arch["num_layers"], obj.arch["dropout"])
        obj.net.load_state_dict(torch.load(path / "weights.pt", weights_only=True))
        obj.net.eval()
        return obj

    def describe(self) -> dict:
        size = 0
        pc = 0
        if self.net is not None:
            buf = io.BytesIO()
            torch.save(self.net.state_dict(), buf)
            size = buf.getbuffer().nbytes
            pc = param_count(self.net)
        return {"model_id": self.model_id, "version": self.version, "param_count": pc, "model_size_bytes": size,
                "score_type": SCORE_TYPE, "uses_label_source": self.uses_label_source, "arch": self.arch,
                "threshold": self.threshold, "abstain_lo": self.abstain_lo, "latency_ms": self.latency,
                "causal": "단방향 GRU, 마지막 칸 은닉 상태만 사용"}
