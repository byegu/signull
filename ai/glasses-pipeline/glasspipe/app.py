"""분석기 조립·엔진·상태 HTTP(I4).

흐름(01 §2): 수집(I1, 자체 스레드) → 메인 루프 1 s 틱(고사실별 창 끝 E 결정, 탐지 작업 생성) → 탐지 큐(제한, drop_oldest)
→ 추론 워커: detect(I2) → track(I2) → locate(I3, 트랙이 있는 송신원만, 버퍼에서 그 src_key 관측만 꺼냄) → 사건 생성 → sink(I4).

- 수집은 추론·전송에 막히지 않는다. 메인 루프도 추론을 기다리지 않는다(큐에 넣고 다음 고사실로).
- 장애 구분: ingest(브로커·수집) / inference(번들 미준비·추론 예외·정체) / sink(전송) / context(문맥 파일).
- /healthz = 메인 루프 하트비트(멈추면 503, 오래 멈추면 프로세스 종료). /readyz = 탐지 번들 검증 + MQTT + sink.
  관측 없음·문맥 없음·맵 없음은 ready 에 영향 없음(맵 없음 → 위치 UNAVAILABLE).
- 로그는 구조적 JSON 한 줄. src_key·토큰·비밀값은 남기지 않는다.
- 서버 1세션 보정(S15P31B104-240, 기본 꺼짐): `Engine.calib`(glasspipe.calibrate)이 켜지면 메인 루프가 보정 중 고사실 관측을
  기록하고(그 고사실 사건 전송은 멈춤), 활성 보정 맵이 있는 (고사실, 배치버전)의 문맥 fpmap_id 를 그 맵으로 바꾼다 —
  문맥이 바뀌면 기존 'reconfigure' 경로로 맵을 다시 읽어 재시작 없이 교체된다. 보정 HTTP 는 `POST /calibration/...`(Bearer).

revision 정책(01 §4.8·§4.9, V1 D-05)
- revision 은 트랙 관리자(I2, SQLite)가 소유한다. 엔진은 **실제로 보낼 사건 내용이 바뀌었을 때만** `bump_revision` 을 부른다
  (이 프로세스에서 막 CREATED 된 트랙의 첫 전송은 트랙 revision 1 그대로). 재시작해도 줄지 않는다.
- 보냄 = (a) 상태 변화(severity·위치 상태·HOLD 사유·대표 자리·경보 시작·메시지 등 `state_fingerprint`) → 즉시,
  (b) 같은 상태에서 내용(lastObservedAt·점수 등)만 바뀜 → 트랙마다 최대 `sink_update_interval_s`(10 s)에 1번(하트비트).
- 내용이 그대로인 틱, 10 s 안의 같은 상태 틱은 보내지 않고 revision 도 올리지 않는다(`events_unchanged`·`events_suppressed`).
- sink 의 빈도 제한·revision 합침은 같은 규칙의 안전망이다. 트랙 관리자에 bump_revision 이 없으면 RevisionStore(SQLite) 사용.

다른 세션 모듈 연결은 아래 "연결점" 절(`default_components`) 한 곳에만 둔다. 트랙 관리자(I2 `TrackManager`)는 계약
Protocol 이 없어 `TrackerLike` 로 그 모양을 적어 둔다. revision 은 트랙 관리자가 SQLite 로 관리하고(bump_revision),
I4 는 사건 내용이 바뀔 때만 올려 보낸다.
"""
from __future__ import annotations

import collections
import hmac
import json
import logging
import math
import os
import signal
import sqlite3
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Protocol, Sequence

from .config import GlasspipeConfig
from .contract import (CONTRACT_VERSION, SCHEMA_VERSION, ContextProvider, DataKind, DetectionResult, Detector,
                       EventDetection, EventLocation, EventSink, LocationResult, LocationState, Locator,
                       ObservationSource, OutboundEvent, RoomContext, SeatCandidate, Severity, Track, TrackEvent,
                       TrackEventKind)

log = logging.getLogger("glasspipe.app")

PRESUMED_MESSAGE = "신호가 끊겨 휴대폰 연결로 추정(전원 끔·퇴실과 구분 불가)"
DEV_MESSAGE = "개발용 대체 탐지기(dev-fake) 결과 — 정확도 없음"
_REVISION_EPOCH_S = 1_735_689_600  # 2025-01-01T00:00:00Z. 상태 저장소가 없을 때 revision 바닥값 기준


# =============================================================== 구조적 로그

class JsonLogFormatter(logging.Formatter):
    """한 줄 JSON. 메시지가 JSON 객체 문자열이면 필드로 펼친다."""

    def format(self, record: logging.LogRecord) -> str:
        d = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
             "level": record.levelname, "logger": record.name}
        msg = record.getMessage()
        try:
            parsed = json.loads(msg) if msg.startswith("{") else None
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            d.update(parsed)
        else:
            d["msg"] = msg
        if record.exc_info:
            d["exc"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(d, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    h = logging.StreamHandler()
    h.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    try:
        root.setLevel(level)
    except (ValueError, TypeError):
        root.setLevel("INFO")


def jlog(level: int, event: str, **fields) -> None:
    log.log(level, json.dumps({"event": event, **fields}, ensure_ascii=False, default=str))


# =============================================================== 트랙 관리자 모양(I2, 계약 밖)

class TrackerLike(Protocol):
    """I2 `glasspipe.track.TrackManager` 모양(엔진 추론 스레드 하나에서만 부른다)."""

    def update_many(self, room: RoomContext, results: Sequence[DetectionResult],
                    first_obs: dict | None = None, last_obs: dict | None = None, run_start: dict | None = None,
                    ) -> tuple[list[DetectionResult], list[TrackEvent]]: ...

    def tick(self, now_ms: int, room_session_id: str | None = None) -> list[TrackEvent]: ...

    def end_session(self, room_session_id: str, t_ms: int) -> list[TrackEvent]: ...

    def bump_revision(self, track_id: str) -> Track: ...

    def live_tracks(self, room_session_id: str | None = None) -> list[Track]: ...


# =============================================================== 연결점(다른 세션 모듈 import 는 여기만)

@dataclass
class Components:
    """구성요소 생성 함수 묶음. 시험은 가짜로 바꿔 넣는다."""

    source: Callable[[GlasspipeConfig, ContextProvider], ObservationSource]
    detector: Callable[[GlasspipeConfig], Detector]
    tracker: Callable[[GlasspipeConfig, Detector], TrackerLike]
    locator: Callable[[GlasspipeConfig, RoomContext], Locator]
    sink: Callable[[GlasspipeConfig], EventSink]
    context: Callable[[GlasspipeConfig], ContextProvider]


class _Unready:
    """미준비 자리표시 구성요소(다른 규칙으로 몰래 대체하지 않는다)."""

    def __init__(self, reason: str):
        self._reason = reason

    ready = property(lambda self: False)
    not_ready_reason = property(lambda self: self._reason)
    bundle_id = property(lambda self: None)

    def describe(self) -> dict:
        return {"ready": False, "not_ready_reason": self._reason}

    def predict(self, *a, **k):
        from .contract import NotReadyError
        raise NotReadyError("detector", self._reason)

    def update_many(self, *a, **k):
        from .contract import NotReadyError
        raise NotReadyError("tracker", self._reason)

    def tick(self, *_a, **_k):
        return []

    def end_session(self, *_a, **_k):
        return []

    def live_tracks(self, *_a):
        return []


def _default_source(cfg: GlasspipeConfig, context: ContextProvider) -> ObservationSource:
    from .ingest import MqttObservationSource  # I1

    return MqttObservationSource(cfg.ingest_config(), context)


def _default_detector(cfg: GlasspipeConfig) -> Detector:
    from .detect import LgbmBundleDetector, create_dev_detector  # I2

    bdir = cfg.detect_bundle_dir
    if bdir is not None and bdir.is_dir():
        # 예측 스레드를 컨테이너 CPU 몫(OMP_NUM_THREADS)에 맞춘다. 없으면 번들 설정(predict_n_jobs)을 쓴다
        threads = int(os.environ.get("OMP_NUM_THREADS") or 0) or None
        return LgbmBundleDetector.load(bdir, cfg.detect_bundle_sha256, require_pinned=cfg.env == "prod", n_threads=threads)
    if cfg.allow_dev_detector:
        return create_dev_detector(allow_dev=True, env=cfg.env)
    return _Unready("detect_bundle_not_configured" if bdir is None else "detect_bundle_missing")


def _default_tracker(cfg: GlasspipeConfig, detector: Detector) -> TrackerLike:
    from .track import TrackManager  # I2

    if not detector.ready:
        return _Unready("detector_not_ready")
    if getattr(type(detector), "alert_params", None) is None and not hasattr(detector, "alert_params"):
        return _Unready("detector_missing_alert_params")  # gp-1.1 Detector.alert_params 필요
    gap = cfg.target_episode_gap_s
    return TrackManager(detector.alert_params, state_dir=_writable_dir(cfg.state_dir), ttl_ms=cfg.track_ttl_ms,
                        target_gap_ms=None if gap is None else int(round(gap * 1000)))


def _default_locator(cfg: GlasspipeConfig, room: RoomContext) -> Locator:
    from .locate.locator import HmmLocator, LocatorConfig  # I3

    p = cfg.fpmap_path(room.fpmap_id)
    if (p is None or not p.is_file()) and cfg.calib_enabled and cfg.calib_root is not None and p is not None:
        q = cfg.calib_root / "fpmap" / p.name   # 서버 보정 맵(S15P31B104-240). 배포 번들 폴더가 우선
        p = q if q.is_file() else p
    lc = LocatorConfig(env=cfg.env, deadline_confirm_s=cfg.locate_deadline_s,
                       lock_target_patterns=tuple(cfg.target_name_patterns) if cfg.target_lock_seat else ())
    return HmmLocator.load(p if p is not None and p.is_file() else None, room, config=lc)


def _default_sink(cfg: GlasspipeConfig) -> EventSink:
    from .sink import LogSink, RestEventSink

    common = dict(max_entries=cfg.sink_outbox_max, update_interval_s=cfg.sink_update_interval_s,
                  backoff_initial_s=cfg.sink_backoff_initial_s, backoff_max_s=cfg.sink_backoff_max_s,
                  max_404_attempts=cfg.sink_404_max_attempts,
                  unready_after_failures=cfg.sink_unready_after_failures, state_dir=_writable_dir(cfg.state_dir))
    if cfg.api_base_url:
        return RestEventSink(cfg.api_base_url, cfg.api_token, timeout_s=cfg.sink_timeout_s, **common)
    return LogSink(**common)  # dev 전용(prod 는 설정 검증에서 API 주소 필수)


def _default_context(cfg: GlasspipeConfig) -> ContextProvider:
    from .context import ServiceContextProvider, load_fpmap_map, provider_from_config

    if cfg.context_source == "api":
        fmap = load_fpmap_map(cfg.fpmap_map_file) if cfg.fpmap_map_file else {}
        return ServiceContextProvider(cfg.api_base_url, cfg.api_token, poll_s=cfg.context_poll_s,
                                      timeout_s=min(cfg.sink_timeout_s, 5.0), fpmap_by_room=fmap,
                                      default_fpmap=cfg.fpmap_id)
    return provider_from_config(cfg.context_file)


def default_components() -> Components:
    return Components(source=_default_source, detector=_default_detector, tracker=_default_tracker,
                      locator=_default_locator, sink=_default_sink, context=_default_context)


def _writable_dir(p: Path | None) -> Path | None:
    """상태 디렉터리가 쓰기 가능하면 그 경로, 아니면 None(메모리). 읽기 전용 rootfs 에서 다른 곳에 쓰지 않는다."""
    if p is None:
        return None
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".probe"
        probe.write_text("x")
        probe.unlink()
        return p
    except OSError:
        return None


# =============================================================== revision 저장소

class RevisionStore:
    """트랙별 마지막 revision(SQLite, 상태 디렉터리). revision 은 감소하지 않는다(01 §4.9).

    상태 디렉터리가 없으면 메모리 + 바닥값 `현재 UTC 초 − 2025-01-01` 을 써서 재시작 뒤에도 줄지 않게 한다.
    """

    def __init__(self, state_dir: Path | None, wall_s: Callable[[], float] = time.time):
        self._wall_s = wall_s
        self._mem: dict[str, int] = {}
        self._db = None
        self._dirty = False
        if state_dir is not None:
            try:
                self._db = sqlite3.connect(str(state_dir / "revisions.sqlite3"), check_same_thread=False)
                self._db.execute("CREATE TABLE IF NOT EXISTS rev (track_id TEXT PRIMARY KEY, revision INTEGER NOT NULL)")
                self._db.commit()
                self._mem = dict(self._db.execute("SELECT track_id, revision FROM rev"))
            except sqlite3.Error:
                self._db = None

    @property
    def persistent(self) -> bool:
        return self._db is not None

    def next(self, track_id: str, floor: int = 0) -> int:
        prev = self._mem.get(track_id)
        base = floor
        if prev is None and self._db is None:
            base = max(base, int(self._wall_s()) - _REVISION_EPOCH_S)
        rev = max((prev or 0) + 1, base, 1)
        self._mem[track_id] = rev
        if self._db is not None:
            self._db.execute("INSERT INTO rev(track_id, revision) VALUES(?, ?) "
                             "ON CONFLICT(track_id) DO UPDATE SET revision=excluded.revision", (track_id, rev))
            self._dirty = True
        return rev

    def forget(self, track_id: str) -> None:
        """만료 트랙. 같은 track_id 는 다시 쓰이지 않으므로 메모리에서만 지운다(파일 기록은 남김)."""
        self._mem.pop(track_id, None)

    def commit(self) -> None:
        if self._db is not None and self._dirty:
            self._db.commit()
            self._dirty = False

    def close(self) -> None:
        if self._db is not None:
            self.commit()
            self._db.close()
            self._db = None


# =============================================================== 사건 생성

def build_event(room: RoomContext, track: Track, loc: LocationResult, det: dict, data_kind: DataKind,
                revision: int) -> tuple[OutboundEvent, bool]:
    """트랙 + 위치 판정 → 사건. 반환 (사건, 자리 매핑 실패로 UNAVAILABLE 로 낮췄는가)."""
    state, seats, downgraded = loc.state, None, False
    if state in (LocationState.CONFIRMED, LocationState.PRESUMED_CONNECTED):
        p_of = {sp.seat.fp_seat_id: float(sp.p) for sp in loc.seat_posterior}
        cands: list[SeatCandidate] = []
        if loc.seat is not None and loc.seat.layout_seat_id:
            cands.append(SeatCandidate(loc.seat.layout_seat_id, loc.seat.seat_label,
                                       p_of.get(loc.seat.fp_seat_id, 0.0)))
            for sp in sorted(loc.seat_posterior, key=lambda s: -s.p):
                if len(cands) >= 3:
                    break
                if sp.seat.layout_seat_id and sp.seat.fp_seat_id != loc.seat.fp_seat_id:
                    cands.append(SeatCandidate(sp.seat.layout_seat_id, sp.seat.seat_label, float(sp.p)))
        if cands:
            seats = tuple(cands)
        else:  # 서비스 seatId 로 옮길 수 없는 자리 → 위치 미산출로 보낸다
            state, downgraded = LocationState.UNAVAILABLE, True
    elif state is LocationState.HOLD:
        seats = ()
    unavailable = state is LocationState.UNAVAILABLE
    location = EventLocation(state=state, threshold=None if unavailable else loc.threshold,
                             n_sensors_recent=loc.n_sensors_recent, clock_source=loc.clock_source,
                             fpmap_id=loc.fpmap_id, hold_reason=loc.hold_reason if state is LocationState.HOLD else None,
                             posterior_type=loc.posterior_type)
    detection = EventDetection(model_id=str(det.get("model_id") or "unknown"),
                               bundle_id=str(det.get("bundle_id") or "unknown"),
                               max_raw_score=track.max_raw_score, alert_started_ms=track.alert_started_ms,
                               model_version=det.get("model_version"),
                               score_type=str(det.get("score_type") or "uncalibrated_lgbm_prob"))
    msgs = []
    if det.get("dev"):
        msgs.append(DEV_MESSAGE)
    if state is LocationState.PRESUMED_CONNECTED:
        msgs.append(PRESUMED_MESSAGE)
    first = int(track.first_obs_ms)
    ev = OutboundEvent(session_id=room.session_id, source_event_id=track.track_id, revision=revision,
                       room_id=room.room_id, severity=Severity.SUSPICIOUS, signal_key=track.signal_key,
                       first_observed_ms=first, last_observed_ms=max(first, int(track.last_obs_ms)),
                       seat_candidates=seats, detection=detection, location=location, data_kind=data_kind,
                       message=" / ".join(msgs) or None)
    return ev, downgraded


def _unavailable(track: Track, t_ms: int, fpmap_id: str | None = None) -> LocationResult:
    return LocationResult(track_id=track.track_id, t_decision_ms=t_ms, state=LocationState.UNAVAILABLE,
                          last_obs_ms=track.last_obs_ms, fpmap_id=fpmap_id)


# =============================================================== 엔진

@dataclass
class _Job:
    room: RoomContext
    end_ms: int
    t0_ms: int
    observations: list
    created: float


@dataclass
class _RoomState:
    room: RoomContext
    last_end_ms: int | None = None
    locator: Locator | None = None
    ticks: int = 0
    skipped_ticks: int = 0
    buffer_short: bool = False   # 관측 보관(buffer_seconds) < 맵 HMM lookback


class _DropOldest:
    """탐지 작업 큐. 가득 차면 가장 오래된 작업을 버리고 센다(수집·메인 루프를 막지 않음)."""

    def __init__(self, maxlen: int):
        self.maxlen = maxlen
        self._d: collections.deque = collections.deque()
        self._cv = threading.Condition()
        self.dropped = 0
        self.max_depth = 0

    def put(self, item) -> None:
        with self._cv:
            while len(self._d) >= self.maxlen:
                self._d.popleft()
                self.dropped += 1
            self._d.append(item)
            self.max_depth = max(self.max_depth, len(self._d))
            self._cv.notify()

    def get(self, timeout: float):
        with self._cv:
            if not self._d:
                self._cv.wait(timeout)
            return self._d.popleft() if self._d else None

    def __len__(self) -> int:
        return len(self._d)


class Engine:
    """고사실별 처리 엔진 + 상태. `tick()` 은 메인 루프 1회(시험에서 직접 부른다)."""

    def __init__(self, cfg: GlasspipeConfig, components: Components | None = None, *,
                 exit_fn: Callable[[int], None] = os._exit, mono: Callable[[], float] = time.monotonic,
                 wall_ms: Callable[[], int] = lambda: int(time.time() * 1000)):
        self.cfg = cfg
        self.comp = components or default_components()
        self._exit_fn = exit_fn
        self._mono = mono
        self._wall_ms = wall_ms
        self.started_wall_ms = wall_ms()
        self.state_dir = _writable_dir(cfg.state_dir)
        self.context = self.comp.context(cfg)
        self.detector = self.comp.detector(cfg)
        try:
            self.tracker = self.comp.tracker(cfg, self.detector)
        except Exception as e:  # noqa: BLE001
            jlog(logging.ERROR, "tracker_init_failed", reason=e.__class__.__name__)
            self.tracker = _Unready(f"tracker_init_failed:{e.__class__.__name__}")
        self.sink = self.comp.sink(cfg)
        self.source = self.comp.source(cfg, self.context)
        self.revisions = RevisionStore(self.state_dir)
        self._det_info = self._describe_detector()
        self.demo, self._demo_reason = self._make_demo()
        self._rooms: dict[str, _RoomState] = {}
        self._jobs = _DropOldest(cfg.detect_queue_max)
        self._control: collections.deque = collections.deque()  # 고사실 종료 등(추론 스레드가 처리, 버리지 않음)
        self._sent_once: set[str] = set()     # 이 프로세스에서 이미 보낸 track_id
        self._created_here: set[str] = set()  # 이 프로세스에서 CREATED 된 track_id(첫 revision 그대로 사용)
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self._heartbeat = mono()
        self._last_ctx_reload = mono()
        self._last_status_log = mono()
        self._job_started: float | None = None
        self._lock = threading.Lock()
        self._last_body: dict[str, str] = {}
        self._last_sent: dict[str, tuple[str, float]] = {}
        self.counters: collections.Counter = collections.Counter()
        self._infer_ms: collections.deque = collections.deque(maxlen=300)
        self._queue_wait_ms: collections.deque = collections.deque(maxlen=300)
        self._consecutive_infer_errors = 0
        self._last_infer_error: str | None = None
        self._last_event_wall_ms: int | None = None
        self._live_tracks = 0
        self._closed = False
        self.calib = None
        self._calib_reason: str | None = None
        if cfg.calib_enabled:
            try:
                from .calibrate import CalibrationManager
                self.calib = CalibrationManager(cfg.calib_root, target_patterns=cfg.calib_target_patterns,
                                                auto_activate=cfg.calib_auto_activate,
                                                deadline_s=cfg.locate_deadline_s, env=cfg.env, wall_ms=wall_ms)
            except Exception as e:  # noqa: BLE001 — 보정 저장소 문제로 분석기 전체를 멈추지 않는다
                self._calib_reason = f"calibration_init_failed:{e.__class__.__name__}"
                jlog(logging.ERROR, "calibration_init_failed", reason=e.__class__.__name__)

    # ------------------------------------------------------------ 정보

    def _describe_detector(self) -> dict:
        try:
            d = dict(self.detector.describe() or {})
        except Exception:  # noqa: BLE001
            d = {}
        mid = d.get("model_id")
        d.setdefault("bundle_id", getattr(self.detector, "bundle_id", None))
        if mid == "dev-fake" or d.get("bundle_id") == "dev-fake":
            d["dev"] = True
            d.setdefault("model_id", "dev-fake")
        return d

    def _make_demo(self):
        """시연 모드 판정 보정기(S15P31B104-230). 꺼져 있으면 (None, None).

        켰는데 탐지기 임계를 알 수 없으면(미준비 등) 보정 없이 평소 판정을 쓰고 이유를 /status 에 남긴다.
        """
        if not self.cfg.demo_mode:
            return None, None
        from .detect.demo import DemoBoost
        t = getattr(self.detector, "threshold", None) if self.detector.ready else None
        if not isinstance(t, (int, float)) or not (0.0 < float(t) < 1.0):
            jlog(logging.WARNING, "demo_mode_inactive", reason="detector_threshold_unavailable")
            return None, "detector_threshold_unavailable"
        demo = DemoBoost(self.cfg.demo_tokens, float(t), self.cfg.demo_threshold_raise, self.cfg.demo_token_bonus)
        jlog(logging.WARNING, "demo_mode_on", **{k: v for k, v in demo.describe().items() if k != "counts"})
        return demo, None

    def demo_status(self) -> dict:
        """/status 의 시연 모드 항목(토큰 원문 없음)."""
        out = {"enabled": self.cfg.demo_mode, "active": self.demo is not None, "reason": self._demo_reason}
        if self.demo is not None:
            out.update(self.demo.describe())
        return out

    def _keep_ms(self) -> int:
        k = getattr(self.detector, "keep_ms", None)
        if isinstance(k, int) and k > 0:
            return k
        return int(self.cfg.detect_span_s * 1000)

    def _hop_ms(self) -> int:
        h = getattr(self.detector, "hop_ms", None)
        return h if isinstance(h, int) and h > 0 else 1000   # 창 hop 은 탐지기 값(없으면 1 s). 루프 주기 tick_s 와 별개

    # ------------------------------------------------------------ 수명

    def start(self) -> None:
        self.source.start()
        self._worker = threading.Thread(target=self._infer_loop, name="glasspipe-infer", daemon=True)
        self._worker.start()
        self._watchdog = threading.Thread(target=self._watchdog_loop, name="glasspipe-watchdog", daemon=True)
        self._watchdog.start()
        jlog(logging.INFO, "started", config=self.cfg.redacted(), detector=self._safe_detector_summary(),
             state_dir_writable=self.state_dir is not None, schema_version=SCHEMA_VERSION)

    def run(self) -> None:
        """메인 루프(호출 스레드). stop() 까지 tick 주기로 돈다."""
        next_t = self._mono()
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as e:  # noqa: BLE001 - 루프는 계속(하트비트는 tick 앞에서 갱신됨)
                self.counters["tick_errors"] += 1
                jlog(logging.ERROR, "tick_error", reason=e.__class__.__name__)
            next_t += self.cfg.tick_s
            delay = next_t - self._mono()
            if delay < 0:
                next_t = self._mono()
                delay = 0
            self._stop.wait(delay)

    def stop(self) -> None:
        self._stop.set()

    def shutdown(self) -> None:
        """안전 정리: 수집 중지 → 추론 워커 정지 → outbox 플러시(제한 시간) → 상태 저장."""
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        t0 = time.monotonic()
        try:
            self.source.stop(timeout=5.0)
        except Exception as e:  # noqa: BLE001
            jlog(logging.WARNING, "source_stop_error", reason=e.__class__.__name__)
        if self._worker is not None:
            self._worker.join(timeout=5.0)
        try:
            self.sink.close(timeout=self.cfg.shutdown_flush_s)
        except Exception as e:  # noqa: BLE001
            jlog(logging.WARNING, "sink_close_error", reason=e.__class__.__name__)
        self.revisions.close()
        cclose = getattr(self.context, "close", None)
        if callable(cclose):
            cclose()
        close = getattr(self.tracker, "close", None)
        if callable(close):
            try:
                close()
            except Exception as e:  # noqa: BLE001
                jlog(logging.WARNING, "tracker_close_error", reason=e.__class__.__name__)
        jlog(logging.INFO, "stopped", seconds=round(time.monotonic() - t0, 3), sink=_sink_stats(self.sink))

    def _watchdog_loop(self) -> None:
        while not self._stop.wait(1.0):
            age = self._mono() - self._heartbeat
            if age > self.cfg.watchdog_exit_s:
                jlog(logging.CRITICAL, "watchdog_exit", heartbeat_age_s=round(age, 1))
                self._exit_fn(1)
                return

    # ------------------------------------------------------------ 메인 루프 1회

    def tick(self) -> None:
        now = self._mono()
        self._heartbeat = now
        self.counters["ticks"] += 1
        if now - self._last_ctx_reload >= self.cfg.context_reload_s:
            self._last_ctx_reload = now
            reload = getattr(self.context, "maybe_reload", None)
            if callable(reload):
                reload()
        rooms = self.context.rooms()
        if self.calib is not None:
            rooms = [self.calib.resolve_room(r) for r in rooms]
        active = {r.room_session_id: r for r in rooms}
        if self.calib is not None:
            try:
                self.calib.drain(self.source, set(active))
            except Exception as e:  # noqa: BLE001
                self.counters["calibration_errors"] += 1
                jlog(logging.WARNING, "calibration_drain_error", reason=e.__class__.__name__)
        for rsid in list(self._rooms):
            if rsid not in active:            # 목록에서 빠짐(세션 종료). 세션 교체는 rsid 가 달라 여기로 온다
                self._drop_room(rsid)
            elif active[rsid] != self._rooms[rsid].room:   # 같은 세션의 구성 변경(센서·배치) → 맵만 다시 대조
                st = self._rooms[rsid]
                self._control.append(("reconfigure", rsid, 0, st))
                st.room = active[rsid]
        if not self.detector.ready:
            self.counters["ticks_detector_not_ready"] += 1
        else:
            hop, keep = self._hop_ms(), self._keep_ms()
            for rsid, room in active.items():
                st = self._rooms.get(rsid)
                if st is None:
                    st = self._rooms[rsid] = _RoomState(room)
                    self.counters["rooms_started"] += 1
                    jlog(logging.INFO, "room_started", room_session_id=rsid, sensor_uids=list(room.sensor_uids),
                         gateway_ids=list(room.gateway_ids), fpmap_id=room.fpmap_id)
                    self._load_locator(st)
                self._schedule(st, hop, keep)
        if now - self._last_status_log >= self.cfg.status_log_interval_s:
            self._last_status_log = now
            jlog(logging.INFO, "status", **self._status_brief())
            self._log_gateways()

    def _log_gateways(self) -> None:
        """게이트웨이마다 한 줄: 직전 상태 로그 이후 묶음·줄·받은 관측·거부 사유·수신기별 관측(실측 진행 확인용)."""
        gws = getattr(getattr(self.source, "ingestor", None), "gateways", None)
        if gws is None:
            return
        try:
            rows = gws.report(int(time.time() * 1000))
        except Exception as e:  # noqa: BLE001 — 운영 로그 실패가 엔진을 멈추지 않게
            jlog(logging.WARNING, "gateway_report_error", reason=e.__class__.__name__)
            return
        for row in rows:
            quiet = not row["batches"] and row["state"] != "offline"
            jlog(logging.WARNING if quiet or row["missing_batches"] else logging.INFO, "gateway_summary",
                 interval_s=self.cfg.status_log_interval_s, **row)

    def _schedule(self, st: _RoomState, hop: int, keep: int) -> None:
        rsid = st.room.room_session_id
        wm = self.source.watermark_ms(rsid)
        t0 = self.source.t0_ms(rsid)
        if wm is None or t0 is None:
            return
        latest = t0 + ((wm - t0) // hop) * hop
        if st.last_end_ms is None:
            ends = [latest]
        else:
            n = (latest - st.last_end_ms) // hop
            if n <= 0:
                return
            if n > self.cfg.max_catchup_ticks:
                st.skipped_ticks += n - 1
                self.counters["ticks_skipped_catchup"] += n - 1
                ends = [latest]
            else:
                ends = [st.last_end_ms + i * hop for i in range(1, n + 1)]
        for e in ends:
            obs = self.source.window(rsid, e - keep, e)
            self._jobs.put(_Job(st.room, e, t0, obs, self._mono()))
            self.source.mark_processed(rsid, e)
            st.last_end_ms = e
            st.ticks += 1

    def _load_locator(self, st: _RoomState, raise_errors: bool = False) -> None:
        """고사실 시작 시 맵을 로드하고 보관 길이를 맵 lookback 과 비교한다(짧으면 경고만, 동작·ready 영향 없음)."""
        try:
            st.locator = self.comp.locator(self.cfg, st.room)
        except Exception as e:  # noqa: BLE001
            if raise_errors:
                raise
            jlog(logging.WARNING, "locator_load_error", room_session_id=st.room.room_session_id,
                 reason=e.__class__.__name__)
            return
        hmm = getattr(getattr(st.locator, "fpmap", None), "hmm", None)
        lb = getattr(hmm, "lookback_s", None)
        if st.locator.ready and isinstance(lb, (int, float)) and self.cfg.buffer_seconds * 1000 < lb * 1000:
            st.buffer_short = True
            jlog(logging.WARNING, "buffer_shorter_than_fpmap_lookback", room_session_id=st.room.room_session_id,
                 buffer_seconds=self.cfg.buffer_seconds, fpmap_lookback_s=lb,
                 fpmap_id=getattr(st.locator, "fpmap_id", None))

    def _drop_room(self, rsid: str) -> None:
        """문맥에서 빠진 고사실(세션 종료). 트랙 만료는 트랙 관리자가 지원하면 맡긴다."""
        st = self._rooms.pop(rsid, None)
        t_ms = (st.last_end_ms if st is not None and st.last_end_ms is not None else self._wall_ms())
        self._control.append(("end_session", rsid, t_ms, st))
        jlog(logging.INFO, "room_dropped", room_session_id=rsid)
        drop = getattr(self.source, "drop_room", None)
        if callable(drop):  # 버퍼 정리는 tracker 종료 뒤에 해도 되므로 바로(추론 스레드는 남은 작업만 처리)
            try:
                drop(rsid)
            except Exception as e:  # noqa: BLE001
                jlog(logging.WARNING, "source_drop_room_error", reason=e.__class__.__name__)

    def _run_control(self) -> None:
        while self._control:
            op, rsid, t_ms, st = self._control.popleft()
            if op == "reconfigure":
                old = st.locator
                if old is not None:
                    for tr in self.tracker.live_tracks(rsid):
                        old.forget(tr.track_id)
                self._load_locator(st)
                self.counters["rooms_reconfigured"] += 1
                continue
            try:
                for te in self.tracker.end_session(rsid, t_ms) or []:
                    self.counters["track_expired"] += 1
                    self._forget_track(st, te.track)
                self.counters["rooms_ended"] += 1
                self._live_tracks = len([t for t in self.tracker.live_tracks() if not t.expired])
            except Exception as e:  # noqa: BLE001
                jlog(logging.WARNING, "tracker_end_session_error", reason=e.__class__.__name__)

    # ------------------------------------------------------------ 추론 워커

    def _infer_loop(self) -> None:
        while not self._stop.is_set():
            if self._control:
                self._run_control()
            job = self._jobs.get(timeout=0.5)
            if job is None:
                continue
            self._job_started = self._mono()
            self._queue_wait_ms.append((self._job_started - job.created) * 1000)
            try:
                self.process_job(job)
                self._consecutive_infer_errors = 0
            except Exception as e:  # noqa: BLE001
                self.counters["inference_errors"] += 1
                self._consecutive_infer_errors += 1
                self._last_infer_error = getattr(e, "_stage", "unknown") + ":" + e.__class__.__name__
                jlog(logging.ERROR, "inference_error", reason=self._last_infer_error,
                     room_session_id=job.room.room_session_id)
            finally:
                self._infer_ms.append((self._mono() - self._job_started) * 1000)
                self._job_started = None

    def process_job(self, job: _Job) -> None:
        """한 고사실·창 끝 E 처리. 단계별 예외에 `_stage` 를 붙여 장애 위치를 구분한다."""
        room, rsid = job.room, job.room.room_session_id
        st = self._rooms.get(rsid)
        with _stage("detect"):
            results = self.detector.predict(rsid, job.observations, job.end_ms, job.t0_ms)
            if self.demo is not None:
                results = self.demo.apply(results)
        self.counters["detections"] += len(results)
        first_obs: dict[str, int] = {}
        last_obs: dict[str, int] = {}
        for o in job.observations:
            if o.t_obs_ms <= job.end_ms:
                if o.src_key not in first_obs or o.t_obs_ms < first_obs[o.src_key]:
                    first_obs[o.src_key] = o.t_obs_ms
                if o.src_key not in last_obs or o.t_obs_ms > last_obs[o.src_key]:
                    last_obs[o.src_key] = o.t_obs_ms
        extra = {}
        if self.cfg.target_episode_gap_s is not None:  # 대상 안경 재등장 = 새 트랙(S15P31B104-242)
            from .track.manager import target_run_starts
            rs = target_run_starts(job.observations, job.end_ms, self.cfg.target_name_patterns,
                                   int(round(self.cfg.target_episode_gap_s * 1000)))
            if rs:
                extra["run_start"] = rs
        with _stage("track"):
            # 시간 경과(미관측 해제·TTL 만료)를 먼저 반영한 뒤 이번 창 결과를 넣는다. 반대 순서면 TTL 을 넘겨 다시 나타난
            # 송신원(재시작·밀림으로 중간 틱이 없을 때)이 만료되지 않고 옛 트랙에 붙는다(01 §5 "만료 뒤 = 새 트랙").
            tevents = list(self.tracker.tick(job.end_ms, rsid) or [])
            _, upd = self.tracker.update_many(room, results, first_obs=first_obs, last_obs=last_obs, **extra)
            tevents += list(upd or [])
            tracks = [t for t in self.tracker.live_tracks(rsid) if not t.expired]
        for te in tevents:
            self.counters[f"track_{te.kind.value.lower()}"] += 1
            if te.kind is TrackEventKind.EXPIRED:
                self._forget_track(st, te.track)
            elif te.kind in (TrackEventKind.CREATED, TrackEventKind.ALERT_ACTIVE):
                if te.kind is TrackEventKind.CREATED:
                    self._created_here.add(te.track.track_id)
                jlog(logging.INFO, "alert", kind=te.kind.value, track_id=te.track.track_id, room_session_id=rsid,
                     max_raw_score=te.track.max_raw_score, window_end_ms=job.end_ms,
                     lag_ms=self._wall_ms() - job.end_ms)
        self._live_tracks = len([t for t in self.tracker.live_tracks() if not t.expired])  # 전체 고사실 합
        if not tracks:
            return
        if self.calib is not None and self.calib.suppress_events(rsid):
            self.counters["events_suppressed_calibration"] += len(tracks)
            return
        if st is not None and st.locator is None:
            with _stage("locate_load"):
                self._load_locator(st, raise_errors=True)
        locator = st.locator if st is not None else None
        lookback = int(self.cfg.buffer_seconds * 1000)
        for tr in tracks:
            with _stage("locate"):
                obs = self.source.source_obs(rsid, tr.src_key, job.end_ms - lookback)
                obs = [o for o in obs if o.t_obs_ms <= job.end_ms]
                if locator is None or not locator.ready:
                    loc = _unavailable(tr, job.end_ms)
                else:
                    loc = locator.decide(tr, obs, job.end_ms)
            dk = obs[-1].data_kind if obs else (room.data_kind or DataKind.LIVE)
            with _stage("build"):
                self._emit(room, tr, loc, dk)
        self.revisions.commit()

    def _emit(self, room: RoomContext, tr: Track, loc: LocationResult, dk: DataKind) -> None:
        probe, downgraded = build_event(room, tr, loc, self._det_info, dk, revision=1)
        d = probe.to_dict()
        d.pop("revision")
        sig = json.dumps(d, sort_keys=True, ensure_ascii=False)
        if self._last_body.get(tr.track_id) == sig:
            self.counters["events_unchanged"] += 1
            return
        from .sink.outbox import state_fingerprint

        fp = state_fingerprint(probe)
        now = self._mono()
        prev = self._last_sent.get(tr.track_id)  # (state fingerprint, 보낸 시각)
        if prev is not None and prev[0] == fp and now - prev[1] < self.cfg.sink_update_interval_s:
            self.counters["events_suppressed"] += 1  # 같은 상태·10 s 안 → 보내지도, revision 을 올리지도 않음
            return
        if downgraded:
            self.counters["seat_unmapped"] += 1
        rev = self._next_revision(tr)
        ev, _ = build_event(room, tr, loc, self._det_info, dk, revision=rev)
        with _stage("sink"):
            self.sink.submit(ev)
        top = max(loc.seat_posterior, key=lambda sp: sp.p) if loc.seat_posterior else None
        seat = loc.seat or (top.seat if top else None)
        # 실측 성능 확인용(판정 아님): 위치 상태·1순위 자리·확률·결정 지연. 토큰(src_key)은 남기지 않는다
        jlog(logging.INFO, "event_sent", track_id=tr.track_id, room_session_id=tr.room_session_id, revision=rev,
             alert_state=tr.alert_state.value, max_raw_score=tr.max_raw_score, loc_state=loc.state.value,
             seat_fp=seat.fp_seat_id if seat else None, seat_layout=seat.layout_seat_id if seat else None,
             seat_label=seat.seat_label if seat else None, top_p=round(top.p, 3) if top else None,
             n_sensors_recent=loc.n_sensors_recent, hold_reason=loc.hold_reason.value if loc.hold_reason else None,
             decision_lag_ms=self._wall_ms() - loc.t_decision_ms)
        self._last_body[tr.track_id] = sig
        self._last_sent[tr.track_id] = (fp, now)
        self._last_event_wall_ms = self._wall_ms()
        self.counters["events_built"] += 1

    def _next_revision(self, tr: Track) -> int:
        """사건 내용이 바뀔 때마다 revision 을 올린다. 트랙 관리자(SQLite)가 있으면 거기서 올려 재시작에도 줄지 않게 한다.

        이 프로세스에서 막 CREATED 된 트랙의 첫 전송은 트랙의 revision(1) 그대로, 그 밖은 bump_revision.
        """
        bump = getattr(self.tracker, "bump_revision", None)
        if not callable(bump):
            return self.revisions.next(tr.track_id, floor=int(tr.revision or 0))
        if tr.track_id in self._created_here and tr.track_id not in self._sent_once:
            self._sent_once.add(tr.track_id)
            return max(1, int(tr.revision))
        self._sent_once.add(tr.track_id)
        return int(bump(tr.track_id).revision)

    def _forget_track(self, st: _RoomState | None, tr: Track) -> None:
        if st is not None and st.locator is not None:
            st.locator.forget(tr.track_id)
        self.revisions.forget(tr.track_id)
        self._last_body.pop(tr.track_id, None)
        self._last_sent.pop(tr.track_id, None)
        self._sent_once.discard(tr.track_id)
        self._created_here.discard(tr.track_id)
        fg = getattr(self.sink, "forget", None)
        if callable(fg):
            fg(tr.session_id, tr.track_id)

    # ------------------------------------------------------------ 상태

    def heartbeat_age_s(self) -> float:
        return self._mono() - self._heartbeat

    def health(self) -> tuple[bool, dict]:
        age = self.heartbeat_age_s()
        ok = age <= self.cfg.liveness_stale_s
        return ok, {"alive": ok, "heartbeat_age_s": round(age, 3)}

    def readiness(self) -> tuple[bool, dict]:
        reasons = []
        if not self.detector.ready:
            reasons.append("detector:" + str(self.detector.not_ready_reason))
        if not getattr(self.tracker, "ready", True):
            reasons.append("tracker:" + str(getattr(self.tracker, "not_ready_reason", None)))
        if not self.source.ready:
            reasons.append("ingest:" + str(self.source.not_ready_reason))
        if not self.sink.ready:
            reasons.append("sink:" + str(self.sink.not_ready_reason))
        return not reasons, {"ready": not reasons, "reasons": reasons}

    def components_status(self) -> dict:
        stalled = self._job_started is not None and self._mono() - self._job_started > self.cfg.inference_stall_s
        infer_reason = None
        if not self.detector.ready:
            infer_reason = "detector:" + str(self.detector.not_ready_reason)
        elif not getattr(self.tracker, "ready", True):
            infer_reason = "tracker:" + str(getattr(self.tracker, "not_ready_reason", None))
        elif stalled:
            infer_reason = "inference_stalled"
        elif self._consecutive_infer_errors >= 5:
            infer_reason = "inference_errors:" + str(self._last_infer_error)
        ctx_status = self.context.status() if hasattr(self.context, "status") else {}
        return {
            "ingest": {"ok": bool(self.source.ready), "reason": self.source.not_ready_reason},
            "inference": {"ok": infer_reason is None, "reason": infer_reason},
            "sink": {"ok": bool(self.sink.ready), "reason": self.sink.not_ready_reason},
            "context": {"ok": not ctx_status.get("error"), "reason": ctx_status.get("error")},
        }

    def _safe_detector_summary(self) -> dict:
        d = self._det_info
        return {k: d.get(k) for k in ("bundle_id", "model_id", "model_version", "manifest_sha256",
                                      "feature_schema_sha256", "data_status", "dev")}

    def _status_brief(self) -> dict:
        ing = _ingest_stats(self.source)
        return {"obs_accepted": ing.get("obs_accepted"), "dropped": ing.get("dropped"),
                "parse_errors": ing.get("parse_errors"), "detect_queue": len(self._jobs),
                "detect_dropped": self._jobs.dropped, "live_tracks": self._live_tracks,
                "events_built": self.counters["events_built"], "sink_pending": _sink_stats(self.sink).get("pending"),
                "inference_ms": _pct(self._infer_ms), "queue_wait_ms": _pct(self._queue_wait_ms),
                "components": {k: v["ok"] for k, v in self.components_status().items()}}

    def status(self) -> dict:
        ing = _ingest_stats(self.source)
        last_obs = ing.get("last_obs_ms")
        ctx = self.context.status() if hasattr(self.context, "status") else {}
        rooms = self.context.rooms()
        if self.calib is not None:   # 활성 보정 맵을 반영한 실제 문맥(S15P31B104-240)
            rooms = [self.calib.resolve_room(r) for r in rooms]
        locs = {}
        for rsid, st in self._rooms.items():
            if st.locator is not None:
                locs[rsid] = {"ready": st.locator.ready, "reason": st.locator.not_ready_reason}
                desc = getattr(st.locator, "describe", None)
                if callable(desc):   # 맵 ID·hmm 값·마감 확정 초 확인용(S15P31B104-237). 토큰·관측 내용 없음
                    d = desc() or {}
                    locs[rsid].update({k: d.get(k) for k in ("fpmap_id", "fpmap_sha256", "hmm", "deadline_confirm_s")})
        ready, rd = self.readiness()
        alive, hd = self.health()
        return {
            "schema_version": SCHEMA_VERSION, "contract_version": CONTRACT_VERSION,
            "env": self.cfg.env,
            "started_at_ms": self.started_wall_ms,
            "now_ms": self._wall_ms(),
            "alive": alive, "heartbeat_age_s": hd["heartbeat_age_s"],
            "ready": ready, "not_ready_reasons": rd["reasons"],
            "components": self.components_status(),
            "detector": self._safe_detector_summary() | {"ready": self.detector.ready,
                                                         "not_ready_reason": self.detector.not_ready_reason},
            "demo": self.demo_status(),
            "calibration": self.calibration_status(),
            "fpmap_id_default": self.cfg.fpmap_id,
            "rooms": {"count": len(rooms), "active": [r.room_session_id for r in rooms],
                      "fpmap": {r.room_session_id: r.fpmap_id or self.cfg.fpmap_id for r in rooms},
                      "locators": locs,
                      "buffer_shorter_than_fpmap_lookback": {rsid: st.buffer_short for rsid, st in self._rooms.items()
                                                             if st.locator is not None}},
            "buffer_shorter_than_fpmap_lookback": any(st.buffer_short for st in self._rooms.values()),
            "context": ctx,
            "ingest": ing,
            "last_obs_ms": last_obs,
            "last_obs_age_s": round((self._wall_ms() - last_obs) / 1000, 1) if last_obs else None,
            "processing": {
                "ticks": self.counters["ticks"], "tick_errors": self.counters["tick_errors"],
                "ticks_detector_not_ready": self.counters["ticks_detector_not_ready"],
                "ticks_skipped_catchup": self.counters["ticks_skipped_catchup"],
                "detect_queue_depth": len(self._jobs), "detect_queue_max": self._jobs.maxlen,
                "detect_queue_max_seen": self._jobs.max_depth, "detect_dropped": self._jobs.dropped,
                "inference_ms": _pct(self._infer_ms), "queue_wait_ms": _pct(self._queue_wait_ms),
                "inference_errors": self.counters["inference_errors"], "last_inference_error": self._last_infer_error,
                "detections": self.counters["detections"], "live_tracks": self._live_tracks,
                "rooms_started": self.counters["rooms_started"], "rooms_ended": self.counters["rooms_ended"],
                "rooms_reconfigured": self.counters["rooms_reconfigured"],
                "events_built": self.counters["events_built"], "events_unchanged": self.counters["events_unchanged"],
                "events_suppressed_calibration": self.counters["events_suppressed_calibration"],
                "seat_unmapped": self.counters["seat_unmapped"],
                "track_events": {k[6:]: v for k, v in self.counters.items() if k.startswith("track_")},
                "last_event_ms": self._last_event_wall_ms,
            },
            "sink": _sink_stats(self.sink),
            "state": {"dir_writable": self.state_dir is not None, "revisions_persistent": self.revisions.persistent},
        }


    # ------------------------------------------------------------ 서버 1세션 보정(S15P31B104-240)

    def calibration_status(self) -> dict:
        if self.calib is None:
            return {"enabled": self.cfg.calib_enabled, "reason": self._calib_reason}
        return self.calib.status()

    def calibration_request(self, method: str, path: str, body: dict, auth: str | None) -> tuple[int, dict]:
        """`/calibration...` HTTP 요청 처리 → (상태 코드, 본문). 토큰 비교는 상수 시간."""
        from .calibrate import CalibrationRequestError

        if self.calib is None:
            return 404, {"error": "calibration_disabled", "reason": self._calib_reason}
        tok = self.cfg.calib_token or ""
        given = auth[7:] if isinstance(auth, str) and auth.startswith("Bearer ") else ""
        if not tok or not hmac.compare_digest(given.encode(), tok.encode()):
            return 401, {"error": "unauthorized"}
        parts = [p for p in path.split("/") if p][1:]   # "calibration" 뒤
        c = self.calib
        try:
            if method == "GET" and not parts:
                return 200, c.status()
            if method == "GET" and len(parts) == 2 and parts[0] == "sessions":
                return 200, c.get(parts[1])
            if method != "POST":
                return 405, {"error": "method_not_allowed"}
            if parts == ["sessions"]:
                sid, rid = body.get("sessionId"), body.get("roomId")
                rsid = f"{sid}/{rid}"
                room = next((r for r in self.context.rooms() if r.room_session_id == rsid), None)
                if room is None:
                    return 404, {"error": "room_session_not_active", "roomSessionId": rsid}
                return 201, c.start(room, body.get("seats"), body.get("dataStatus"))
            if len(parts) == 3 and parts[0] == "sessions":
                cid, op = parts[1], parts[2]
                if op == "trials":
                    if isinstance(body.get("trials"), list):
                        return 200, {"added": c.add_trials(cid, body["trials"], body.get("clock") or "obs")}
                    return 200, c.trial(cid, body.get("action") or "", body.get("seat"), body.get("tMs"),
                                        body.get("clock") or "server", body.get("trialId"))
                if op == "finish":
                    act = body.get("activate")
                    return 202, c.finish(cid, act if isinstance(act, bool) else None)
                if op == "abort":
                    return 200, c.abort(cid)
            if len(parts) == 5 and parts[0] == "rooms" and parts[2] == "layouts" and parts[4] in ("activate", "rollback"):
                try:
                    lv = int(parts[3])
                except ValueError:
                    return 400, {"error": "layoutVersion 은 정수"}
                if parts[4] == "activate":
                    fid = body.get("fpmapId")
                    if not isinstance(fid, str):
                        return 400, {"error": "fpmapId 필요"}
                    return 200, {"active": c.activate(parts[1], lv, fid)}
                return 200, {"active": c.rollback(parts[1], lv)}
            return 404, {"error": "not_found"}
        except CalibrationRequestError as e:
            return e.status, {"error": str(e)}


class _stage:
    """예외에 처리 단계 이름을 붙이는 문맥 관리자."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        return self

    def __exit__(self, et, e, tb):
        if e is not None and not hasattr(e, "_stage"):
            try:
                e._stage = self.name
            except Exception:  # noqa: BLE001
                pass
        return False


def _pct(d) -> dict:
    if not d:
        return {"p50": None, "p95": None, "max": None, "n": 0}
    s = sorted(d)
    pick = lambda q: round(s[min(len(s) - 1, int(math.ceil(q * len(s))) - 1)], 2)  # noqa: E731
    return {"p50": pick(0.5), "p95": pick(0.95), "max": round(s[-1], 2), "n": len(s)}


def _ingest_stats(source) -> dict:
    try:
        st = source.stats()
        return st.to_dict() if hasattr(st, "to_dict") else dict(st)
    except Exception as e:  # noqa: BLE001
        return {"error": e.__class__.__name__}


def _sink_stats(sink) -> dict:
    try:
        return dict(sink.stats())
    except Exception as e:  # noqa: BLE001
        return {"error": e.__class__.__name__}


# =============================================================== 상태 HTTP

def make_http_server(engine: Engine, port: int, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "glasspipe"

        def _send(self, code: int, body: dict) -> None:
            raw = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                if path == "/healthz":
                    ok, body = engine.health()
                    self._send(200 if ok else 503, body)
                elif path == "/readyz":
                    ok, body = engine.readiness()
                    self._send(200 if ok else 503, body)
                elif path == "/status":
                    self._send(200, engine.status())
                elif path == "/calibration" or path.startswith("/calibration/"):
                    self._calibration("GET")
                    return
                else:
                    self._send(404, {"error": "not_found"})
            except Exception as e:  # noqa: BLE001
                self._send(500, {"error": e.__class__.__name__})

        def _calibration(self, method: str):
            path = self.path.split("?", 1)[0]
            try:
                body = {}
                if method == "POST":
                    from .calibrate.manager import CalibrationRequestError, parse_json_body
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > 1024 * 1024:
                        self._send(413, {"error": "too_large"})
                        return
                    try:
                        body = parse_json_body(self.rfile.read(n) if n > 0 else b"")
                    except CalibrationRequestError as e:
                        self._send(400, {"error": str(e)})
                        return
                code, out = engine.calibration_request(method, path, body, self.headers.get("Authorization"))
                self._send(code, out)
            except Exception as e:  # noqa: BLE001
                self._send(500, {"error": e.__class__.__name__})

        def do_POST(self):  # noqa: N802
            if self.path.split("?", 1)[0].startswith("/calibration"):
                self._calibration("POST")
            else:
                self._send(404, {"error": "not_found"})

        def log_message(self, *_a):  # 요청 로그는 남기지 않는다(헬스체크 15 s 마다)
            pass

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


# =============================================================== 프로세스 진입

def run_service(cfg: GlasspipeConfig, components: Components | None = None, *,
                install_signals: bool = True, ready_event: threading.Event | None = None) -> int:
    """조립 → 시작 → 메인 루프 → SIGTERM 시 안전 정리. 반환값 = 종료 코드."""
    engine = Engine(cfg, components)
    srv = make_http_server(engine, cfg.http_port)
    http_thread = threading.Thread(target=srv.serve_forever, name="glasspipe-http", daemon=True)
    http_thread.start()

    def _on_signal(signum, _frame):
        jlog(logging.INFO, "signal", signum=signum)
        engine.stop()

    if install_signals:
        signal.signal(signal.SIGTERM, _on_signal)
        signal.signal(signal.SIGINT, _on_signal)
    try:
        engine.start()
        if ready_event is not None:
            ready_event.set()
        engine.run()
    finally:
        engine.shutdown()
        srv.shutdown()
        srv.server_close()
    return 0
