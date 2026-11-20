"""분석기 전체 설정(I4). 환경변수 → `GlasspipeConfig`, 시작 단계 검증, 비밀값 마스킹.

환경변수 이름은 I5(infra) 가 compose 에 정한 것을 그대로 쓴다(바꾸지 않는다).
- GLASSPIPE_ENV(필수: dev|prod)
- GLASSPIPE_MQTT_HOST(mosquitto) GLASSPIPE_MQTT_PORT(1883) GLASSPIPE_MQTT_USERNAME() GLASSPIPE_MQTT_PASSWORD(비밀)
- GLASSPIPE_MQTT_TOPIC(signull/{env}/v1/gw/+/up) — 토픽의 {env} 가 수집부 토픽 검사 기준이 된다(로컬은 GLASSPIPE_ENV=dev, 토픽 local)
- GLASSPIPE_API_BASE_URL() GLASSPIPE_API_TOKEN(비밀). dev 에서 API 주소가 비면 사건을 stdout 으로 쓰는 LogSink.
- GLASSPIPE_DETECT_BUNDLE_ID() GLASSPIPE_DETECT_BUNDLE_SHA256() GLASSPIPE_FPMAP_ID() GLASSPIPE_BUNDLE_ROOT(/bundles)
- GLASSPIPE_CONTEXT_FILE() GLASSPIPE_STATE_DIR(/var/lib/glasspipe) GLASSPIPE_HTTP_PORT(8090)
- GLASSPIPE_ALLOW_DEV_DETECTOR(false, prod 금지) GLASSPIPE_BUFFER_SECONDS(120) GLASSPIPE_QUEUE_MAX(수집부 기본) GLASSPIPE_LOG_LEVEL(INFO)
- 세션 문맥(ar-1): GLASSPIPE_CONTEXT_SOURCE(api|file, 비면 문맥 파일 있으면 file → API 주소 있으면 api → file)
  GLASSPIPE_CONTEXT_POLL_S(5) GLASSPIPE_FPMAP_MAP_FILE(선택, {roomId: fpmapId} JSON. 없으면 GLASSPIPE_FPMAP_ID 전역)
- 추가(보고함, 수집부 전달용 선택값): GLASSPIPE_MQTT_CLIENT_ID GLASSPIPE_MQTT_TLS_CA GLASSPIPE_MQTT_KEEPALIVE_S
  GLASSPIPE_MQTT_CLEAN_START GLASSPIPE_MQTT_SESSION_EXPIRY_S GLASSPIPE_LATENESS_S
  GLASSPIPE_MAX_LAG_S(기록 재생 REPLAY 는 0 — 아니면 stale_backlog 로 버려짐) GLASSPIPE_MAX_SOURCES_PER_ROOM
  GLASSPIPE_MAX_OBS_PER_SOURCE GLASSPIPE_MAX_TOTAL_OBS GLASSPIPE_STATUS_LOG_S(60, 상태·게이트웨이 요약 로그 주기). 비밀 두 개는 `<이름>_FILE`(파일 경로) 변형도 받는다.
- 시연 모드(S15P31B104-230, `glasspipe.detect.demo`): GLASSPIPE_DEMO_MODE(false)
  GLASSPIPE_DEMO_TOKENS(등록 안경 device_token, 쉼표·공백 구분) GLASSPIPE_DEMO_TOKENS_FILE(같은 값, 줄마다 하나 또는 JSON 배열, # 주석)
  GLASSPIPE_DEMO_THRESHOLD_RAISE(2.0, 로짓) GLASSPIPE_DEMO_TOKEN_BONUS(5.0, 로짓, 상승량보다 커야 함). 두 값은 잠정이다.
- 서버 1세션 보정(S15P31B104-240, `glasspipe.calibrate`, 08 문서): GLASSPIPE_CALIB_ENABLED(false)
  GLASSPIPE_CALIB_TOKEN(비밀, 켜면 필수 — 보정 HTTP 요청 Bearer, `_FILE` 변형) GLASSPIPE_CALIB_DIR(<STATE_DIR>/calibration)
  GLASSPIPE_CALIB_TARGET_PATTERNS(?P1, 쉼표 구분 name_pattern_id) GLASSPIPE_CALIB_AUTO_ACTIVATE(true, 게이트 통과 시 바로 활성).
- 대상 안경 재등장 = 새 트랙(S15P31B104-242, `glasspipe.track.manager`): GLASSPIPE_TARGET_EPISODE_GAP_S(30, 초.
  0·off 면 끔) — 대상 안경 광고가 이 시간 이상 끊겼다가 다시 오면 옛 트랙을 만료하고 새 트랙(새 사건·자리 재판정)으로 시작.
  GLASSPIPE_TARGET_NAME_PATTERNS(?P1, 쉼표·공백 구분 name_pattern_id) — 대상 판별(수신기 NAMEPAT 1번 x01 이 헤더 없는
  실시간에서 ?P1). 다른 송신원은 기존 규칙(TTL 전까지 같은 트랙).
  GLASSPIPE_TARGET_LOCK_SEAT(true) — 대상 안경 트랙은 첫 확정 자리를 트랙 동안 고정(자리 바뀜·반복 알림 방지).

규칙
- 빈 문자열은 설정 안 함과 같다(compose 가 선택값을 빈 값으로 넘길 수 있음).
- 비밀값은 repr·로그·/status 에 나오지 않는다(`redacted()` 사용).
- 알고리즘 값(k/n, HMM 임계 등)은 번들에 있고 여기 두지 않는다. 아래 내부 기본값은 잠정(00-decisions)이며 env 로 노출하지 않는다.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Mapping

from .contract.errors import ConfigError

ENVS = ("dev", "prod")
_TOPIC_RE = re.compile(r"^signull/([a-z0-9_-]{1,16})/v1/gw/\+/up$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
SECRET_FIELDS = ("mqtt_password", "api_token", "calib_token")
COUNT_FIELDS = ("demo_tokens",)  # 로그·/status 에 개수만


@dataclass(frozen=True)
class GlasspipeConfig:
    """분석기 설정 값. 생성 시 `validate()` 로 형식·환경 규칙을 검사한다."""

    env: str
    mqtt_host: str = "mosquitto"
    mqtt_port: int = 1883
    mqtt_username: str | None = "glasses-analyzer"
    mqtt_password: str | None = field(default=None, repr=False)
    mqtt_topic: str = ""
    api_base_url: str | None = None
    api_token: str | None = field(default=None, repr=False)
    detect_bundle_id: str | None = None
    detect_bundle_sha256: str | None = None
    fpmap_id: str | None = None
    bundle_root: Path = Path("/bundles")
    context_file: Path | None = None
    context_source: str = ""             # api|file. 비면: 문맥 파일이 있으면 file, 아니면 API 주소가 있으면 api, 둘 다 없으면 file(빈 목록)
    context_poll_s: float = 5.0
    fpmap_map_file: Path | None = None   # {roomId: fpmapId} JSON(선택)
    state_dir: Path | None = Path("/var/lib/glasspipe")
    http_port: int = 8090
    allow_dev_detector: bool = False
    buffer_seconds: float = 120.0
    queue_max: int | None = None
    log_level: str = "INFO"
    # ---- 수집부(I1 IngestConfig) 전달값. None = 수집부 기본값
    mqtt_client_id: str | None = None
    mqtt_tls_ca: str | None = None
    mqtt_keepalive_s: int | None = None
    mqtt_clean_start: bool | None = None
    mqtt_session_expiry_s: int | None = None
    lateness_s: float | None = None
    max_lag_s: float | None = None       # 0 = backlog 판정 끔(기록 재생 REPLAY 시험은 반드시 0)
    max_sources_per_room: int | None = None
    max_obs_per_source: int | None = None
    max_total_obs: int | None = None
    # ---- 내부 잠정 기본값(env 아님)
    tick_s: float = 0.25                  # 메인 루프 주기(창 hop 1 s 와 별개). 1 s → 0.25 s(S15P31B104-237·236 공통)
    detect_queue_max: int = 30
    track_ttl_ms: int = 900_000           # 트랙 만료 15 분(잠정, 00-decisions)
    detect_span_s: float = 60.0           # 탐지기 describe() 에 창 길이가 없을 때 넘길 관측 범위
    liveness_stale_s: float = 15.0        # /healthz 503 기준(메인 루프 하트비트)
    watchdog_exit_s: float = 120.0        # 이 이상 멈추면 프로세스 종료(exit 1) → restart 정책
    inference_stall_s: float = 30.0       # 추론 작업 하나가 이보다 오래 걸리면 추론 장애로 표시
    max_catchup_ticks: int = 30           # 한 고사실이 이만큼 밀리면 최신 창으로 건너뜀(계수)
    context_reload_s: float = 10.0
    sink_timeout_s: float = 10.0
    sink_outbox_max: int = 1000
    sink_update_interval_s: float = 10.0  # 같은 상태 갱신 최대 10 s 1회
    sink_backoff_initial_s: float = 1.0
    sink_backoff_max_s: float = 60.0
    sink_404_max_attempts: int = 5
    sink_unready_after_failures: int = 5
    shutdown_flush_s: float = 5.0
    status_log_interval_s: float = 60.0
    # 자리 마감 확정(S15P31B104-237): 트랙 첫 관측 뒤 이 초까지 임계 미달이면 argmax 로 확정. None = 끔(env 0·off)
    locate_deadline_s: float | None = 7.0
    # ---- 시연 모드(S15P31B104-230). 로짓 단위, 잠정값
    demo_mode: bool = False
    demo_tokens: frozenset = field(default=frozenset(), repr=False)
    demo_threshold_raise: float = 2.0
    demo_token_bonus: float = 5.0
    # ---- 서버 1세션 보정(S15P31B104-240). 기본 꺼짐
    calib_enabled: bool = False
    calib_token: str | None = field(default=None, repr=False)
    calib_dir: Path | None = None             # None = <state_dir>/calibration
    calib_target_patterns: tuple = ("?P1",)   # 대상(안경) name_pattern_id. 수신기 이름 패턴 1번(x01)이 헤더 없는 실시간에서 ?P1
    calib_auto_activate: bool = True
    # ---- 대상 안경 재등장 = 새 트랙(S15P31B104-242). None = 끔
    target_episode_gap_s: float | None = 30.0
    target_name_patterns: tuple = ("?P1",)
    target_lock_seat: bool = True

    def __post_init__(self):
        if not self.context_source:
            src = "file" if self.context_file else ("api" if self.api_base_url else "file")
            object.__setattr__(self, "context_source", src)
        if not self.mqtt_topic:
            object.__setattr__(self, "mqtt_topic", f"signull/{self.env}/v1/gw/+/up")
        self.validate()

    # ------------------------------------------------------------ 검증

    def validate(self) -> None:
        if self.env not in ENVS:
            raise ConfigError("GLASSPIPE_ENV 는 dev|prod")
        if not _TOPIC_RE.match(self.mqtt_topic):
            raise ConfigError("GLASSPIPE_MQTT_TOPIC 형식 오류(signull/{env}/v1/gw/+/up)")
        if not (1 <= self.mqtt_port <= 65535) or not (1 <= self.http_port <= 65535):
            raise ConfigError("포트 범위 오류")
        if self.api_base_url and not re.match(r"^https?://[^\s/]+", self.api_base_url):
            raise ConfigError("GLASSPIPE_API_BASE_URL 은 http(s)://host[:port]")
        for name in ("detect_bundle_id", "fpmap_id"):
            v = getattr(self, name)
            if v is not None and not _ID_RE.match(v):
                raise ConfigError(f"GLASSPIPE_{name.upper()} 형식 오류(영문·숫자·._-)")
        if self.detect_bundle_sha256 is not None and not _SHA_RE.match(self.detect_bundle_sha256):
            raise ConfigError("GLASSPIPE_DETECT_BUNDLE_SHA256 은 소문자 hex 64자")
        if self.buffer_seconds <= 0:
            raise ConfigError("GLASSPIPE_BUFFER_SECONDS > 0")
        if self.queue_max is not None and self.queue_max < 1:
            raise ConfigError("GLASSPIPE_QUEUE_MAX ≥ 1")
        if self.context_source not in ("api", "file"):
            raise ConfigError("GLASSPIPE_CONTEXT_SOURCE 는 api|file")
        if self.context_source == "api" and not self.api_base_url:
            raise ConfigError("GLASSPIPE_CONTEXT_SOURCE=api 는 GLASSPIPE_API_BASE_URL 필요")
        if not self.status_log_interval_s >= 1:
            raise ConfigError("GLASSPIPE_STATUS_LOG_S ≥ 1")
        if self.locate_deadline_s is not None and not self.locate_deadline_s > 0:
            raise ConfigError("GLASSPIPE_LOCATE_DEADLINE_S > 0 (끄려면 0 또는 off)")
        if self.target_episode_gap_s is not None and not self.target_episode_gap_s > 0:
            raise ConfigError("GLASSPIPE_TARGET_EPISODE_GAP_S > 0 (끄려면 0 또는 off)")
        if not 0.05 <= self.tick_s <= 1.0:
            raise ConfigError("GLASSPIPE_TICK_S 는 0.05~1.0")
        if not self.context_poll_s > 0:
            raise ConfigError("GLASSPIPE_CONTEXT_POLL_S > 0")
        if self.demo_mode:
            if not self.demo_tokens:
                raise ConfigError("GLASSPIPE_DEMO_MODE=true 는 GLASSPIPE_DEMO_TOKENS(_FILE) 에 등록 안경 ID 가 필요합니다")
            if not self.demo_threshold_raise >= 0:
                raise ConfigError("GLASSPIPE_DEMO_THRESHOLD_RAISE ≥ 0")
            if not self.demo_token_bonus > self.demo_threshold_raise:
                raise ConfigError("GLASSPIPE_DEMO_TOKEN_BONUS 는 GLASSPIPE_DEMO_THRESHOLD_RAISE 보다 커야 합니다")
        if self.calib_enabled:
            if not self.calib_token or len(self.calib_token) < 16:
                raise ConfigError("GLASSPIPE_CALIB_ENABLED=true 는 GLASSPIPE_CALIB_TOKEN(16자 이상)이 필요합니다")
            if self.calib_root is None:
                raise ConfigError("GLASSPIPE_CALIB_ENABLED=true 는 GLASSPIPE_CALIB_DIR 또는 GLASSPIPE_STATE_DIR 이 필요합니다")
            if not self.calib_target_patterns or not all(isinstance(x, str) and x for x in self.calib_target_patterns):
                raise ConfigError("GLASSPIPE_CALIB_TARGET_PATTERNS 가 비었습니다")
        if self.log_level not in _LOG_LEVELS:
            raise ConfigError("GLASSPIPE_LOG_LEVEL 은 DEBUG|INFO|WARNING|ERROR|CRITICAL")
        if self.env == "prod":
            if self.allow_dev_detector:
                raise ConfigError("prod 에서 GLASSPIPE_ALLOW_DEV_DETECTOR=true 는 허용하지 않습니다")
            missing = [n for n, v in (("GLASSPIPE_API_BASE_URL", self.api_base_url),
                                      ("GLASSPIPE_API_TOKEN", self.api_token),
                                      ("GLASSPIPE_MQTT_PASSWORD", self.mqtt_password),
                                      ("GLASSPIPE_DETECT_BUNDLE_ID", self.detect_bundle_id),
                                      ("GLASSPIPE_DETECT_BUNDLE_SHA256", self.detect_bundle_sha256)) if not v]
            if missing:
                raise ConfigError("prod 필수값 누락: " + ",".join(missing))

    # ------------------------------------------------------------ 파생 값

    @property
    def topic_env(self) -> str:
        """토픽 `signull/{env}/...` 의 env(수집부 토픽 검사 기준)."""
        return _TOPIC_RE.match(self.mqtt_topic).group(1)

    @property
    def detect_bundle_dir(self) -> Path | None:
        return self.bundle_root / "detect" / self.detect_bundle_id if self.detect_bundle_id else None

    def fpmap_path(self, fpmap_id: str | None) -> Path | None:
        """`<bundle_root>/fpmap/<id>.json`. 고사실 문맥의 fpmap_id 가 우선, 없으면 GLASSPIPE_FPMAP_ID."""
        fid = fpmap_id or self.fpmap_id
        if not fid or not _ID_RE.match(fid):
            return None
        return self.bundle_root / "fpmap" / f"{fid}.json"

    @property
    def calib_root(self) -> Path | None:
        """보정 저장소 폴더(쓰기 가능해야 함). GLASSPIPE_CALIB_DIR, 없으면 <state_dir>/calibration."""
        if self.calib_dir is not None:
            return self.calib_dir
        return self.state_dir / "calibration" if self.state_dir is not None else None

    def ingest_config(self):
        """수집부(I1) `IngestConfig` 를 GLASSPIPE_* 값으로 만든다. 수집부 env 이름의 단일 기준은 이 파일이다."""
        from .ingest.config import IngestConfig

        kw = dict(env=self.topic_env, mqtt_host=self.mqtt_host, mqtt_port=self.mqtt_port,
                  mqtt_username=self.mqtt_username, mqtt_password=self.mqtt_password,
                  buffer_s=self.buffer_seconds)
        optional = {"queue_max": self.queue_max, "mqtt_client_id": self.mqtt_client_id,
                    "mqtt_tls_ca": self.mqtt_tls_ca, "keepalive_s": self.mqtt_keepalive_s,
                    "clean_start": self.mqtt_clean_start, "session_expiry_s": self.mqtt_session_expiry_s,
                    "lateness_s": self.lateness_s, "max_lag_s": self.max_lag_s,
                    "max_sources_per_room": self.max_sources_per_room,
                    "max_obs_per_source": self.max_obs_per_source, "max_total_obs": self.max_total_obs}
        kw.update({k: v for k, v in optional.items() if v is not None})
        try:
            return IngestConfig(**kw)
        except TypeError as e:  # 수집부 필드 이름이 바뀐 경우
            raise ConfigError(f"IngestConfig 필드 불일치: {e}") from None

    def redacted(self) -> dict:
        """로그·/status 용 dict. 비밀값은 설정 여부만."""
        out = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if f.name in SECRET_FIELDS:
                out[f.name] = "***" if v else None
            elif f.name in COUNT_FIELDS:
                out[f.name] = len(v)
            elif isinstance(v, tuple):
                out[f.name] = list(v)
            elif isinstance(v, Path):
                out[f.name] = str(v)
            else:
                out[f.name] = v
        return out

    def __repr__(self) -> str:  # dataclass repr 대신(비밀 마스킹 보장)
        return "GlasspipeConfig(" + ", ".join(f"{k}={v!r}" for k, v in self.redacted().items()) + ")"

    __str__ = __repr__

    # ------------------------------------------------------------ 환경변수

    @staticmethod
    def from_env(environ: Mapping[str, str] | None = None) -> "GlasspipeConfig":
        env = os.environ if environ is None else environ

        def get(name: str) -> str | None:
            v = env.get(name)
            if v is None:
                return None
            v = v.strip()
            return v or None

        def secret(name: str) -> str | None:
            path = get(name + "_FILE")
            if path:
                try:
                    with open(path, encoding="utf-8") as f:
                        return f.read().strip() or None
                except OSError as e:
                    raise ConfigError(f"{name}_FILE 을 읽을 수 없습니다: {e.__class__.__name__}") from None
            return get(name)

        def num(name: str, default, typ):
            raw = get(name)
            if raw is None:
                return default
            try:
                return typ(raw)
            except ValueError:
                raise ConfigError(f"{name} 형식 오류") from None

        def flag(name: str, default: bool) -> bool:
            raw = get(name)
            if raw is None:
                return default
            if raw.lower() in ("1", "true", "yes", "on"):
                return True
            if raw.lower() in ("0", "false", "no", "off"):
                return False
            raise ConfigError(f"{name} 는 true/false")

        def deadline(name: str, default: float) -> float | None:
            """초(> 0). 비우면 기본값, 0·off·none·false 면 끔(None)."""
            raw = get(name)
            if raw is None:
                return default
            if raw.lower() in ("0", "off", "none", "false"):
                return None
            try:
                return float(raw)
            except ValueError:
                raise ConfigError(f"{name} 형식 오류(초 또는 off)") from None

        def path(name: str, default: str | None) -> Path | None:
            raw = get(name)
            raw = raw if raw is not None else default
            return Path(raw) if raw else None

        def demo_tokens() -> frozenset:
            from .detect.demo import parse_tokens
            vals = re.split(r"[\s,]+", get("GLASSPIPE_DEMO_TOKENS") or "")
            fpath = get("GLASSPIPE_DEMO_TOKENS_FILE")
            if fpath:
                try:
                    with open(fpath, encoding="utf-8") as f:
                        text = f.read()
                except OSError as e:
                    raise ConfigError(f"GLASSPIPE_DEMO_TOKENS_FILE 을 읽을 수 없습니다: {e.__class__.__name__}") from None
                if text.lstrip().startswith("["):
                    try:
                        arr = json.loads(text)
                    except ValueError:
                        raise ConfigError("GLASSPIPE_DEMO_TOKENS_FILE JSON 형식 오류") from None
                    if not isinstance(arr, list):
                        raise ConfigError("GLASSPIPE_DEMO_TOKENS_FILE 은 문자열 배열")
                    vals += [str(x) for x in arr]
                else:
                    vals += [ln.split("#", 1)[0].strip() for ln in text.splitlines()]
            return parse_tokens(vals)

        sha = get("GLASSPIPE_DETECT_BUNDLE_SHA256")
        return GlasspipeConfig(
            env=(get("GLASSPIPE_ENV") or ""),
            mqtt_host=get("GLASSPIPE_MQTT_HOST") or "mosquitto",
            mqtt_port=num("GLASSPIPE_MQTT_PORT", 1883, int),
            mqtt_username=get("GLASSPIPE_MQTT_USERNAME") or "glasses-analyzer",
            mqtt_password=secret("GLASSPIPE_MQTT_PASSWORD"),
            mqtt_topic=get("GLASSPIPE_MQTT_TOPIC") or "",
            api_base_url=(get("GLASSPIPE_API_BASE_URL") or "").rstrip("/") or None,
            api_token=secret("GLASSPIPE_API_TOKEN"),
            detect_bundle_id=get("GLASSPIPE_DETECT_BUNDLE_ID"),
            detect_bundle_sha256=sha.lower() if sha else None,
            fpmap_id=get("GLASSPIPE_FPMAP_ID"),
            bundle_root=path("GLASSPIPE_BUNDLE_ROOT", "/bundles"),
            context_file=path("GLASSPIPE_CONTEXT_FILE", None),
            context_source=(get("GLASSPIPE_CONTEXT_SOURCE") or "").lower(),
            context_poll_s=num("GLASSPIPE_CONTEXT_POLL_S", 5.0, float),
            fpmap_map_file=path("GLASSPIPE_FPMAP_MAP_FILE", None),
            state_dir=path("GLASSPIPE_STATE_DIR", "/var/lib/glasspipe"),
            http_port=num("GLASSPIPE_HTTP_PORT", 8090, int),
            allow_dev_detector=flag("GLASSPIPE_ALLOW_DEV_DETECTOR", False),
            buffer_seconds=num("GLASSPIPE_BUFFER_SECONDS", 120.0, float),
            queue_max=num("GLASSPIPE_QUEUE_MAX", None, int),
            log_level=(get("GLASSPIPE_LOG_LEVEL") or "INFO").upper(),
            mqtt_client_id=get("GLASSPIPE_MQTT_CLIENT_ID"),
            mqtt_tls_ca=get("GLASSPIPE_MQTT_TLS_CA"),
            mqtt_keepalive_s=num("GLASSPIPE_MQTT_KEEPALIVE_S", None, int),
            mqtt_clean_start=None if get("GLASSPIPE_MQTT_CLEAN_START") is None else flag("GLASSPIPE_MQTT_CLEAN_START", True),
            mqtt_session_expiry_s=num("GLASSPIPE_MQTT_SESSION_EXPIRY_S", None, int),
            lateness_s=num("GLASSPIPE_LATENESS_S", None, float),
            max_lag_s=num("GLASSPIPE_MAX_LAG_S", None, float),
            max_sources_per_room=num("GLASSPIPE_MAX_SOURCES_PER_ROOM", None, int),
            max_obs_per_source=num("GLASSPIPE_MAX_OBS_PER_SOURCE", None, int),
            max_total_obs=num("GLASSPIPE_MAX_TOTAL_OBS", None, int),
            status_log_interval_s=num("GLASSPIPE_STATUS_LOG_S", 60.0, float),
            locate_deadline_s=deadline("GLASSPIPE_LOCATE_DEADLINE_S", 7.0),
            tick_s=num("GLASSPIPE_TICK_S", 0.25, float),
            demo_mode=flag("GLASSPIPE_DEMO_MODE", False),
            demo_tokens=demo_tokens(),
            demo_threshold_raise=num("GLASSPIPE_DEMO_THRESHOLD_RAISE", 2.0, float),
            demo_token_bonus=num("GLASSPIPE_DEMO_TOKEN_BONUS", 5.0, float),
            calib_enabled=flag("GLASSPIPE_CALIB_ENABLED", False),
            calib_token=secret("GLASSPIPE_CALIB_TOKEN"),
            calib_dir=path("GLASSPIPE_CALIB_DIR", None),
            calib_target_patterns=tuple(x for x in re.split(r"[\s,]+", get("GLASSPIPE_CALIB_TARGET_PATTERNS") or "?P1")
                                        if x),
            calib_auto_activate=flag("GLASSPIPE_CALIB_AUTO_ACTIVATE", True),
            target_episode_gap_s=deadline("GLASSPIPE_TARGET_EPISODE_GAP_S", 30.0),
            target_lock_seat=flag("GLASSPIPE_TARGET_LOCK_SEAT", True),
            target_name_patterns=tuple(x for x in re.split(r"[\s,]+", get("GLASSPIPE_TARGET_NAME_PATTERNS") or "?P1") if x),
        )
