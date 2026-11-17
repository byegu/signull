"""시연 모드 판정 보정(S15P31B104-230). 탐지기 창별 결과의 `pred_class` 만 다시 정하고 k-of-n 경보 규칙은 그대로 쓴다.

목적: 시연 때 미리 등록한 안경(device_token)을 평소보다 빨리 잡고, 다른 송신원은 잡히지 않게 한다.

규칙(점수는 로짓 단위로 더한다)
- 원점수 `raw_score` 는 보정 전 LightGBM 확률(`uncalibrated_lgbm_prob`)이고 번들 판정 임계 t_hi 가 0.94~0.9999 라
  확률에 그대로 더하면 1 을 넘는다. 그래서 L(p) = ln(p / (1 − p)) 로 바꿔 더한다(p 는 [ε, 1 − ε] 로 자름).
- 시연 임계 = L(t_hi) + raise. 등록하지 않은 송신원은 L(score) ≥ 시연 임계일 때만 GLASSES 다(평소보다 엄격).
- 등록 송신원은 L(score) + bonus ≥ 시연 임계면 GLASSES 다. bonus > raise 라서 실제 임계는 L(t_hi) − (bonus − raise),
  즉 평소보다 낮다 → 후보 창이 더 자주 나와 k-of-n 경보가 빨리 켜진다.
- GLASSES 에서 떨어진 창은 OTHER(비후보 투표)로 바꾼다. 원래 ABSTAIN·OTHER 이고 올라가지 않은 창은 그대로 둔다.
- `raw_score` 는 바꾸지 않는다. 사건의 `maxRawScore` 는 모델 원점수 그대로다.

토큰은 실험 키 HMAC 의사 ID 지만 로그·/status 에는 개수만 남긴다.
"""
from __future__ import annotations

import dataclasses
import math
import re
from collections import Counter
from typing import Iterable, Sequence

from glasspipe.contract import ConfigError, DetectionResult, PredClass

TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
_EPS = 1e-9


def logit(p: float) -> float:
    """확률 → 로짓. 0·1 근처는 ε 로 잘라 유한값을 돌려준다."""
    q = min(max(float(p), _EPS), 1.0 - _EPS)
    return math.log(q / (1.0 - q))


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def parse_tokens(values: Iterable[str]) -> frozenset[str]:
    """토큰 문자열 목록 → 집합. 대문자는 소문자로 맞추고, 형식(hex 16자)이 아니면 ConfigError(값은 메시지에 넣지 않음)."""
    out = set()
    for i, v in enumerate(values):
        t = str(v).strip().lower()
        if not t:
            continue
        if not TOKEN_RE.match(t):
            raise ConfigError(f"시연 안경 ID {i + 1}번째 값이 device_token 형식(소문자 hex 16자)이 아닙니다")
        out.add(t)
    return frozenset(out)


class DemoBoost:
    """시연 모드 판정 보정기. 엔진 추론 스레드 하나에서 쓴다.

    Args:
        tokens: 등록 안경 device_token 집합(비면 안 됨).
        threshold: 번들 판정 임계 t_hi(확률, (0, 1)).
        raise_logit: 시연 임계 상승량(로짓, ≥ 0).
        bonus_logit: 등록 안경 가중 점수(로짓, > raise_logit).
    """

    def __init__(self, tokens: frozenset[str], threshold: float, raise_logit: float, bonus_logit: float):
        if not tokens:
            raise ConfigError("시연 모드에는 등록 안경 ID 가 하나 이상 필요합니다")
        if not (0.0 < float(threshold) < 1.0):
            raise ConfigError("시연 모드 기준 임계는 (0, 1) 확률이어야 합니다")
        if raise_logit < 0 or not bonus_logit > raise_logit:
            raise ConfigError("시연 가중 점수는 임계 상승량보다 커야 합니다")
        self.tokens = frozenset(tokens)
        self.threshold = float(threshold)
        self.raise_logit = float(raise_logit)
        self.bonus_logit = float(bonus_logit)
        self.cut = logit(self.threshold) + self.raise_logit
        self.counts: Counter = Counter()

    def apply(self, results: Sequence[DetectionResult]) -> list[DetectionResult]:
        """창별 결과의 판정을 시연 규칙으로 다시 정한다(입력은 바꾸지 않음)."""
        out = []
        for r in results:
            known = r.src_key in self.tokens
            score = logit(r.raw_score) + (self.bonus_logit if known else 0.0)
            if score >= self.cut:
                cls = PredClass.GLASSES
            elif r.pred_class is PredClass.GLASSES:
                cls = PredClass.OTHER
            else:
                cls = r.pred_class
            self.counts["windows_known" if known else "windows_other"] += 1
            if cls is not r.pred_class:
                self.counts[("promoted_" if cls is PredClass.GLASSES else "suppressed_") + ("known" if known else "other")] += 1
                r = dataclasses.replace(r, pred_class=cls)
            out.append(r)
        return out

    def describe(self) -> dict:
        """/status 용(토큰 원문 없음). 실제 임계는 확률로도 함께 보인다."""
        return {"tokens": len(self.tokens), "base_threshold": self.threshold, "raise_logit": self.raise_logit,
                "bonus_logit": self.bonus_logit, "threshold_other": sigmoid(self.cut),
                "threshold_known": sigmoid(self.cut - self.bonus_logit), "counts": dict(self.counts)}
