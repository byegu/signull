"""서비스로 보내는 사건(01 문서 §4.8). `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}` 본문.

- `sourceEventId` = track_id, `signalKey` = `ble:<track_id>`. 토큰(src_key)은 보내지 않는다.
- `status` 는 보내지 않는다(감독관 상태 보존).
- `seatCandidates`: None → JSON null(위치 미산출, UNAVAILABLE), () → [](후보 없음, HOLD),
  CONFIRMED·PRESUMED_CONNECTED → 1개 이상. `score` 는 HMM 사후확률(보정 안 됨, 상대 점수로 표시).
- 시각 필드는 내부적으로 UTC epoch ms 정수, JSON 은 ISO 8601 UTC 밀리초(`...Z`).
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
from dataclasses import dataclass

from .errors import ContractViolation
from .types import (POSTERIOR_TYPE_HMM, SCHEMA_VERSION, SCORE_TYPE_LGBM, ClockSource, DataKind, HoldReason,
                    LocationState, Severity)

EVENT_SCHEMA_VERSION = 1
"""사건 본문 `schemaVersion`(개발 publish API event 필드와 같은 값)."""

CLAIMS_TEXT = "등록 안경 모델과 비슷한 BLE 광고 송신원. 촬영·AI 사용·부정행위 판단 아님"
REVISION_MAX = 2**31 - 1  # DB revision INTEGER


def iso_ms(ms: int | None) -> str | None:
    """UTC epoch ms → `YYYY-MM-DDTHH:MM:SS.mmmZ`. None 은 None."""
    if ms is None:
        return None
    t = dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class SeatCandidate:
    """사건 좌석 후보. `seat_id` = 서비스 배치 seatId, `score` = HMM 사후확률(보정 안 됨)."""

    seat_id: str
    seat_label: str | None
    score: float

    def to_dict(self) -> dict:
        return {"seatId": self.seat_id, "seatLabel": self.seat_label, "score": float(self.score)}


@dataclass(frozen=True)
class EventDetection:
    """`analysis.detection`. `max_raw_score` 는 보정 전 점수 최댓값."""

    model_id: str
    bundle_id: str
    max_raw_score: float | None
    alert_started_ms: int | None
    model_version: str | None = None
    score_type: str = SCORE_TYPE_LGBM

    def to_dict(self) -> dict:
        return {"modelId": self.model_id, "modelVersion": self.model_version, "bundleId": self.bundle_id,
                "scoreType": self.score_type, "maxRawScore": self.max_raw_score,
                "alertStartedAt": iso_ms(self.alert_started_ms)}


@dataclass(frozen=True)
class EventLocation:
    """`analysis.location`. `state` 가 사건 `seatCandidates` null/[]/목록 규칙을 정한다."""

    state: LocationState
    threshold: float | None = None
    n_sensors_recent: int = 0
    clock_source: ClockSource | None = None
    fpmap_id: str | None = None
    hold_reason: HoldReason | None = None
    posterior_type: str = POSTERIOR_TYPE_HMM

    def to_dict(self) -> dict:
        return {"state": self.state.value, "holdReason": self.hold_reason.value if self.hold_reason else None,
                "posteriorType": self.posterior_type, "threshold": self.threshold,
                "nSensorsRecent": self.n_sensors_recent,
                "clockSource": self.clock_source.value if self.clock_source else None, "fpmapId": self.fpmap_id}


@dataclass(frozen=True)
class OutboundEvent:
    """분석 → 서비스 사건 1건(트랙 1개의 한 revision).

    - `revision`: 트랙별 단조 증가(1 이상, INTEGER 범위). 서버는 더 높은 revision 만 반영한다.
    - `message`: 사용자 표시 문구(없으면 None). 개발 대체 구현이면 그 사실을 적는다.
    """

    session_id: str
    source_event_id: str
    revision: int
    room_id: str
    severity: Severity
    signal_key: str
    first_observed_ms: int
    last_observed_ms: int
    seat_candidates: tuple[SeatCandidate, ...] | None
    detection: EventDetection
    location: EventLocation
    data_kind: DataKind
    message: str | None = None

    def __post_init__(self):
        for name in ("session_id", "source_event_id", "room_id", "signal_key"):
            v = getattr(self, name)
            if not isinstance(v, str) or not v:
                raise ContractViolation(f"{name} 는 비어 있지 않은 문자열이어야 합니다")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) \
                or not (1 <= self.revision <= REVISION_MAX):
            raise ContractViolation("revision 은 1..2^31-1 정수")
        if self.last_observed_ms < self.first_observed_ms:
            raise ContractViolation("lastObservedAt < firstObservedAt")
        if self.seat_candidates is not None:
            object.__setattr__(self, "seat_candidates", tuple(self.seat_candidates))
        st = self.location.state
        sc = self.seat_candidates
        if st is LocationState.UNAVAILABLE and sc is not None:
            raise ContractViolation("UNAVAILABLE 은 seatCandidates=null")
        if st is LocationState.HOLD and sc != ():
            raise ContractViolation("HOLD 는 seatCandidates=[]")
        if st in (LocationState.CONFIRMED, LocationState.PRESUMED_CONNECTED) and not sc:
            raise ContractViolation(f"{st.value} 는 seatCandidates 1개 이상")

    def path(self) -> str:
        """콜백 경로(경로 조각은 URL 인코딩)."""
        q = urllib.parse.quote
        return f"/internal/v1/sessions/{q(self.session_id, safe='')}/events/{q(self.source_event_id, safe='')}"

    def to_dict(self) -> dict:
        return {
            "schemaVersion": EVENT_SCHEMA_VERSION,
            "revision": self.revision,
            "roomId": self.room_id,
            "severity": self.severity.value,
            "signalKey": self.signal_key,
            "firstObservedAt": iso_ms(self.first_observed_ms),
            "lastObservedAt": iso_ms(self.last_observed_ms),
            "seatCandidates": None if self.seat_candidates is None else [c.to_dict() for c in self.seat_candidates],
            "message": self.message,
            "analysis": {
                "pipeline": SCHEMA_VERSION,
                "detection": self.detection.to_dict(),
                "location": self.location.to_dict(),
                "dataKind": self.data_kind.value,
                "claims": CLAIMS_TEXT,
            },
        }

    def to_json(self) -> str:
        """요청 본문 JSON(UTF-8 문자열, 키 순서 고정). 같은 사건·revision 이면 같은 바이트(멱등 재전송)."""
        return json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
