"""LightGBM 이진 분류 탐지기(GLASSES-X01ULTRA vs OTHER). docs/CONTRACT.md §6·§8·§10, 모델 담당자 안내.

입력: `WindowBatch.tabular`(공통 특징기 기본 집합 — name_pattern_id·src_key·receiver_id·RSSI 없음).
- 금지 특징: fit 시 `schema.check_feature_names` 로 검사해 하나라도 걸리면 ValueError(학습 거부).
- 범주형(`cat_*`): 특징기가 만든 pandas Categorical(어휘 = TRAIN, 어휘 밖 `__UNK__`, 결측 `__NA__` 이 명시 범주) →
  LightGBM 의 범주 분할로 쓴다. 학습 때의 범주 목록을 저장해 두고 예측 때 같은 목록으로 다시 맞춘다
  (코드 번호가 어긋나지 않게; 목록 밖 값은 NaN → LightGBM 결측 처리).
- 결측: 수치형 NaN 은 LightGBM 기본 결측 처리(use_missing=True, zero_as_missing=False — 분할마다 NaN 을 보낼
  쪽을 학습)로 둔다. 채우지 않는다. NaN 이 생기는 곳: 수신기 안 연속 관측 쌍이 없는 창의 `obs_gap_*`·
  `content_change_rate`, tx_power 가 없는 `tx_power_last`. 특징기가 같은 사실을 0/1 마스크
  (`obs_gap_missing`, `content_change_missing`, `tx_power_missing`)로도 주므로 둘 다 입력에 남긴다.
  시퀀스 mask/pad/tsl 은 이 모델이 쓰지 않는다(표 특징만).

클래스 불균형: TRAIN 은 표본 추출 뒤 안경 약 5 %(1:20), VAL/TEST 는 약 0.2 %. `scale_pos_weight` 를 탐색 공간
{1, sqrt(neg/pos), neg/pos} 에 넣고 VAL 평균 정밀도(AP, 순위 지표라 사전확률 차이에 덜 민감)로 고른다.
가중치를 쓰면 점수 눈금이 바뀌므로 raw_score 는 '보정 전'(`uncalibrated_lgbm_prob`)이며 확률이라 부르지 않는다.

탐색: 시드 고정 무작위 탐색 ≤ n_trials(기본 20, 첫 시도 = 기본값) × VAL AP 조기 종료. 시도별 벽시계·트리 수·AP 를
run_dir/lgbm_trials.csv 와 fit 보고에 남긴다.

임계값(VAL 만): 후보 임계값마다 공통 경보 규칙(bledetect.alert, k-of-n)을 VAL 에 돌려
OTHER 토큰 오경보 사건/h ≤ fa_budget_per_h 인 것 중 안경 토큰 경보 탐지율 → 창 재현율 → (동률이면) 높은 임계값 순으로
고른다(t_hi). 예산을 맞추는 후보가 없으면 오경보/h 가 가장 작은 것. 기권 구간 [t_lo, t_hi): VAL 창 중
이 구간 비율이 abstain_max_val_rate 이하가 되도록 t_lo 를 t_hi 바로 아래로 둔다(0 이면 기권 없음).
전체 훑기 표는 run_dir/lgbm_val_sweep.csv(같은 오경보 예산 비교는 `compare` 가 TEST 훑기로 따로 한다).
"""

from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.interface import Detector as Base
from bledetect.interface import WindowBatch, WindowSet
from bledetect.schema import ABSTAIN, GLASSES, OTHER, check_feature_names

SCORE_TYPE = "uncalibrated_lgbm_prob"

DEFAULT_CFG = {
    "seed": 20261114,
    "n_trials": 20,                 # 무작위 탐색 상한(첫 시도는 기본값)
    "num_boost_round": 2000,
    "early_stopping_rounds": 100,
    "es_metric": "average_precision",
    "predict_n_jobs": 4,            # 예측 스레드(replay/live 에서 네 모델 동시 실행 고려). ≤ lgbm_n_jobs
    "fa_budget_per_h": 1.0,         # VAL 오경보 사건/h 예산(임계값 선택)
    "abstain_max_val_rate": 0.001,  # VAL 창 중 기권 구간 비율 상한(0 = 기권 없음)
    "sweep_pos_quantiles": 101,
    "sweep_neg_tail_points": 40,
    "allow_rssi": False,            # 기본 실험에서 RSSI 금지(특징기 use_rssi 와 같이 켤 때만)
    "base_params": {
        "learning_rate": 0.05, "num_leaves": 31, "min_data_in_leaf": 50, "feature_fraction": 0.9,
        "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0, "max_bin": 255, "spw": "sqrt",
    },
    "search_space": {
        "learning_rate": {"loguniform": [0.02, 0.15]},
        "num_leaves": {"choice": [15, 31, 63, 127]},
        "min_data_in_leaf": {"choice": [20, 50, 100, 200, 400]},
        "feature_fraction": {"uniform": [0.6, 1.0]},
        "bagging_fraction": {"uniform": [0.6, 1.0]},
        "lambda_l2": {"loguniform": [0.001, 10.0]},
        "spw": {"choice": ["one", "sqrt", "ratio"]},
    },
}


def _sample(space: dict, rng: np.random.Generator) -> dict:
    out = {}
    for k in sorted(space):
        s = space[k]
        if "choice" in s:
            out[k] = s["choice"][int(rng.integers(0, len(s["choice"])))]
        elif "uniform" in s:
            lo, hi = s["uniform"]
            out[k] = float(rng.uniform(lo, hi))
        elif "loguniform" in s:
            lo, hi = s["loguniform"]
            out[k] = float(math.exp(rng.uniform(math.log(lo), math.log(hi))))
        else:
            raise ValueError(f"모르는 탐색 공간 형식: {k}={s}")
    return out


def _spw_value(name, ratio: float) -> float:
    if isinstance(name, (int, float)):
        return float(name)
    return {"one": 1.0, "sqrt": math.sqrt(ratio), "ratio": ratio}[name]


class Detector(Base):
    """LightGBM 표 특징 이진 분류기. raw_score = 보정 전 LightGBM 출력(안경일수록 큼)."""

    model_id = "lgbm"
    version = "0.1.0"
    needs_training = True
    uses_label_source = False

    def __init__(self, cfg=None):
        merged = {**DEFAULT_CFG, **dict(cfg or {})}
        super().__init__(merged)
        self.booster = None
        self.features: list[str] = []
        self.categories: dict[str, list[str]] = {}
        self.t_hi: float | None = None
        self.t_lo: float | None = None
        self.n_jobs = int(self.cfg.get("predict_n_jobs", 4))

    # ------------------------------------------------------------ 입력 준비
    def _check_denylist(self, cols) -> None:
        bad = check_feature_names(list(cols), use_rssi=bool(self.cfg.get("allow_rssi", False)))
        if bad:
            raise ValueError(f"금지 특징이 입력에 있습니다(학습 거부): {bad}")

    def _X(self, tab: pd.DataFrame) -> pd.DataFrame:
        missing = [c for c in self.features if c not in tab.columns]
        if missing:
            raise ValueError(f"입력에 학습 때 특징이 없습니다: {missing}")
        X = tab[self.features].copy()
        for c, cats in self.categories.items():
            col = X[c]
            if not (isinstance(col.dtype, pd.CategoricalDtype) and list(col.cat.categories) == cats):
                X[c] = pd.Categorical(col.astype(object), categories=cats)
        return X

    # ------------------------------------------------------------ 학습
    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict:
        import lightgbm as lgb
        from sklearn.metrics import average_precision_score

        c = {**self.cfg, **{k: v for k, v in cfg.items() if k in DEFAULT_CFG}}
        seed = int(c["seed"])
        n_jobs = int(cfg.get("lgbm_n_jobs") or (cfg.get("resources") or {}).get("lgbm_n_jobs") or 8)
        n_jobs = min(n_jobs, 8)
        self.n_jobs = max(1, min(int(c.get("predict_n_jobs", 4)), n_jobs))
        run_dir = Path(run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)
        t_start = time.time()

        self._check_denylist(train.tabular.columns)
        self.features = list(train.tabular.columns)
        self.categories = {k: [str(x) for x in train.tabular[k].cat.categories] for k in self.features
                           if isinstance(train.tabular[k].dtype, pd.CategoricalDtype)}
        X, y = self._X(train.tabular), train.y_binary.astype(int)
        Xv, yv = self._X(val.tabular), val.y_binary.astype(int)
        npos, nneg = int(y.sum()), int(len(y) - y.sum())
        if npos == 0 or yv.sum() == 0:
            raise ValueError(f"안경 창이 없어 학습/선택 불가 (train pos={npos}, val pos={int(yv.sum())})")
        ratio = nneg / npos
        cat_cols = list(self.categories)

        dtrain = lgb.Dataset(X, y, categorical_feature=cat_cols, free_raw_data=False,
                             params={"max_bin": int(c["base_params"].get("max_bin", 255))})
        dval = lgb.Dataset(Xv, yv, reference=dtrain, categorical_feature=cat_cols, free_raw_data=False)

        rng = np.random.default_rng(seed)
        n_trials = int(c["n_trials"])
        if n_trials > 20:
            raise ValueError("탐색 예산은 20 회 이하(계약상 비교 예산)")
        trials, best = [], None
        for ti in range(n_trials):
            hp = dict(c["base_params"]) if ti == 0 else {**c["base_params"], **_sample(c["search_space"], rng)}
            spw = _spw_value(hp.pop("spw"), ratio)
            params = {"objective": "binary", "metric": c["es_metric"], "boosting_type": "gbdt",
                      "learning_rate": hp["learning_rate"], "num_leaves": int(hp["num_leaves"]),
                      "min_data_in_leaf": int(hp["min_data_in_leaf"]), "feature_fraction": hp["feature_fraction"],
                      "bagging_fraction": hp["bagging_fraction"], "bagging_freq": int(hp["bagging_freq"]),
                      "lambda_l2": hp["lambda_l2"], "max_bin": int(hp["max_bin"]), "scale_pos_weight": spw,
                      "seed": seed + ti, "deterministic": True, "force_col_wise": True, "num_threads": n_jobs,
                      "use_missing": True, "zero_as_missing": False, "verbosity": -1}
            t0 = time.time()
            bst = lgb.train(params, dtrain, num_boost_round=int(c["num_boost_round"]), valid_sets=[dval],
                            valid_names=["val"],
                            callbacks=[lgb.early_stopping(int(c["early_stopping_rounds"]), first_metric_only=True,
                                                          verbose=False)])
            wall = time.time() - t0
            ap = float(bst.best_score["val"][c["es_metric"]])
            row = {"trial": ti, "val_ap": ap, "best_iteration": int(bst.best_iteration), "wall_s": round(wall, 2),
                   **{k: params[k] for k in ("learning_rate", "num_leaves", "min_data_in_leaf", "feature_fraction",
                                             "bagging_fraction", "lambda_l2", "scale_pos_weight", "seed")}}
            trials.append(row)
            print(f"[lgbm] trial {ti}: val AP {ap:.4f} @ {bst.best_iteration} trees ({wall:.1f} s)", flush=True)
            if best is None or ap > best[0] + 1e-12 or (abs(ap - best[0]) <= 1e-12 and
                                                        bst.best_iteration < best[1].best_iteration):
                best = (ap, bst, params)
        _, bst, params = best
        # 최적 반복까지만 남긴 모델(저장·예측 동일 경로)
        self.booster = lgb.Booster(model_str=bst.model_to_string(num_iteration=bst.best_iteration))
        search_s = time.time() - t_start
        pd.DataFrame(trials).to_csv(run_dir / "lgbm_trials.csv", index=False)

        # VAL 점수 → 임계값
        sv = self._scores(Xv)
        val_ap = float(average_precision_score(yv, sv))
        sweep = self._val_sweep(val, sv, c, cfg)
        sweep.to_csv(run_dir / "lgbm_val_sweep.csv", index=False)
        chosen = self._choose(sweep, sv, c)
        self.t_hi, self.t_lo = chosen["t_hi"], chosen["t_lo"]

        imp = pd.DataFrame({"feature": self.booster.feature_name(),
                            "gain": self.booster.feature_importance("gain"),
                            "split": self.booster.feature_importance("split")}).sort_values("gain", ascending=False)
        imp["gain_frac"] = imp["gain"] / max(imp["gain"].sum(), 1e-12)
        imp.to_csv(run_dir / "feature_importance.csv", index=False)

        return {
            "budget": {"wall_s": round(time.time() - t_start, 2), "search_wall_s": round(search_s, 2),
                       "n_trials": n_trials, "trees_best": int(self.booster.num_trees()),
                       "trees_total_all_trials": int(sum(t["best_iteration"] + int(c["early_stopping_rounds"])
                                                        for t in trials)),
                       "n_jobs_train": n_jobs, "n_jobs_predict": self.n_jobs,
                       "early_stopping": f"VAL {c['es_metric']}, patience {c['early_stopping_rounds']}"},
            "seed": seed,
            "params": {k: v for k, v in params.items() if k not in ("verbosity",)} | {"best_iteration": int(bst.best_iteration)},
            "chosen_threshold": chosen,
            "val_ap": val_ap,
            "train_counts": {"pos": npos, "neg": nneg, "neg_pos_ratio": round(ratio, 3)},
            "val_counts": {"pos": int(yv.sum()), "neg": int(len(yv) - yv.sum())},
            "features": self.features, "categorical_features": cat_cols,
            "missing_values": "수치 NaN = LightGBM 기본 결측 분할(채우지 않음) + 특징기 *_missing 마스크 특징; 범주 결측·어휘 밖 = 명시 범주 __NA__/__UNK__",
            "imbalance": "scale_pos_weight ∈ {1, sqrt(neg/pos), neg/pos} 를 탐색, VAL AP 로 선택",
            "top_features_gain": imp.head(10)[["feature", "gain_frac", "split"]].to_dict("records"),
            "artifacts": ["lgbm_trials.csv", "lgbm_val_sweep.csv", "feature_importance.csv"],
            "score_type": SCORE_TYPE,
        }

    # ------------------------------------------------------------ 임계값(VAL)
    @staticmethod
    def _alert_params(cfg: dict):
        from bledetect.alert import AlertParams
        a = cfg.get("alert")
        if a is None:
            from bledetect.config import load_config
            a = load_config()["alert"]
        hop_s = float((cfg.get("window") or {}).get("hop_s", 1.0))
        return AlertParams.from_cfg(a, hop_s)

    def _val_sweep(self, val: WindowSet, sv: np.ndarray, c: dict, cfg: dict) -> pd.DataFrame:
        """VAL 임계값 훑기: 창 재현율·정밀도, 안경 토큰 경보 탐지율, OTHER 토큰 오경보 사건/h.

        기록 시간은 VAL 창의 세션별 최대 window_end(세션 상대 ms)로 어림한다(fit 에 세션 기간 표가 전달되지 않음).
        """
        from bledetect.alert import run_alerts
        p = self._alert_params(cfg)
        y = val.y["y_class"].to_numpy()
        sid = val.meta["session_id"].astype(str).to_numpy()
        src = val.meta["src_key"].astype(str).to_numpy()
        sh = cfg.get("session_hours") or {}
        if sh and all(s in sh for s in set(sid)):
            hours = float(sum(sh[s] for s in set(sid)))   # 통합: 실행기가 넘긴 세션 기간
        else:
            hours = float(val.meta.groupby("session_id")["window_end"].max().sum()) / 3.6e6
        pos, neg = sv[y == GLASSES], sv[y != GLASSES]
        cand = [np.quantile(pos, np.linspace(0, 1, int(c["sweep_pos_quantiles"])))]
        if len(neg):
            tail = 1 - np.logspace(-7, -0.3, int(c["sweep_neg_tail_points"]))
            cand.append(np.quantile(neg, np.clip(tail, 0, 1)))
        thr_all = np.unique(np.concatenate(cand + [[np.nextafter(sv.max(), np.inf)]]))
        tok = pd.DataFrame({"session_id": sid, "src_key": src, "y": y}).groupby(["session_id", "src_key"])["y"].first()
        n_gl_tok = int((tok == GLASSES).sum())
        key = pd.factorize(pd.Series(sid) + "\x00" + pd.Series(src))[0]
        base = pd.DataFrame({"session_id": sid, "src_key": src, "window_end": val.meta["window_end"].to_numpy()})
        rows = []
        for thr in thr_all:
            c_ = sv >= thr
            cnt = np.bincount(key, weights=c_.astype(float))[key]
            sel = cnt >= p.k
            if sel.any():
                sub = base.loc[sel].assign(pc=np.where(c_[sel], GLASSES, OTHER))
                _, ev = run_alerts(sub, p, pred_col="pc")
                ev = ev.merge(tok.rename("y").reset_index(), on=["session_id", "src_key"], how="left")
                det = ev[ev["y"] == GLASSES].groupby(["session_id", "src_key"]).ngroups if len(ev) else 0
                nfa = int((ev["y"] == OTHER).sum())
            else:
                det, nfa = 0, 0
            tp = int((c_ & (y == GLASSES)).sum())
            fp = int((c_ & (y != GLASSES)).sum())
            fn = int(((~c_) & (y == GLASSES)).sum())
            rows.append({"threshold": float(thr), "window_recall_glasses": tp / (tp + fn) if tp + fn else np.nan,
                         "window_precision_glasses": tp / (tp + fp) if tp + fp else np.nan,
                         "glasses_token_detection_rate": det / n_gl_tok if n_gl_tok else np.nan,
                         "false_alarm_events_other_tokens": nfa,
                         "false_alarm_events_per_hour_other_tokens": nfa / hours if hours else np.nan,
                         "val_hours_est": hours})
        return pd.DataFrame(rows)

    def _choose(self, sweep: pd.DataFrame, sv: np.ndarray, c: dict) -> dict:
        budget = float(c["fa_budget_per_h"])
        s = sweep.fillna({"window_recall_glasses": 0.0, "glasses_token_detection_rate": 0.0})
        ok = s[s["false_alarm_events_per_hour_other_tokens"] <= budget]
        if len(ok):
            pick = ok.sort_values(["glasses_token_detection_rate", "window_recall_glasses", "threshold"],
                                  ascending=[False, False, False]).iloc[0]
            how = f"VAL 오경보/h ≤ {budget} 중 안경 토큰 경보 탐지율 → 창 재현율 최대(동률은 높은 임계값)"
        else:
            pick = s.sort_values(["false_alarm_events_per_hour_other_tokens", "glasses_token_detection_rate"],
                                 ascending=[True, False]).iloc[0]
            how = f"예산 {budget}/h 을 맞추는 임계값 없음 → VAL 오경보/h 최소"
        t_hi = float(pick["threshold"])
        rate = float(c["abstain_max_val_rate"])
        srt = np.sort(sv)
        m = int(np.searchsorted(srt, t_hi, side="left"))  # t_hi 미만 창 수
        b = int(math.floor(rate * len(sv)))
        t_lo = float(srt[m - b]) if (b > 0 and m - b >= 0 and m > 0) else t_hi
        if t_lo >= t_hi:
            t_lo = t_hi
        band = (sv >= t_lo) & (sv < t_hi)
        return {"t_hi": t_hi, "t_lo": t_lo, "criterion": how, "fa_budget_per_h": budget,
                "abstain_rule": f"t_lo ≤ score < t_hi → ABSTAIN (VAL 창 비율 ≤ {rate})",
                "val_abstain_rate": float(band.mean()),
                "val_at_t_hi": {k: (None if pd.isna(v) else float(v)) for k, v in pick.items()}}

    # ------------------------------------------------------------ 예측
    def _scores(self, X: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.booster.predict(X, num_threads=self.n_jobs), dtype=np.float64)

    def predict(self, batch: WindowBatch):
        t = time.perf_counter()
        if len(batch) == 0:
            return []
        sc = self._scores(self._X(batch.tabular))
        ab = None
        if self.t_lo is not None and self.t_hi is not None and self.t_lo < self.t_hi:
            ab = (sc >= self.t_lo) & (sc < self.t_hi)
        ms = (time.perf_counter() - t) * 1000
        return self.make_predictions(batch, sc, self.t_hi, SCORE_TYPE, ms, abstain=ab)

    # ------------------------------------------------------------ 저장
    def save(self, path: Path) -> None:
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        self.booster.save_model(str(path / "model.txt"))
        (path / "detector.json").write_text(json.dumps({
            "model_id": self.model_id, "version": self.version, "cfg": self.cfg, "features": self.features,
            "categories": self.categories, "t_hi": self.t_hi, "t_lo": self.t_lo, "n_jobs": self.n_jobs,
            "score_type": SCORE_TYPE}, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        import lightgbm as lgb
        path = Path(path)
        d = json.loads((path / "detector.json").read_text(encoding="utf-8"))
        obj = cls(d["cfg"])
        obj.model_id = d.get("model_id", cls.model_id)
        obj.features, obj.categories = d["features"], d["categories"]
        obj.t_hi, obj.t_lo, obj.n_jobs = d["t_hi"], d["t_lo"], int(d.get("n_jobs", 4))
        obj.booster = lgb.Booster(model_file=str(path / "model.txt"))
        return obj

    def describe(self) -> dict:
        size = 0
        n_leaves = 0
        if self.booster is not None:
            size = len(self.booster.model_to_string().encode("utf-8"))
            dump = self.booster.dump_model()
            n_leaves = int(sum(t.get("num_leaves", 0) for t in dump["tree_info"]))
        return {"model_id": self.model_id, "version": self.version,
                "param_count": n_leaves, "param_count_note": "트리 잎 수 합(분할 노드 = 잎 − 트리 수)",
                "n_trees": int(self.booster.num_trees()) if self.booster is not None else 0,
                "model_size_bytes": size, "score_type": SCORE_TYPE, "uses_label_source": False,
                "t_hi": self.t_hi, "t_lo": self.t_lo}
