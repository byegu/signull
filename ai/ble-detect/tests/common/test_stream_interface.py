"""replay 특징 == 오프라인 특징, 제한 큐 drop_oldest, 레지스트리 변형 키, Prediction 계약."""

import time

import numpy as np
import pandas as pd
import pytest

from bledetect.features import OBS_INPUT_COLUMNS
from bledetect.interface import Detector, Prediction
from bledetect.schema import GLASSES
from bledetect.stream import replay_frames
from bledetect.windows import load_featurizer, load_session_obs, session_end_ms


def test_offline_equals_replay_features(synth_pipeline):
    cfg = synth_pipeline
    from bledetect.split import load_split
    sid = load_split(cfg, "default")["test"][0]
    f = load_featurizer(cfg, "default")
    df = load_session_obs(cfg, sid, OBS_INPUT_COLUMNS)
    off = f.transform_session(df, session_end_ms(df, f.p.hop_ms))
    _, eng = replay_frames(cfg, f, [], sid, record_windows=True)
    on = {}
    for i, o in enumerate(eng.recorded):
        for j, k in enumerate(zip(o["src_key"].astype(str), o["window_end"])):
            on[k] = (i, j)
    keys = list(zip(off["src_key"].astype(str), off["window_end"]))
    assert set(keys) == set(on) and len(keys) > 100
    for idx, k in enumerate(keys):
        i, j = on[k]
        o = eng.recorded[i]
        for a in ("seq", "mask", "tsl", "pad"):
            np.testing.assert_array_equal(off[a][idx], o[a][j])
        pd.testing.assert_frame_equal(off["tabular"].iloc[[idx]].reset_index(drop=True),
                                      o["tabular"].iloc[[j]].reset_index(drop=True))


class _Slow(Detector):
    model_id, version, needs_training = "slow", "0", False

    def fit(self, train, val, cfg, run_dir):
        return {}

    def predict(self, batch):
        time.sleep(0.05)
        return self.make_predictions(batch, np.zeros(len(batch)), 0.5, "test_score", 50.0)


class _Fast(_Slow):
    model_id = "fast"

    def predict(self, batch):
        return self.make_predictions(batch, np.ones(len(batch)), 0.5, "test_score", 0.0)


def test_bounded_queue_drop_oldest(synth_pipeline, tmp_path):
    cfg = {**synth_pipeline, "replay": {"queue_max": 2, "drop_policy": "drop_oldest"}}
    from bledetect.split import load_split
    sid = load_split(cfg, "default")["test"][0]
    f = load_featurizer(cfg, "default")
    stats, _ = replay_frames(cfg, f, [_Slow(), _Fast()], sid, out_dir=tmp_path)
    assert stats["models"]["slow"]["dropped_batches"] > 0
    assert stats["models"]["fast"]["dropped_batches"] == 0
    assert stats["models"]["slow"]["max_queue_depth"] <= 2
    p = pd.read_parquet(tmp_path / "predictions_fast.parquet")
    assert set(p["pred_class"]) == {GLASSES}


def test_registry_variant_key(monkeypatch):
    import bledetect.config as c
    from bledetect.models import create, resolve
    real = c.load_model_config
    monkeypatch.setattr(c, "load_model_config",
                        lambda k: {"base": "_dummy", "mode": "abstain"} if k == "_dummy_noname" else real(k))
    det = create("_dummy_noname")
    assert det.model_id == "_dummy_noname" and det.mode == "abstain"
    with pytest.raises(KeyError):
        resolve("no_such_model")
    import bledetect.models as reg
    monkeypatch.setitem(reg.REGISTRY, "ghost", "bledetect.models.ghost.detector:Detector")
    with pytest.raises(ModuleNotFoundError):
        resolve("ghost")    # 등록됐지만 구현 전


def test_prediction_contract():
    with pytest.raises(ValueError):
        Prediction("m", "0", 0.0, 0, 1, "s", "PROBABLY", 0.1, "x", False, 1, 0.1)
    with pytest.raises(ValueError):
        Prediction("m", "0", 0.0, 0, 1, "s", "ABSTAIN", 0.1, "x", False, 1, 0.1)


def test_train_lock_exclusive(tmp_path):
    from bledetect.resources import train_lock
    with train_lock(tmp_path, "a"):
        with pytest.raises(RuntimeError):
            with train_lock(tmp_path, "b", wait=False):
                pass
    with train_lock(tmp_path, "c", wait=False):
        pass
