"""수집부 설정 값(잠정 기본값, 00-decisions). 환경변수는 읽지 않는다 — `glasspipe.config.GlasspipeConfig.ingest_config()`
(GLASSPIPE_* 이름, I4 소유)가 이 객체를 만든다. 비밀값은 repr 에 남기지 않는다.

주요 기본값: 계정 glasses-analyzer, client id signull-glasses-analyzer-{env}, clean start 켬(backlog 재생 없음),
큐 2000 메시지(drop_oldest), 버퍼 120 s, lateness 1 s(S15P31B104-237·236: 3 s → 1 s, 센서 묶음 초과 지연 p99 1.05 s), max_lag 120 s(0 이면 끔 — 기록 재생 시험용),
송신원/고사실 2000, 관측/송신원 10000, 전체 관측 500000.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..contract.errors import ConfigError

ENV_RE = re.compile(r"^[a-z0-9_-]{1,16}$")


@dataclass(frozen=True)
class IngestConfig:
    """수집부 설정 값. 단위는 이름 끝(_s 초, _ms 밀리초) 기준."""

    env: str
    mqtt_host: str = "mosquitto"
    mqtt_port: int = 1883
    mqtt_username: str | None = "glasses-analyzer"
    mqtt_password: str | None = field(default=None, repr=False)
    mqtt_client_id: str = ""
    mqtt_tls_ca: str | None = None
    keepalive_s: int = 30
    clean_start: bool = True
    session_expiry_s: int = 0
    queue_max: int = 2000
    buffer_s: float = 120.0
    lateness_s: float = 1.0
    max_lag_s: float = 120.0
    max_sources_per_room: int = 2000
    max_obs_per_source: int = 10_000
    max_total_obs: int = 500_000
    dedup_boot_keys: int = 256
    dedup_files: int = 256

    def __post_init__(self):
        if not ENV_RE.match(self.env or ""):
            raise ConfigError("SIGNULL_ENV 형식 오류(local·dev·prod)")
        if not self.mqtt_client_id:
            object.__setattr__(self, "mqtt_client_id", f"signull-glasses-analyzer-{self.env}")
        for name in ("queue_max", "max_sources_per_room", "max_obs_per_source", "max_total_obs"):
            if getattr(self, name) < 1:
                raise ConfigError(f"{name} 는 1 이상")
        if self.buffer_s <= 0 or self.lateness_s < 0 or self.max_lag_s < 0:
            raise ConfigError("buffer_s > 0, lateness_s ≥ 0, max_lag_s ≥ 0")

    @property
    def buffer_ms(self) -> int:
        return int(round(self.buffer_s * 1000))

    @property
    def lateness_ms(self) -> int:
        return int(round(self.lateness_s * 1000))

    @property
    def max_lag_ms(self) -> int | None:
        """None = backlog 판정 끔."""
        return int(round(self.max_lag_s * 1000)) if self.max_lag_s > 0 else None

    def topics(self) -> list[str]:
        return [f"signull/{self.env}/v1/gw/+/up", f"signull/{self.env}/v1/gw/+/status"]
