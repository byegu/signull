"""gp-1 공통 계약(코드 계약 gp-1.1: Detector.alert_params 추가, 사건 와이어 형식 gp-1 유지)(단일 소유: I1). 다른 세션은 여기서 import 만 하고, 변경은 메인을 거쳐 gp-1.x 로 올린다.

근거: docs/glasses-pipeline/01-pipeline-design.md §4, 00-decisions.md.
"""
from .errors import (BundleValidationError, ConfigError, ContextError, ContractViolation, FpmapValidationError,
                     GlasspipeError, InputRejected, NotReadyError, RejectReason, SinkError)
from .events import (CLAIMS_TEXT, EVENT_SCHEMA_VERSION, EventDetection, EventLocation, OutboundEvent, SeatCandidate,
                     iso_ms)
from .interfaces import ContextProvider, Detector, EventSink, Locator, ObservationSource
from .types import (ABSTAIN_CLASS, BUF_COLUMNS, CONTRACT_VERSION, GLASSES_CLASS, MQTT_PAYLOAD_VERSION, OBS_INPUT_COLUMNS, OTHER_CLASS,
                    POSTERIOR_TYPE_HMM, SCHEMA_VERSION, SCORE_TYPE_LGBM, AlertState, ClockSource, DataKind,
                    DetectionResult, HoldReason, IngestStats, LocationResult, LocationState, Observation, PredClass,
                    RoomContext, SeatPosterior, SeatRef, Severity, Track, TrackEvent, TrackEventKind, to_buf_frame)

__all__ = [n for n in dir() if not n.startswith("_")]
