"""시연 모드 판정 보정(S15P31B104-230): 등록 안경 가중 점수·비등록 임계 상향·설정 검증·엔진 연결.

점수 값은 규칙 확인용 합성 값이다. 탐지 성능을 주장하지 않는다.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

from glasspipe.config import GlasspipeConfig
from glasspipe.contract import ConfigError, DetectionResult, PredClass
from glasspipe.detect import DemoBoost, LgbmBundleDetector, create_dev_detector
from glasspipe.detect.demo import logit, parse_tokens

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from fakes import GLASS, OTHER, T0, FakeDetector  # noqa: E402
from test_engine import feed_range, make_engine, wait_for  # noqa: E402

GP = Path(__file__).resolve().parents[2]
KNOWN = "0123456789abcdef"
STRANGER = "fedcba9876543210"
T_HI = 0.999           # 번들 t_hi 수준(로짓 ≈ 6.9)
RS = "101/27"


def _r(src, score, cls, end=T0):
    return DetectionResult(RS, src, end, 5, 2, cls, score, "lgbm", "1", "b-test")


def _boost(**kw):
    return DemoBoost(frozenset({KNOWN}), kw.pop("threshold", T_HI), kw.pop("raise_logit", 2.0),
                     kw.pop("bonus_logit", 5.0))


def test_other_sources_need_higher_score_known_glasses_need_lower():
    b = _boost()
    assert math.isclose(b.cut, logit(T_HI) + 2.0)
    out = b.apply([
        _r(STRANGER, 0.9995, PredClass.GLASSES),   # 평소 GLASSES, 시연 임계(≈0.99986) 미만 → OTHER
        _r(STRANGER, 0.99999, PredClass.GLASSES),  # 시연 임계 이상 → 그대로
        _r(KNOWN, 0.99, PredClass.OTHER),          # 평소 OTHER, 가중 후 시연 임계 이상 → GLASSES
        _r(KNOWN, 0.5, PredClass.ABSTAIN),         # 가중해도 미달 → 기권 그대로
        _r(STRANGER, 0.5, PredClass.ABSTAIN),
    ])
    assert [r.pred_class for r in out] == [PredClass.OTHER, PredClass.GLASSES, PredClass.GLASSES, PredClass.ABSTAIN,
                                           PredClass.ABSTAIN]
    assert [r.raw_score for r in out] == [0.9995, 0.99999, 0.99, 0.5, 0.5]   # 원점수는 바꾸지 않는다
    d = b.describe()
    assert d["tokens"] == 1 and KNOWN not in json.dumps(d)
    assert d["threshold_other"] > T_HI > d["threshold_known"]
    assert d["counts"]["promoted_known"] == 1 and d["counts"]["suppressed_other"] == 1


def _alert_at(classes):
    from bledetect.alert import AlertParams, AlertTracker
    tr = AlertTracker(AlertParams(k=3, n=5))
    for i, c in enumerate(classes):
        if tr.update(T0 + 1000 * i, c.value):
            return i
    return None


def test_known_glasses_alert_sooner_and_strangers_stay_quiet():
    """k-of-n(3/5)에 넣었을 때: 등록 안경은 평소보다 빨리 경보, 비등록 송신원은 평소엔 경보지만 시연에선 없음."""
    b = _boost()
    known = [_r(KNOWN, s, PredClass.GLASSES if s >= T_HI else PredClass.OTHER, T0 + 1000 * i)
             for i, s in enumerate([0.99, 0.995, 0.9992, 0.98, 0.99, 0.9993, 0.999])]
    assert _alert_at([r.pred_class for r in known]) == 6          # 평소: 7번째 창에서야 3/5
    assert _alert_at([r.pred_class for r in b.apply(known)]) == 2  # 시연: 3번째 창
    strangers = [_r(STRANGER, 0.9995, PredClass.GLASSES, T0 + 1000 * i) for i in range(10)]
    assert _alert_at([r.pred_class for r in strangers]) == 2
    assert _alert_at([r.pred_class for r in b.apply(strangers)]) is None


@pytest.mark.parametrize("kw, msg", [({"bonus_logit": 2.0}, "커야"), ({"raise_logit": -1.0}, "커야"),
                                     ({"threshold": 1.0}, "(0, 1)")])
def test_boost_rejects_bad_params(kw, msg):
    with pytest.raises(ConfigError, match=msg):
        _boost(**kw)
    with pytest.raises(ConfigError):
        DemoBoost(frozenset(), T_HI, 2.0, 5.0)


def test_parse_tokens_normalizes_and_hides_value():
    assert parse_tokens([" 0123456789ABCDEF ", "", KNOWN]) == frozenset({KNOWN})
    with pytest.raises(ConfigError) as e:
        parse_tokens([KNOWN, "aa:bb:cc:dd:ee:ff"])
    assert "2번째" in str(e.value) and "aa:bb" not in str(e.value)


def test_config_from_env_reads_tokens_and_validates(tmp_path):
    f = tmp_path / "demo_tokens.txt"
    f.write_text(f"# 시연 안경\n{KNOWN}  # 1번\n\n", encoding="utf-8")
    base = {"GLASSPIPE_ENV": "dev", "GLASSPIPE_DEMO_MODE": "true"}
    c = GlasspipeConfig.from_env(base | {"GLASSPIPE_DEMO_TOKENS_FILE": str(f), "GLASSPIPE_DEMO_TOKENS": STRANGER})
    assert c.demo_mode and c.demo_tokens == {KNOWN, STRANGER}
    assert (c.demo_threshold_raise, c.demo_token_bonus) == (2.0, 5.0)
    red = c.redacted()
    assert red["demo_tokens"] == 2 and KNOWN not in repr(c) and KNOWN not in json.dumps(red)

    j = tmp_path / "demo_tokens.json"
    j.write_text(json.dumps([KNOWN]), encoding="utf-8")
    assert GlasspipeConfig.from_env(base | {"GLASSPIPE_DEMO_TOKENS_FILE": str(j)}).demo_tokens == {KNOWN}

    assert not GlasspipeConfig.from_env({"GLASSPIPE_ENV": "dev"}).demo_mode
    with pytest.raises(ConfigError, match="등록 안경 ID"):
        GlasspipeConfig.from_env(base)
    with pytest.raises(ConfigError, match="BONUS"):
        GlasspipeConfig.from_env(base | {"GLASSPIPE_DEMO_TOKENS": KNOWN, "GLASSPIPE_DEMO_TOKEN_BONUS": "1.5"})
    with pytest.raises(ConfigError, match="읽을 수 없습니다"):
        GlasspipeConfig.from_env(base | {"GLASSPIPE_DEMO_TOKENS_FILE": str(tmp_path / "none.txt")})


def test_detector_threshold_property():
    assert create_dev_detector(allow_dev=True, env="dev").threshold == 0.5
    lab = GP / "bundles" / "detect" / "lab-v0"
    det = LgbmBundleDetector.load(lab)
    if not det.ready:
        pytest.skip(f"SKIP: lab-v0 번들 미준비({det.not_ready_reason})")
    want = json.loads((lab / "detector.json").read_text(encoding="utf-8"))["t_hi"]
    assert det.threshold == pytest.approx(want)


class ThresholdDetector(FakeDetector):
    """FakeDetector(GLASS → GLASSES 0.99) + 번들 임계 0.98: 평소엔 GLASS 만 사건."""

    threshold = 0.98


def _engine_events(tmp_path, **cfg):
    eng, src, det, trk, sink = make_engine(tmp_path, detector=ThresholdDetector(), sink_update_interval_s=0.0, **cfg)
    feed_range(src, T0, T0 + 5000)
    eng.start()
    try:
        eng.tick()
        wait_for(lambda: eng.counters["detections"] > 0)
        wait_for(lambda: len(sink.events) >= 1, timeout=1.0)
        return eng.status()["demo"], list(sink.events)
    finally:
        eng.shutdown()


def test_engine_demo_mode_suppresses_unregistered_and_keeps_registered(tmp_path):
    st, events = _engine_events(tmp_path / "off")
    assert st == {"enabled": False, "active": False, "reason": None} and len(events) == 1

    st, events = _engine_events(tmp_path / "other", demo_mode=True, demo_tokens=frozenset({OTHER}))
    assert st["active"] and st["counts"]["suppressed_other"] >= 1 and events == []   # 등록 안 된 GLASS 는 막힘

    st, events = _engine_events(tmp_path / "glass", demo_mode=True, demo_tokens=frozenset({GLASS}))
    assert st["active"] and st["tokens"] == 1 and len(events) == 1                  # 등록 안경은 사건
    assert GLASS not in json.dumps(st)


def test_engine_demo_inactive_without_detector_threshold(tmp_path):
    eng, *_ = make_engine(tmp_path, demo_mode=True, demo_tokens=frozenset({GLASS}))
    try:
        assert eng.demo is None
        assert eng.status()["demo"] == {"enabled": True, "active": False, "reason": "detector_threshold_unavailable"}
    finally:
        eng.shutdown()
