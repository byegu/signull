"""개발용 대체 탐지기(dev-fake). 모델 번들 없이 파이프라인 흐름(경보·트랙·사건)을 확인하는 용도. 정확도 주장 없음.

생성 조건(00-decisions, 01 문서 §6.3): `allow_dev=True`(GLASSPIPE_ALLOW_DEV_DETECTOR=true) 이고 env 가 비어 있지 않으며
`prod` 가 아닐 때만. 그 밖에는 `ConfigError`(시작 거부). 결과 `model_id = "dev-fake"` 로 구분한다.

판정 규칙(결정적): `glasses_src_keys` 에 든 송신원은 GLASSES(raw_score 1.0), 나머지는 OTHER(0.0).
이 목록은 합성·재생 시험이 넘기는 값이며 번들·설정 파일에 저장하지 않는다.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Iterable, Sequence

from glasspipe.contract import ConfigError, DetectionResult, Observation, PredClass

DEV_MODEL_ID = "dev-fake"
DEV_MODEL_VERSION = "0"
DEV_BUNDLE_ID = "dev-fake"
DEV_SCORE_TYPE = "dev_fake_constant"
_WINDOW_MS = 10_000


def check_dev_allowed(allow_dev: bool, env: str | None) -> None:
    """개발용 대체 구현 허용 여부. 허용되지 않으면 ConfigError."""
    e = (env or "").strip().lower()
    if not allow_dev:
        raise ConfigError("dev detector disabled (GLASSPIPE_ALLOW_DEV_DETECTOR is not true)")
    if not e:
        raise ConfigError("dev detector requires explicit non-prod env")
    if e == "prod":
        raise ConfigError("dev detector refused in prod")


class DevDetector:
    """계약 `Detector` 와 같은 모양의 개발용 탐지기. 직접 생성하지 말고 `create_dev_detector` 를 쓴다."""

    def __init__(self, glasses_src_keys: Iterable[str] = (), *, _token: object = None):
        if _token is not _CREATE_TOKEN:
            raise ConfigError("use create_dev_detector()")
        self._glasses = frozenset(glasses_src_keys)

    @classmethod
    def load(cls, bundle_dir: Path | None = None, expected_sha256: str | None = None) -> "DevDetector":
        raise ConfigError("dev detector has no bundle; use create_dev_detector()")

    @property
    def ready(self) -> bool:
        return True

    @property
    def not_ready_reason(self) -> str | None:
        return None

    @property
    def bundle_id(self) -> str | None:
        return DEV_BUNDLE_ID

    @property
    def hop_ms(self) -> int:
        return 1000

    @property
    def keep_ms(self) -> int:
        return _WINDOW_MS

    @property
    def threshold(self) -> float:
        """점수가 1.0/0.0 뿐이라 0.5 를 판정 임계로 둔다(시연 모드 흐름 확인용)."""
        return 0.5

    @property
    def alert_params(self):
        from bledetect.alert import AlertParams
        return AlertParams()

    def describe(self) -> dict:
        return {"ready": True, "not_ready_reason": None, "bundle_id": DEV_BUNDLE_ID, "model_id": DEV_MODEL_ID,
                "model_version": DEV_MODEL_VERSION, "score_type": DEV_SCORE_TYPE, "dev": True,
                "data_status": "dev_fake", "note": "개발용 대체 구현 — 탐지 결과에 의미 없음",
                "n_glasses_keys": len(self._glasses)}

    def predict(self, room_session_id: str, observations: Sequence[Observation], window_end_ms: int,
                t0_ms: int) -> list[DetectionResult]:
        lo = window_end_ms - _WINDOW_MS
        n_obs: dict[str, int] = defaultdict(int)
        rx: dict[str, set] = defaultdict(set)
        for o in observations:
            if o.room_session_id != room_session_id or not (lo < o.t_obs_ms <= window_end_ms):
                continue
            n_obs[o.src_key] += 1
            rx[o.src_key].add(o.receiver_id)
        out = []
        for k in sorted(n_obs):
            g = k in self._glasses
            out.append(DetectionResult(
                room_session_id=room_session_id, src_key=k, window_end_ms=int(window_end_ms), n_obs=n_obs[k],
                n_receivers=len(rx[k]), pred_class=PredClass.GLASSES if g else PredClass.OTHER,
                raw_score=1.0 if g else 0.0, model_id=DEV_MODEL_ID, model_version=DEV_MODEL_VERSION,
                bundle_id=DEV_BUNDLE_ID, score_type=DEV_SCORE_TYPE))
        return out


_CREATE_TOKEN = object()


def create_dev_detector(*, allow_dev: bool, env: str | None, glasses_src_keys: Iterable[str] = ()) -> DevDetector:
    """허용 조건을 확인하고 개발용 탐지기를 만든다(prod·미허용이면 ConfigError)."""
    check_dev_allowed(allow_dev, env)
    return DevDetector(glasses_src_keys, _token=_CREATE_TOKEN)
