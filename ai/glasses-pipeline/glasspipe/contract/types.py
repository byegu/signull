"""gp-1 공통 값 타입: 열거형, 정규 관측(Observation), 세션 문맥, 탐지·트랙·위치 결과, 수집 통계.

시각 규칙(01 문서 §4.1)
- 모든 `*_ms` 는 정수 ms. 이름에 `dev` 가 붙은 것만 수신기 부팅 후 상대 ms 이고, 나머지는 UTC epoch ms.
- `t_host_ms`: 게이트웨이(노트북)가 데이터그램을 받은 시각. **측정 시각의 근거**.
- `t_server_ms`: 분석기가 MQTT 메시지를 받은 시각. 지연 측정·backlog 판정에만 쓰고 탐지·위치 계산에 쓰지 않는다.
- `t_obs_ms`: 시계 정렬로 추정한 측정 시각(UTC). 탐지 창·위치 판정 시간축은 모두 이것을 쓴다.
- 특징기 입력 `t_aligned_ms = t_obs_ms − t0`(고사실 엔진의 첫 관측 시각 t0). `Observation.buf_row(t0)` 가 만든다.

null 규칙: 결측은 None(채우지 않음). 빈 문자열은 None 으로 정규화(bledetect.adapter._s 규칙).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from .errors import ContractViolation

CONTRACT_VERSION = "gp-1.1"
"""코드 계약(타입·Protocol) 버전. gp-1.1: Detector.alert_params 추가(V1 D-03). 사건 와이어 형식은 바뀌지 않음."""

SCHEMA_VERSION = "gp-1"
"""파이프라인 계약 버전. 사건 `analysis.pipeline` 에 넣는다. 변경은 메인 조정을 거쳐 gp-1.x 로 올린다."""

MQTT_PAYLOAD_VERSION = 1
"""센서 MQTT `up` 페이로드 `v`(docs/sensor-mqtt-contract.md §3). 다르면 묶음을 버린다."""

SCORE_TYPE_LGBM = "uncalibrated_lgbm_prob"
"""LightGBM 탐지 점수 종류. 보정 전 점수이며 확률·신뢰도로 부르지 않는다."""

POSTERIOR_TYPE_HMM = "hmm_seat_posterior_uncalibrated"
"""HMM 자리 사후확률 종류. 모델 내부 확률(보정 안 됨). 탐지 점수와 같은 척도로 비교하지 않는다."""

GLASSES_CLASS = "GLASSES-X01ULTRA"
OTHER_CLASS = "OTHER"
ABSTAIN_CLASS = "ABSTAIN"

# bledetect.features.OBS_INPUT_COLUMNS + stream.BUF_COLUMNS 추가 열과 같은 순서(시험으로 대조).
OBS_INPUT_COLUMNS: tuple[str, ...] = (
    "t_aligned_ms", "src_key", "receiver_id", "pdu_type", "company_id", "service_uuids",
    "tx_power_dbm", "addr_kind", "adv_props", "adv_len", "ad_types", "flags", "mfg_len",
    "primary_phy", "secondary_phy", "rssi_dbm", "is_exact_dup")
BUF_COLUMNS: tuple[str, ...] = OBS_INPUT_COLUMNS + ("t_rx_dev_ms", "t_host_ms", "name_pattern_id", "session_id")
"""특징기(`Featurizer.transform_at`) 입력 표의 열. `bledetect.stream.BUF_COLUMNS` 와 같다."""


class ClockSource(str, Enum):
    """관측 시각 정렬 근거. 운영 노트북은 SYNC 를 보내지 않으므로 ENVELOPE 가 기본."""

    SYNC = "sync"          # sync 표본 ≥3: min(t_dev − t_ref)
    ENVELOPE = "envelope"  # 지금까지의 max(t_dev − t_host) 상한 포락선(누적 추정, 초반 오차 가능)


class DataKind(str, Enum):
    """MQTT `data_kind`. 사건 `analysis.dataKind` 로 전달."""

    LIVE = "LIVE"
    REPLAY = "REPLAY"
    SYNTHETIC = "SYNTHETIC"


class PredClass(str, Enum):
    """창 단위 탐지 판정. ABSTAIN = 보류(t_lo ≤ score < t_hi). 보류는 음성이 아니다."""

    GLASSES = GLASSES_CLASS
    OTHER = OTHER_CLASS
    ABSTAIN = ABSTAIN_CLASS


class AlertState(str, Enum):
    """k-of-n 경보 상태(bledetect.alert.AlertTracker 규칙: 3/5 시작, 연속 비후보 5 또는 공백 > 30 s 해제)."""

    NONE = "NONE"
    ACTIVE = "ACTIVE"
    RELEASED = "RELEASED"


class LocationState(str, Enum):
    """자리 판정 상태(01 문서 §4.7)."""

    CONFIRMED = "CONFIRMED"                    # max p ≥ 임계 이고 최근 horizon 관측 센서 ≥ min_sensors
    HOLD = "HOLD"                              # 조건 미달(사유는 HoldReason)
    PRESUMED_CONNECTED = "PRESUMED_CONNECTED"  # 한 번 이상 확정 뒤 관측이 gap 넘게 끊김 → 폰 연결 **추정**
    UNAVAILABLE = "UNAVAILABLE"                # 맵 없음·세션 구성 불일치 → 위치 미산출


class HoldReason(str, Enum):
    """HOLD 사유."""

    FEW_SENSORS = "few_sensors"
    BELOW_THRESHOLD = "below_threshold"
    CLOCK_UNALIGNED = "clock_unaligned"
    SIGNAL_LOST_UNCONFIRMED = "signal_lost_unconfirmed"


class Severity(str, Enum):
    """서비스 사건 severity(backend EventStore 허용값). 대응 규칙은 미정 — 잠정: 경보 ACTIVE=SUSPICIOUS, HIGH 미사용."""

    INFO = "INFO"
    SUSPICIOUS = "SUSPICIOUS"
    HIGH = "HIGH"


class TrackEventKind(str, Enum):
    """트랙 수명 이벤트(01 문서 §5)."""

    CREATED = "CREATED"                # (room_session_id, src_key) 경보가 처음 ACTIVE
    ALERT_ACTIVE = "ALERT_ACTIVE"      # 해제 뒤 같은 트랙에서 다시 ACTIVE
    ALERT_RELEASED = "ALERT_RELEASED"  # AlertTracker 해제
    EXPIRED = "EXPIRED"                # 마지막 관측 후 track_ttl 경과 또는 세션 종료. 같은 토큰 재등장 = 새 트랙


def _req_str(name: str, v: Any) -> None:
    if not isinstance(v, str) or not v:
        raise ContractViolation(f"{name} 는 비어 있지 않은 문자열이어야 합니다")


def _req_int(name: str, v: Any, allow_none: bool = False) -> None:
    if v is None and allow_none:
        return
    if isinstance(v, bool) or not isinstance(v, int):
        raise ContractViolation(f"{name} 는 정수여야 합니다")


# ---------------------------------------------------------------- 세션 문맥

@dataclass(frozen=True)
class RoomContext:
    """고사실 1개의 진행 세션 문맥. 수집부 라우팅(observer → room)과 맵 대조의 기준.

    - `session_id`: 서비스 시험 세션 ID(사건 콜백 경로 `{sessionId}`).
    - `room_id`: 서비스 고사실 ID(사건 `roomId`).
    - `sensor_uids`: 이 고사실에 배정된 수신기 `node_uid`(= `observer_id`). 비어 있으면 라우팅하지 않는다.
    - `gateway_ids`: 비어 있지 않으면 이 게이트웨이에서 온 관측만 받는다(같은 수신기 ID 가 다른 노트북에서 오는 것 방지).
    - `layout_version`·`fpmap_id`: 위치 맵 대조용. None = 미정 → 위치 UNAVAILABLE.
    - 문맥 획득(START/STOP 명령)은 미정이며 현재는 정적 설정만 쓴다(00-decisions).
    """

    session_id: str
    room_id: str
    sensor_uids: tuple[str, ...]
    gateway_ids: tuple[str, ...] = ()
    layout_version: int | None = None
    fpmap_id: str | None = None
    data_kind: DataKind | None = None

    def __post_init__(self):
        _req_str("session_id", self.session_id)
        _req_str("room_id", self.room_id)
        object.__setattr__(self, "sensor_uids", tuple(self.sensor_uids))
        object.__setattr__(self, "gateway_ids", tuple(self.gateway_ids))

    @property
    def room_session_id(self) -> str:
        """송신원 묶음·엔진 키. 다른 고사실·세션 관측은 같은 토큰이어도 섞지 않는다."""
        return f"{self.session_id}/{self.room_id}"


# ---------------------------------------------------------------- 정규 관측

@dataclass(frozen=True, slots=True)
class Observation:
    """BLE 관측 1건(정규화·시계 정렬·라우팅 완료). 열 이름은 bledetect `SessionContext.obs_row` 와 같다.

    - `rssi_dbm`: dBm 정수. 탐지 모델 입력 아님(use_rssi=false), 위치(HMM)만 쓴다.
    - `name_pattern_id`: 정답 근거 필드. 탐지 특징으로 쓰지 않는다.
    - `src_key`: 수신기 HMAC 토큰(소문자 hex 16자). 로그·사건에 원문을 남기지 않는다.
    - 라우팅 전에는 `session_id`/`room_id` 가 None 일 수 있다. 버퍼에 들어가는 관측은 반드시 채워져 있다.
    """

    receiver_id: str
    src_key: str
    t_host_ms: int
    t_obs_ms: int
    t_server_ms: int
    clock_source: ClockSource
    gateway_id: str
    data_kind: DataKind
    boot_id: str | None = None
    t_rx_dev_ms: int | None = None
    rssi_dbm: int | None = None
    pdu_type: str | None = None
    company_id: str | None = None
    service_uuids: str | None = None
    tx_power_dbm: int | None = None
    addr_kind: str | None = None
    adv_props: str | None = None
    adv_len: int | None = None
    ad_types: str | None = None
    flags: str | None = None
    mfg_len: int | None = None
    primary_phy: str | None = None
    secondary_phy: str | None = None
    channel: int | None = None
    name_pattern_id: str | None = None
    session_id: str | None = None
    room_id: str | None = None

    @property
    def room_session_id(self) -> str | None:
        if self.session_id is None or self.room_id is None:
            return None
        return f"{self.session_id}/{self.room_id}"

    def buf_row(self, t0_ms: int) -> dict:
        """특징기 입력 행(`BUF_COLUMNS` 키). `t_aligned_ms = t_obs_ms − t0_ms`, `session_id` = room_session_id."""
        return {
            "t_aligned_ms": self.t_obs_ms - t0_ms, "src_key": self.src_key, "receiver_id": self.receiver_id,
            "pdu_type": self.pdu_type, "company_id": self.company_id, "service_uuids": self.service_uuids,
            "tx_power_dbm": self.tx_power_dbm, "addr_kind": self.addr_kind, "adv_props": self.adv_props,
            "adv_len": self.adv_len, "ad_types": self.ad_types, "flags": self.flags, "mfg_len": self.mfg_len,
            "primary_phy": self.primary_phy, "secondary_phy": self.secondary_phy, "rssi_dbm": self.rssi_dbm,
            "is_exact_dup": False, "t_rx_dev_ms": self.t_rx_dev_ms, "t_host_ms": self.t_host_ms,
            "name_pattern_id": self.name_pattern_id, "session_id": self.room_session_id,
        }


def to_buf_frame(observations, t0_ms: int):
    """관측 목록 → pandas DataFrame(`BUF_COLUMNS` 순서). 특징기 `transform_at` 에 그대로 넣는다."""
    import pandas as pd

    return pd.DataFrame([o.buf_row(t0_ms) for o in observations], columns=list(BUF_COLUMNS))


# ---------------------------------------------------------------- 탐지·트랙

@dataclass(frozen=True)
class DetectionResult:
    """(room_session_id, src_key) 의 창 1개 탐지 결과.

    - `window_end_ms`: 창 끝 시각(t_obs 기준 UTC epoch ms).
    - `raw_score`: 보정 전 점수(`score_type` 명시). 확률·신뢰도로 표시하지 않는다.
    - `pred_class=ABSTAIN` 은 보류이며 음성이 아니다. 관측이 없는 시간에는 결과 자체가 없다(투표에 넣지 않음).
    - `alert_state`: k-of-n 적용 결과. 탐지기 원시 출력에서는 NONE, 트랙 단계가 채운다.
    - 주장 범위: 등록 안경 모델(X01 ULTRA 1종)과 광고 모양이 닮은 송신원. 촬영·AI 사용·부정행위 판단 아님.
    """

    room_session_id: str
    src_key: str
    window_end_ms: int
    n_obs: int
    n_receivers: int
    pred_class: PredClass
    raw_score: float
    model_id: str
    model_version: str
    bundle_id: str
    score_type: str = SCORE_TYPE_LGBM
    alert_state: AlertState = AlertState.NONE

    def __post_init__(self):
        _req_str("room_session_id", self.room_session_id)
        _req_str("src_key", self.src_key)
        _req_int("window_end_ms", self.window_end_ms)
        if not isinstance(self.pred_class, PredClass):
            raise ContractViolation("pred_class 는 PredClass 여야 합니다")
        if not isinstance(self.raw_score, (int, float)) or isinstance(self.raw_score, bool) \
                or not math.isfinite(self.raw_score):
            raise ContractViolation("raw_score 는 유한한 실수여야 합니다")
        _req_str("score_type", self.score_type)


@dataclass(frozen=True)
class Track:
    """경보가 켜진 송신원 트랙. `track_id` = `trk-<UUIDv4>`(불투명). 서비스에는 src_key 를 보내지 않는다.

    - `first_obs_ms`: 트랙 생성 시점 기준 위치 계산에 쓰는 가장 이른 관측(버퍼 최대 lookback 안).
    - `alert_started_ms`: 현재(또는 마지막) 경보 시작 창 끝 시각.
    - `expired=True` 이면 더 갱신하지 않는다. 같은 키가 다시 오면 새 track_id.
    """

    track_id: str
    room_session_id: str
    src_key: str
    session_id: str
    room_id: str
    created_ms: int
    first_obs_ms: int
    last_obs_ms: int
    alert_state: AlertState
    alert_started_ms: int | None = None
    max_raw_score: float | None = None
    revision: int = 0
    expired: bool = False

    def __post_init__(self):
        if not isinstance(self.track_id, str) or not self.track_id.startswith("trk-"):
            raise ContractViolation("track_id 는 'trk-' 로 시작해야 합니다")
        _req_str("room_session_id", self.room_session_id)
        _req_int("revision", self.revision)
        if self.revision < 0:
            raise ContractViolation("revision 은 0 이상")

    @property
    def signal_key(self) -> str:
        """서비스 사건 signalKey(제안: `ble:<track_id>`)."""
        return "ble:" + self.track_id


@dataclass(frozen=True)
class TrackEvent:
    """트랙 상태 변화 1건. `t_ms` 는 t_obs 기준 UTC."""

    kind: TrackEventKind
    track: Track
    t_ms: int


# ---------------------------------------------------------------- 위치

@dataclass(frozen=True)
class SeatRef:
    """맵 자리와 서비스 배치 자리의 대응. `layout_seat_id` = 서비스 seatId, `seat_label` = 화면 표기."""

    fp_seat_id: str
    layout_seat_id: str | None
    seat_label: str | None


@dataclass(frozen=True)
class SeatPosterior:
    """자리 1개의 HMM 사후확률 p ∈ [0, 1](보정 안 됨)."""

    seat: SeatRef
    p: float

    def __post_init__(self):
        if not isinstance(self.p, (int, float)) or not (0.0 <= float(self.p) <= 1.0):
            raise ContractViolation("p 는 0..1")


@dataclass(frozen=True)
class LocationResult:
    """트랙 1개의 자리 판정.

    상태별 규칙(위반 시 ContractViolation):
    - CONFIRMED: `seat` = argmax 자리(필수), `hold_reason` None.
    - PRESUMED_CONNECTED: `seat` = 마지막 CONFIRMED 자리(필수). "신호가 끊겨 폰 연결로 추정" — 전원 끔·퇴실과 구분 불가.
    - HOLD: `seat` None, `hold_reason` 필수.
    - UNAVAILABLE: `seat` None, `seat_posterior` 비어 있음, `fpmap_id` 는 None 가능.
    `seat_posterior` 는 탐지 `raw_score` 와 곱하거나 비교하지 않는다(`posterior_type` 참조).
    """

    track_id: str
    t_decision_ms: int
    state: LocationState
    last_obs_ms: int | None = None
    seat: SeatRef | None = None
    seat_posterior: tuple[SeatPosterior, ...] = ()
    hold_reason: HoldReason | None = None
    n_sensors_recent: int = 0
    n_events_window: int = 0
    clock_source: ClockSource | None = None
    fpmap_id: str | None = None
    threshold: float | None = None
    posterior_type: str = POSTERIOR_TYPE_HMM

    def __post_init__(self):
        object.__setattr__(self, "seat_posterior", tuple(self.seat_posterior))
        s = self.state
        if not isinstance(s, LocationState):
            raise ContractViolation("state 는 LocationState 여야 합니다")
        if s in (LocationState.CONFIRMED, LocationState.PRESUMED_CONNECTED):
            if self.seat is None:
                raise ContractViolation(f"{s.value} 는 seat 가 필요합니다")
            if self.hold_reason is not None:
                raise ContractViolation("hold_reason 은 HOLD 에서만")
        elif s is LocationState.HOLD:
            if self.seat is not None or self.hold_reason is None:
                raise ContractViolation("HOLD 는 seat=None, hold_reason 필수")
        else:
            if self.seat is not None or self.seat_posterior or self.hold_reason is not None:
                raise ContractViolation("UNAVAILABLE 은 seat·posterior·hold_reason 이 비어야 합니다")


# ---------------------------------------------------------------- 수집 통계

@dataclass(frozen=True)
class IngestStats:
    """수집부 상태 스냅샷(health·로그용). 토큰·관측 내용은 담지 않는다.

    - `counts`: RejectReason 값·기타 계수 키 → 누적 개수.
    - `last_obs_ms`: 마지막으로 받아들인 관측의 t_obs_ms(UTC). 없으면 None. 관측 없음은 not-ready 가 아니다.
    - `queue_depth`/`queue_max`: 수신 제한 큐 깊이/상한. `dropped` = drop_oldest 로 버린 메시지 수.
    """

    connected: bool
    messages_in: int
    items_in: int
    obs_accepted: int
    dropped: int
    parse_errors: int
    late_obs: int
    queue_depth: int
    queue_max: int
    buffered_obs: int
    sources: int
    rooms: int
    last_obs_ms: int | None
    last_message_server_ms: int | None
    counts: Mapping[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__ if k != "counts"}
        d["counts"] = dict(self.counts)
        return d
