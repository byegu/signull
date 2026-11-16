"""모델 공통 인터페이스(계약 고정). docs/CONTRACT.md §8.

모든 모델은 같은 WindowBatch 를 받아 같은 Prediction 형식을 낸다. WindowBatch 에는 정답(y)이 없다.
raw_score 는 '안경일수록 큰 값'이어야 하며, 보정(calibration)하지 않았으면 confidence/probability 라고 부르지 않는다.
"""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np
import pandas as pd

from .schema import ABSTAIN, GLASSES, OTHER

PRED_CLASSES = (GLASSES, OTHER, ABSTAIN)
META_COLUMNS = ("session_id", "src_key", "window_start", "window_end", "n_obs", "n_receivers")


@dataclass
class WindowBatch:
    """모델 입력 묶음. y 없음.

    meta: session_id, src_key(묶음 키 — 특징으로 쓰지 말 것), window_start, window_end(세션 상대 ms), n_obs(창 안 보고 수,
          수신기 합산 원시 보고), n_receivers.
    tabular: 집계 특징(DataFrame, 범주형은 pandas Categorical — 어휘는 TRAIN 에서만).
    seq [N,T,F] float32(TRAIN 척도로 표준화, 관측 없는 칸은 0), mask [N,T](1=관측 있음), tsl [N,T](마지막 관측 후 시간/cap),
    pad [N,T](1=세션 시작 전 칸 — 관측 없음(mask=0)과 다름).
    raw_obs(i): i 번째 창의 원 관측 DataFrame(규칙 모델용). name_pattern_id 를 쓰면 uses_label_source=True.
    """
    meta: pd.DataFrame
    tabular: pd.DataFrame
    seq: np.ndarray
    mask: np.ndarray
    tsl: np.ndarray
    pad: np.ndarray
    seq_features: list[str]
    raw_obs_fn: Callable[[int], pd.DataFrame] | None = None
    offset: int = 0  # raw_obs 인덱스 기준(상위 집합 안에서의 시작 위치)
    session_obs_fn: Callable[[str], pd.DataFrame] | None = None

    def __len__(self) -> int:
        return len(self.meta)

    def raw_obs(self, i: int) -> pd.DataFrame:
        if self.raw_obs_fn is None:
            raise RuntimeError("이 묶음에는 raw_obs 접근자가 없습니다")
        return self.raw_obs_fn(self.offset + i)

    @property
    def has_session_obs(self) -> bool:
        return self.session_obs_fn is not None

    def session_obs(self, session_id: str) -> pd.DataFrame:
        """세션 관측 전체(오프라인) 또는 현재 버퍼(replay/live)를 (t_aligned_ms, receiver_id) 순으로.

        정확한 반복 보고는 빠져 있다. 창 (window_start, window_end] 와 src_key 로 잘라 쓰면 raw_obs(i) 와 같다.
        같은 묶음 안에서는 같은 객체를 돌려준다(캐시 키로 `session_obs_token` 사용 가능).
        """
        if self.session_obs_fn is None:
            raise RuntimeError("이 묶음에는 session_obs 접근자가 없습니다 — raw_obs(i) 를 쓰세요")
        return self.session_obs_fn(session_id)

    @property
    def session_obs_token(self):
        """session_obs 내용이 같으면 같은 값(캐시 키). 접근자 객체 자체."""
        return self.session_obs_fn

    def raw_obs_list(self) -> list[pd.DataFrame]:
        return [self.raw_obs(i) for i in range(len(self))]

    def slice(self, a: int, b: int) -> "WindowBatch":
        return WindowBatch(self.meta.iloc[a:b].reset_index(drop=True), self.tabular.iloc[a:b].reset_index(drop=True),
                           self.seq[a:b], self.mask[a:b], self.tsl[a:b], self.pad[a:b], self.seq_features,
                           self.raw_obs_fn, self.offset + a, self.session_obs_fn)


@dataclass
class WindowSet(WindowBatch):
    """학습·평가용 창 집합 = WindowBatch + y(정답 표, 행 순서 같음). y 는 모델 입력이 아니다.

    y 컬럼: y_class(GLASSES-X01ULTRA|OTHER), label_source, physical_device_id, device_state, glasses_powered.
    """
    y: pd.DataFrame = field(default_factory=pd.DataFrame)
    info: dict = field(default_factory=dict)

    def batches(self, size: int) -> Iterator[WindowBatch]:
        for a in range(0, len(self), size):
            yield self.as_batch().slice(a, min(a + size, len(self)))

    def as_batch(self) -> WindowBatch:
        return WindowBatch(self.meta, self.tabular, self.seq, self.mask, self.tsl, self.pad, self.seq_features,
                           self.raw_obs_fn, self.offset, self.session_obs_fn)

    @property
    def y_binary(self) -> np.ndarray:
        return (self.y["y_class"].to_numpy() == GLASSES).astype(np.int8)


@dataclass
class Prediction:
    model_id: str
    model_version: str
    predicted_at: float           # 예측을 만든 벽시계(epoch s)
    window_start: int
    window_end: int
    src_key: str
    pred_class: str               # GLASSES-X01ULTRA | OTHER | ABSTAIN
    raw_score: float              # 안경일수록 큼. 보정 전이면 확률이라 부르지 않는다.
    score_type: str               # 예: rule_match_strength, uncalibrated_lgbm_prob, uncalibrated_softmax
    abstained: bool
    n_obs_used: int
    infer_ms: float               # 이 창에 배분된 추론 시간(묶음 시간 / 묶음 크기)
    evidence: str | None = None   # JSON 문자열 또는 None
    session_id: str | None = None

    def __post_init__(self):
        if self.pred_class not in PRED_CLASSES:
            raise ValueError(f"pred_class 는 {PRED_CLASSES} 중 하나: {self.pred_class}")
        if self.abstained != (self.pred_class == ABSTAIN):
            raise ValueError("abstained 와 pred_class==ABSTAIN 이 일치해야 합니다")


PREDICTION_COLUMNS = [f for f in Prediction.__dataclass_fields__]


def predictions_to_frame(preds: list[Prediction]) -> pd.DataFrame:
    if not preds:
        return pd.DataFrame(columns=PREDICTION_COLUMNS)
    return pd.DataFrame([asdict(p) for p in preds], columns=PREDICTION_COLUMNS)


class Detector(ABC):
    """모든 모델의 기반 클래스. bledetect.models.<name>.detector 모듈에 `Detector` 이름으로 구현한다.

    model_id/version: 예측·평가 기록의 식별자. needs_training: False 면 fit 은 임계값 선택만 하거나 아무것도 안 해도 된다.
    uses_label_source: name_pattern_id(정답 근거)를 읽으면 반드시 True — 평가표에 'circular' 로 찍힌다.
    """
    model_id: str = "base"
    version: str = "0"
    needs_training: bool = True
    uses_label_source: bool = False

    def __init__(self, cfg: dict | None = None):
        self.cfg = dict(cfg or {})

    @abstractmethod
    def fit(self, train: WindowSet, val: WindowSet, cfg: dict, run_dir: Path) -> dict:
        """학습. 반환: fit 보고(budget, seed, params, chosen_threshold 등). val 은 임계값·조기 종료에만."""

    @abstractmethod
    def predict(self, batch: WindowBatch) -> list[Prediction]:
        """묶음 길이와 같은 수의 Prediction 을 같은 순서로 돌려준다."""

    def save(self, path: Path) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)
        (Path(path) / "detector.json").write_text(json.dumps({"model_id": self.model_id, "version": self.version,
                                                              "cfg": self.cfg}, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Detector":
        d = json.loads((Path(path) / "detector.json").read_text(encoding="utf-8"))
        obj = cls(d.get("cfg"))
        return obj

    def describe(self) -> dict:
        """param_count, model_size_bytes, score_type 등. 하위 클래스가 덮어쓴다."""
        return {"model_id": self.model_id, "version": self.version, "param_count": 0, "model_size_bytes": 0,
                "score_type": "unknown", "uses_label_source": self.uses_label_source}

    # 도우미: 같은 형식의 예측 만들기
    def make_predictions(self, batch: WindowBatch, scores: np.ndarray, threshold: float | None,
                         score_type: str, infer_ms_total: float, abstain: np.ndarray | None = None,
                         evidence: list[str | None] | None = None) -> list[Prediction]:
        n = len(batch)
        now = time.time()
        per = infer_ms_total / max(n, 1)
        ab = np.zeros(n, dtype=bool) if abstain is None else np.asarray(abstain, dtype=bool)
        m = batch.meta
        out = []
        for i in range(n):
            if ab[i]:
                cls_ = ABSTAIN
            else:
                cls_ = GLASSES if (threshold is not None and scores[i] >= threshold) else OTHER
            out.append(Prediction(self.model_id, self.version, now, int(m["window_start"].iat[i]),
                                  int(m["window_end"].iat[i]), str(m["src_key"].iat[i]), cls_, float(scores[i]),
                                  score_type, bool(ab[i]), int(m["n_obs"].iat[i]), per,
                                  None if evidence is None else evidence[i], str(m["session_id"].iat[i])))
        return out
