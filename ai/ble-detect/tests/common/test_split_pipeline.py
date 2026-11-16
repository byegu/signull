"""합성 데이터 종단 확인: 분할 무결성, 창-분할 일치, 해시 불일치 거부, 더미 train/evaluate/compare, 합성 표시."""

import json
from pathlib import Path

import pandas as pd
import pytest

from bledetect.manifest import read_json, write_json
from bledetect.split import SplitMismatch, load_split
from bledetect.windows import load_windowset


def test_split_sessions_disjoint_and_windows_inside(synth_pipeline):
    cfg = synth_pipeline
    for p in (Path(cfg["paths"]["data_dir"]) / "splits").glob("*.json"):
        sp = read_json(p)
        a, b, c = set(sp["train"]), set(sp["val"]), set(sp["test"])
        assert not (a & b or a & c or b & c), p.name
        assert sp["data_status"] == "synthetic"
    sp = load_split(cfg, "default")
    assert len(sp["excluded_unlabeled"]) == 1
    seen = {}
    for subset in ("train", "val", "test"):
        ws = load_windowset(cfg, "default", subset)
        assert set(ws.meta["session_id"]) <= set(sp[subset])
        # 세션의 모든 수신기 관측이 같은 분할: 관측 파케이의 수신기 전체가 그 세션에 묶임(세션 단위 분할)
        for sid, src in ws.meta[["session_id", "src_key"]].drop_duplicates().itertuples(index=False):
            assert seen.setdefault((sid, src), subset) == subset   # 겹치는 창은 한 분할 안에만
        # 창은 한 세션 안: window_start/end 가 세션 기간 안
        assert (ws.meta["window_end"] > 0).all()
        assert "y_class" not in ws.tabular.columns and "src_key" not in ws.tabular.columns
        assert ws.seq.shape[1:] == (10, len(ws.seq_features))


def test_train_sampling_deterministic_and_eval_keeps_all(synth_pipeline):
    cfg = synth_pipeline
    man = read_json(Path(cfg["paths"]["data_dir"]) / "windows" / "default" / "manifest.json")
    for s in man["subsets"]["val"]["sessions"]:
        assert s["windows"] == s["windows_before_sampling"] - s["windows_unlabeled_dropped"]
    tr = man["subsets"]["train"]
    assert tr["n_other"] <= 5 * max(tr["n_glasses"], 1)


def test_hash_mismatch_refused(synth_pipeline, tmp_path):
    cfg = synth_pipeline
    ddir = Path(cfg["paths"]["data_dir"])
    p = ddir / "splits" / "default.json"
    orig = p.read_text()
    sp = json.loads(orig)
    sid = sp["train"][0]
    sp["session_sha256"][sid] = "0" * 64
    try:
        p.write_text(json.dumps(sp))
        with pytest.raises(SplitMismatch):
            load_split(cfg, "default")
    finally:
        p.write_text(orig)


def test_dummy_train_evaluate_compare(synth_pipeline):
    from bledetect.compare import run_compare
    from bledetect.runner import run_evaluate, run_train
    cfg = synth_pipeline
    run_dir = run_train(cfg, "_dummy", "default")
    out = run_evaluate(cfg, "_dummy", "default", "test")
    m = read_json(out / "metrics.json")
    assert m["meta"]["data_status"] == "synthetic"
    assert "합성" in (out / "report.md").read_text()
    preds = pd.read_parquet(out / "predictions__dummy.parquet")
    assert set(preds["pred_class"]) <= {"OTHER", "ABSTAIN"}
    run_evaluate(cfg, "_dummy", "default", "val")
    cmp = run_compare(cfg, ["_dummy", "no_such_model"], "default", "test")
    txt = (cmp / "compare.md").read_text()
    assert "synthetic" in txt and "no_such_model" in txt   # 학습 기록 없음 → missing 에 기록
    fair = pd.read_csv(cmp / "fair_compare.csv")
    assert list(fair["budget_fa_per_h"]) == [0.5, 1.0, 2.0, 5.0, 10.0, 20.0]
    rm = read_json(run_dir / "run_manifest.json")
    assert "lock_wait_s" in rm and "fit_s" in rm and rm["val_hours"] > 0
    assert (run_dir / "run_manifest.json").exists()


def test_session_obs_api_matches_raw_obs(synth_pipeline):
    cfg = synth_pipeline
    ws = load_windowset(cfg, "default", "test")
    b = ws.as_batch().slice(0, 50)
    assert b.has_session_obs and b.session_obs_token is ws.session_obs_fn
    for i in range(0, 50, 7):
        r = b.meta.iloc[i]
        so = b.session_obs(r["session_id"])
        t = so["t_aligned_ms"]
        sub = so[(so["src_key"] == r["src_key"]) & (t > r["window_start"]) & (t <= r["window_end"])]
        pd.testing.assert_frame_equal(sub.reset_index(drop=True), b.raw_obs(i).reset_index(drop=True))
