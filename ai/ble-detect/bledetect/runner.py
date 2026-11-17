"""train / evaluate 실행기. 결과: runs/<model_id>/<stamp>/ (model/, run_manifest.json, eval/<split>_<subset>/)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

from .config import load_model_config
from .evaluate import evaluate, report_md
from .interface import predictions_to_frame
from .manifest import hardware_info, read_json, run_stamp, write_json
from .models import create, resolve
from .resources import apply_thread_caps, peak_rss_mb, torch_device, train_lock
from .windows import load_windowset


def _run_root(cfg, model: str) -> Path:
    return Path(cfg["paths"]["runs_dir"]) / model


def latest_run(cfg, model: str, split: str = "default") -> Path:
    """분할별 최신 학습 기록: LATEST_<split> (default 는 옛 LATEST 도 허용)."""
    root = _run_root(cfg, model)
    p = root / f"LATEST_{split}"
    if not p.exists() and split == "default":
        p = root / "LATEST"
    if not p.exists():
        raise FileNotFoundError(f"{model} 학습 기록이 없습니다: {root} (train 먼저)")
    return root / p.read_text().strip()


def run_train(cfg: dict, model: str, split: str, model_config: str | None = None, wait: bool = True) -> Path:
    import yaml
    over = yaml.safe_load(Path(model_config).read_text(encoding="utf-8")) if model_config else {}
    det = create(model, over)
    res = cfg["resources"]
    threads = apply_thread_caps(res)
    t_load = time.time()
    train = load_windowset(cfg, split, "train")
    val = load_windowset(cfg, split, "val")
    load_s = time.time() - t_load
    run_dir = _run_root(cfg, model) / run_stamp()
    run_dir.mkdir(parents=True, exist_ok=True)
    sess = pd.read_parquet(Path(cfg["paths"]["data_dir"]) / "labels" / "sessions.parquet").set_index("session_id")
    hours = {s: float(sess.loc[s, "duration_ms"]) / 3.6e6
             for s in set(train.meta["session_id"]) | set(val.meta["session_id"])}
    val_sids = sorted(set(val.meta["session_id"]))
    # 모델은 이 dict 만 쓴다(base.yaml 재로드·경로 추측 금지). docs/CONTRACT.md §8 fit cfg.
    fcfg = {**det.cfg, "resources": res, "torch_device": torch_device(res), "lgbm_n_jobs": res.get("lgbm_n_jobs"),
            "window": dict(cfg["window"]), "alert": dict(cfg["alert"]), "seed": det.cfg.get("seed", 0),
            "session_hours": hours, "val_hours": float(sum(hours[s] for s in val_sids)),
            "val_sessions": val_sids, "split": split, "evaluate": dict(cfg["evaluate"])}
    t_wait = time.time()
    lock_wait_s = 0.0
    if det.needs_training:
        with train_lock(cfg["paths"]["runs_dir"], owner=f"{model}@{run_dir.name}", wait=wait):
            lock_wait_s = time.time() - t_wait
            t0 = time.time()
            rep = det.fit(train, val, fcfg, run_dir)
            fit_s = time.time() - t0
    else:
        t0 = time.time()
        rep = det.fit(train, val, fcfg, run_dir)
        fit_s = time.time() - t0
    det.save(run_dir / "model")
    man = {"model_id": det.model_id, "model_version": det.version, "split": split,
           "data_version": train.info["data_version"], "featurizer": train.info["featurizer"],
           "n_train": len(train), "n_val": len(val), "fit_report": rep, "describe": det.describe(),
           "uses_label_source": det.uses_label_source, "model_cfg": det.cfg, "fit_cfg_device": fcfg["torch_device"],
           "threads": threads, "hardware": hardware_info(), "load_s": round(load_s, 2), "lock_wait_s": round(lock_wait_s, 2), "fit_s": round(fit_s, 2),
           "val_hours": fcfg["val_hours"],
           "peak_rss_mb": peak_rss_mb(), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    write_json(run_dir / "run_manifest.json", man)
    (_run_root(cfg, model) / f"LATEST_{split}").write_text(run_dir.name)
    if split == "default":
        (_run_root(cfg, model) / "LATEST").write_text(run_dir.name)
    print(f"[train] {model}: {run_dir} (fit {fit_s:.1f} s, train {len(train):,} / val {len(val):,})")
    return run_dir


def load_detector(cfg: dict, model: str, run: str | None = None, split: str = "default"):
    klass, _, mid = resolve(model)
    run_dir = (_run_root(cfg, model) / run) if run else latest_run(cfg, model, split)
    det = klass.load(run_dir / "model")
    det.model_id = mid
    return det, run_dir


def predict_frame(det, ws, batch_size: int) -> tuple[pd.DataFrame, list[float]]:
    """배치별로 예측해 DataFrame 으로 바로 바꾼다(객체 누적 방지). 반환 (예측 표, 배치 지연 ms 목록)."""
    frames, batch_ms = [], []
    for b in ws.batches(batch_size):
        t = time.perf_counter()
        preds = det.predict(b)
        ms = (time.perf_counter() - t) * 1000
        if len(preds) != len(b):
            raise RuntimeError(f"{det.model_id}: 예측 수 {len(preds)} ≠ 묶음 {len(b)}")
        f = predictions_to_frame(preds)
        f["infer_ms"] = ms / max(len(b), 1)  # 실측 배치 시간을 창마다 배분(모델 보고값보다 우선)
        frames.append(f)
        batch_ms.append(ms)
    return (pd.concat(frames, ignore_index=True) if frames else predictions_to_frame([])), batch_ms


def run_evaluate(cfg: dict, model: str, split: str, subset: str = "test", run: str | None = None) -> Path:
    det, run_dir = load_detector(cfg, model, run, split)
    rman = read_json(run_dir / "run_manifest.json")
    res = cfg["resources"]
    threads = apply_thread_caps(res)
    ws = load_windowset(cfg, split, subset)
    if rman["data_version"] != ws.info["data_version"]:
        raise RuntimeError("학습 때 data_version 과 평가 창의 data_version 이 다릅니다")
    ingest = read_json(Path(cfg["paths"]["data_dir"]) / "ingest_manifest.json")
    bs = int(cfg["evaluate"]["batch_size"])
    t0 = time.time()
    pred, batch_ms = predict_frame(det, ws, bs)
    pred_s = time.time() - t0
    # 정답 붙이기(행 순서 같음) — session_id 는 meta 기준으로 덮어쓴다
    pred["session_id"] = ws.meta["session_id"].to_numpy()
    df = pd.concat([pred, ws.y.reset_index(drop=True)], axis=1)
    sess = pd.read_parquet(Path(cfg["paths"]["data_dir"]) / "labels" / "sessions.parquet").set_index("session_id")
    durations_h = {s: float(sess.loc[s, "duration_ms"]) / 3.6e6 for s in ws.meta["session_id"].unique()}
    meta = {"model_id": det.model_id, "model_version": det.version, "split": split, "subset": subset,
            "data_version": ws.info["data_version"], "data_status": ingest["data_status"],
            "uses_label_source": bool(det.uses_label_source), "circular": bool(det.uses_label_source),
            "describe": det.describe(), "run_dir": str(run_dir), "batch_size": bs, "threads": threads,
            "hardware": hardware_info(), "predict_s": round(pred_s, 2),
            "batch_latency_ms": {"p50": float(np.median(batch_ms)) if batch_ms else None,
                                 "p95": float(np.quantile(batch_ms, 0.95)) if batch_ms else None},
            "latency_mode": "model_only (모델 하나 단독, 오프라인 배치)"}
    m, dfa, events, sweep = evaluate(df, durations_h, cfg, meta)
    meta["peak_rss_mb"] = peak_rss_mb()
    out = run_dir / "eval" / f"{split}_{subset}"
    out.mkdir(parents=True, exist_ok=True)
    keep = [c for c in dfa.columns]
    dfa[keep].to_parquet(out / f"predictions_{det.model_id}.parquet", index=False)
    events.to_parquet(out / f"alerts_{det.model_id}.parquet", index=False)
    sweep.to_csv(out / "threshold_sweep.csv", index=False)
    write_json(out / "metrics.json", m)
    (out / "report.md").write_text(report_md(m, sweep), encoding="utf-8")
    flag = " [CIRCULAR]" if det.uses_label_source else ""
    print(f"[evaluate] {det.model_id}{flag} {split}/{subset}: 창 {len(df):,}, 결과 {out}")
    return out
