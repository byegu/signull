"""구성요소 경계(Protocol). 구현 세션: ObservationSource=I1(ingest), Detector=I2, Locator=I3, ContextProvider·EventSink=I4.

공통 규칙
- 준비 여부는 `ready` 와 `not_ready_reason`(사람이 읽는 짧은 이유, 비밀·토큰 없음)으로 알린다.
  미준비 구성요소는 다른 규칙으로 몰래 대체하지 않는다.
- 시각 인자는 모두 t_obs 기준 UTC epoch ms(int).
- 관측 목록은 `t_obs_ms` 오름차순.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Protocol, Sequence, runtime_checkable

from .events import OutboundEvent
from .types import DetectionResult, IngestStats, LocationResult, Observation, RoomContext, Track

if TYPE_CHECKING:  # 실행 시 import 하지 않음(계약은 bledetect.alert 에 의존하지 않는다)
    from bledetect.alert import AlertParams


@runtime_checkable
class ObservationSource(Protocol):
    """수집부(I1). MQTT 를 받아 고사실별·송신원별 관측 버퍼를 유지한다. 수집은 별도 스레드이며 소비자에 막히지 않는다.

    소비자(엔진)는 1 s 틱마다 `watermark_ms` 이하의 창 끝 E 를 처리하고 `mark_processed` 로 알린다.
    그보다 늦게 도착한 관측은 버퍼에 들어가되 `late_obs` 로 센다(탐지 창은 다시 만들지 않음, HMM 은 다음 틱에 반영).
    """

    def start(self) -> None:
        """수신 스레드 시작(즉시 반환)."""

    def stop(self, timeout: float | None = None) -> None:
        """수신 중지, 스레드 종료 대기."""

    @property
    def ready(self) -> bool:
        """브로커 연결·구독 완료. 관측이 없는 것은 미준비가 아니다."""

    @property
    def not_ready_reason(self) -> str | None: ...

    def rooms(self) -> list[str]:
        """관측이 버퍼에 있는 room_session_id 목록."""

    def t0_ms(self, room_session_id: str) -> int | None:
        """고사실 엔진 시간축 원점(그 고사실 첫 관측 t_obs_ms). 특징기 `t_aligned_ms = t_obs_ms − t0`."""

    def watermark_ms(self, room_session_id: str) -> int | None:
        """처리해도 되는 창 끝 상한(UTC): max(t_host_ms) − lateness. 관측이 없으면 None."""

    def mark_processed(self, room_session_id: str, end_ms: int) -> None:
        """엔진이 창 끝 end_ms 까지 처리했음을 알린다(이후 도착한 t_obs ≤ end_ms 관측 = late)."""

    def window(self, room_session_id: str, start_ms: int, end_ms: int) -> list[Observation]:
        """start_ms < t_obs_ms ≤ end_ms 인 그 고사실 관측 전체(모든 송신원)."""

    def source_obs(self, room_session_id: str, src_key: str, since_ms: int) -> list[Observation]:
        """한 송신원의 since_ms 초과 관측(위치 계산용). 다른 송신원·다른 고사실 관측은 섞이지 않는다."""

    def stats(self) -> IngestStats: ...


@runtime_checkable
class Detector(Protocol):
    """탐지기(I2). 번들(model.txt·detector.json·featurizer.json·alert.json·bundle_manifest.json)을 검증 후 로드한다.

    `predict` 는 k-of-n 을 적용하지 않은 창별 결과(alert_state=NONE)를 돌려준다. 미준비면 NotReadyError.
    """

    @classmethod
    def load(cls, bundle_dir: Path, expected_sha256: str | None = None) -> "Detector":
        """번들 로드. 검증 실패는 예외 대신 ready=False·not_ready_reason 으로 남겨도 된다."""

    @property
    def ready(self) -> bool: ...

    @property
    def not_ready_reason(self) -> str | None: ...

    @property
    def bundle_id(self) -> str | None: ...

    @property
    def alert_params(self) -> "AlertParams":
        """(gp-1.1) 읽기 전용. 번들 alert.json 의 k-of-n 규칙 = `bledetect.alert.AlertParams`
        (k, n, release_after_n, gap_release_ms, merge_gap_ms, hop_ms). 트랙 관리자가 AlertTracker 에 넘긴다.
        미준비면 NotReadyError."""

    def describe(self) -> dict:
        """bundle_id·model_id·model_version·feature_schema_sha256·thresholds·window_cfg 등(비밀·토큰 없음)."""

    def predict(self, room_session_id: str, observations: Sequence[Observation], window_end_ms: int,
                t0_ms: int) -> list[DetectionResult]:
        """창 끝 window_end_ms 에서 송신원별 결과. observations 는 그 창(+tsl 여유)을 덮는 버퍼 관측."""


@runtime_checkable
class Locator(Protocol):
    """자리 추정기(I3). 맵(fpmap-1)을 고사실 문맥과 대조해 로드하고 트랙별 판정을 낸다.

    맵 없음·불일치면 모든 판정이 UNAVAILABLE. 트랙별 이전 상태(마지막 CONFIRMED 자리 등)는 구현이 보관한다.
    """

    @classmethod
    def load(cls, fpmap_path: Path | None, room: RoomContext) -> "Locator": ...

    @property
    def ready(self) -> bool: ...

    @property
    def not_ready_reason(self) -> str | None: ...

    def decide(self, track: Track, observations: Sequence[Observation], t_decision_ms: int) -> LocationResult:
        """observations = 그 트랙 송신원의 lookback 관측(`ObservationSource.source_obs`)."""

    def forget(self, track_id: str) -> None:
        """만료된 트랙 상태를 버린다."""


@runtime_checkable
class ContextProvider(Protocol):
    """세션 문맥(I4). 현재는 정적 설정 구현만(명시적으로 설정해야 동작). START/STOP 명령 수신부는 미정."""

    def rooms(self) -> list[RoomContext]:
        """현재 진행 중으로 설정된 고사실 문맥."""

    def resolve(self, observer_id: str, gateway_id: str) -> RoomContext | None:
        """수신기(+게이트웨이) → 고사실 문맥. 배정 없음이면 None(수집부가 unknown_receiver 로 셈)."""


@runtime_checkable
class EventSink(Protocol):
    """사건 전송(I4). `submit` 은 막히지 않는다(송신함에 넣고 반환). 트랙별 최신 1건만 유지·재시도."""

    @property
    def ready(self) -> bool: ...

    @property
    def not_ready_reason(self) -> str | None: ...

    def submit(self, event: OutboundEvent) -> None: ...

    def stats(self) -> dict: ...

    def close(self, timeout: float | None = None) -> None: ...
