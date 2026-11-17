"""glasspipe 공통 오류 타입과 입력 거부 이유 코드(gp-1).

- 입력(MQTT 묶음·줄) 오류는 예외로 프로세스를 멈추지 않는다. 수집부는 `RejectReason` 별로 세고 버린다.
- 로딩·설정 오류(모델 번들, 맵, 세션 문맥)는 해당 구성요소를 미준비(`ready=False`)로 두고 이유를 health 에 남긴다.
- 오류 메시지에 토큰(`device_token`/`src_key`) 원문·비밀값·관측 내용을 넣지 않는다.
"""
from __future__ import annotations

from enum import Enum


class RejectReason(str, Enum):
    """수집부가 묶음·줄을 버린 이유. 값은 계수 키·로그에 그대로 쓴다(01 문서 §4.11, §7.1 F6·F7)."""

    UNKNOWN_TOPIC = "unknown_topic"                    # 토픽이 signull/{env}/v1/gw/{id}/up 형식이 아니거나 env 다름
    BAD_JSON = "bad_json"                              # UTF-8 JSON 객체가 아님
    BAD_VERSION = "bad_version"                        # 페이로드 v != 1
    TOPIC_PAYLOAD_MISMATCH = "topic_payload_mismatch"  # 토픽 gatewayId != payload.gateway_id
    BAD_ENVELOPE = "bad_envelope"                      # 필수 묶음 필드 누락·형식 오류(gw_boot_id, seq, items …)
    BAD_DATA_KIND = "bad_data_kind"                    # LIVE/REPLAY/SYNTHETIC 밖
    DUPLICATE_BATCH = "duplicate_batch"                # (gateway_id, gw_boot_id, seq) 재수신
    BAD_ITEM = "bad_item"                              # items 원소가 객체가 아님·obs 본문 형식 오류
    BAD_TIME = "bad_time"                              # t_dev_ms 누락·음수, t_host_ms 누락
    BAD_TOKEN = "bad_token"                            # device_token 이 소문자 hex 16자가 아님
    BAD_RECEIVER = "bad_receiver"                      # observer_id 누락·형식 오류
    FORBIDDEN_KEY = "forbidden_key"                    # 금지 키·MAC 형태 값(Iot/tools/aiglass/schema.py 규칙)
    DUPLICATE_LINE = "duplicate_line"                  # 줄 키 (gateway_id, record_file, 줄 번호) 겹침
    EXACT_DUP = "exact_dup"                            # 같은 수신기·토큰·t_dev_ms·내용·RSSI 반복 보고
    STALE_BACKLOG = "stale_backlog"                    # t_server − t_host > backlog 상한(기본 120 s)
    UNKNOWN_RECEIVER = "unknown_receiver"              # 세션 문맥에 배정되지 않은 수신기
    QUEUE_DROP = "queue_drop"                          # 제한 큐가 차서 drop_oldest 로 버린 메시지
    SOURCE_LIMIT = "source_limit"                      # 송신원 수·관측 수 상한 초과로 가장 오래 조용한 송신원 관측을 버림
    INTERNAL_ERROR = "internal_error"                  # 처리 중 예상 못한 예외(메시지 단위로 버리고 계속)


class GlasspipeError(Exception):
    """glasspipe 오류의 공통 부모."""


class ContractViolation(GlasspipeError, ValueError):
    """계약 타입의 값 규칙(필수 필드, 상태별 null 규칙 등)을 어겼다. 코드 결함으로 본다."""


class InputRejected(GlasspipeError):
    """외부 입력 하나를 버려야 함. 수집부 내부에서 잡아 `reason` 별로 센다(밖으로 전파하지 않음)."""

    def __init__(self, reason: RejectReason, detail: str | None = None):
        super().__init__(reason.value if detail is None else f"{reason.value}: {detail}")
        self.reason = reason
        self.detail = detail


class NotReadyError(GlasspipeError):
    """구성요소가 준비되지 않아 요청을 처리할 수 없다(모델 미검증, MQTT 미연결, 맵 불일치 등)."""

    def __init__(self, component: str, reason: str):
        super().__init__(f"{component} not ready: {reason}")
        self.component = component
        self.reason = reason


class BundleValidationError(GlasspipeError):
    """탐지 모델 번들 검증 실패(해시·특징 스키마·금지 특징·버전). 탐지기는 `ready=False` 로 남는다."""


class FpmapValidationError(GlasspipeError):
    """위치 맵 검증 실패(형식·해시·세션 구성 불일치). 해당 고사실 위치는 `UNAVAILABLE`."""


class ContextError(GlasspipeError):
    """세션 문맥(정적 설정 등) 로딩·검증 실패."""


class ConfigError(GlasspipeError):
    """설정값(환경변수 등) 누락·형식 오류. 시작 단계에서 거부한다."""


class SinkError(GlasspipeError):
    """사건 전송 계층 오류(재시도 대상 여부는 sink 구현이 판정)."""
