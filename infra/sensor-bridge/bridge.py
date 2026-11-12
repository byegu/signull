#!/usr/bin/env python3
"""센서 MQTT → 서비스 REST 임시 중계기 (S15P31B104-205).

분석 서버가 생기기 전까지 브로커의 게이트웨이 `up` 묶음을 받아 서비스 서버
PUT /internal/v1/sensor-batches 로 넘긴다. 검증·저장은 서비스 서버(Spring, S15P31B104-23)가 하고,
이 중계기는 이름 변환·전달·재시도만 한다. 토픽·페이로드는 센서 MQTT 계약 초안(S15P31B104-108)을 따른다.

- 구독: signull/{env}/v1/gw/+/up (QoS 1), signull/{env}/v1/gw/+/status (QoS 1)
- MQTT 5, clean start 끔, 세션 만료 3600 s. 서버가 받았거나(200) 다시 보내도 소용없는 응답(400·409)일 때만 PUBACK 한다.
  401·5xx·연결 실패·그 밖의 응답은 ACK 하지 않고 지수 백오프로 같은 묶음을 다시 보낸다. 묶음은 한 번에 하나씩 순서대로 처리한다.
- `status` 는 게이트웨이 online/offline 을 로그·계수로만 남긴다. 저장하지 않는다.
- 설정은 환경변수만 읽는다. 토큰·비밀번호와 묶음 원소(items) 내용은 로그에 남기지 않는다.

예:
  CONTROL_SERVICE_TOKEN=... MQTT_PASSWORD=... SIGNULL_ENV=dev python3 bridge.py
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import queue
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

PATH = "/internal/v1/sensor-batches"
TOPIC_RE = re.compile(r"^signull/([^/]+)/v1/gw/([^/]+)/(up|status)$")
ACK_STATUSES = {200, 400, 409}  # 이 밖의 응답은 다시 보낸다(!137 병합 전 404 포함)

log = logging.getLogger("sensor-bridge")


def iso_ms(ms) -> str | None:
    """UTC epoch ms → ISO 8601(UTC, 밀리초). 정수가 아니면 None 을 돌려 서버가 bad_published_at 으로 거부하게 둔다."""
    if isinstance(ms, bool) or not isinstance(ms, int):
        return None
    try:
        t = dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def convert(up: dict) -> dict:
    """MQTT `up` 페이로드(snake_case) → 서비스 묶음(camelCase). 값 검사는 서버가 하므로 여기서는 이름만 바꾼다.

    items 는 게이트웨이 JSONL 줄 그대로 넘긴다(고치지 않음).
    """
    return {
        "schemaVersion": up.get("v"),
        "gatewayId": up.get("gateway_id"),
        "gwBootId": up.get("gw_boot_id"),
        "seq": up.get("seq"),
        "dataKind": up.get("data_kind"),
        "recordFile": up.get("record_file"),
        "recordFrom": up.get("record_from"),
        "publishedAt": iso_ms(up.get("t_publish_ms")),
        "items": up.get("items"),
    }


def parse_topic(topic: str) -> tuple[str, str, str] | None:
    """토픽 → (env, gatewayId, 종류). 계약 형식이 아니면 None."""
    m = TOPIC_RE.match(topic)
    return (m.group(1), m.group(2), m.group(3)) if m else None


@dataclass
class Config:
    env: str
    service_url: str
    token: str
    mqtt_host: str = "mosquitto"
    mqtt_port: int = 1883
    mqtt_username: str | None = "sensor-bridge"
    mqtt_password: str | None = None
    mqtt_client_id: str = ""
    mqtt_tls_ca: str | None = None
    keepalive: int = 30
    session_expiry: int = 3600
    receive_maximum: int = 20
    http_timeout: float = 10.0
    retry_initial: float = 1.0
    retry_max: float = 60.0
    stats_interval: float = 60.0

    @staticmethod
    def from_env(environ=os.environ) -> "Config":
        def secret(name: str) -> str | None:
            # NAME_FILE 이 있으면 파일에서 읽는다(Compose secrets·마운트용)
            path = environ.get(name + "_FILE")
            if path:
                with open(path, encoding="utf-8") as f:
                    return f.read().strip() or None
            return environ.get(name) or None

        env = environ.get("SIGNULL_ENV", "").strip()
        if not re.fullmatch(r"[a-z0-9_-]{1,16}", env):
            raise SystemExit("SIGNULL_ENV 가 필요합니다(local·dev·prod).")
        token = secret("CONTROL_SERVICE_TOKEN")
        if not token:
            raise SystemExit("CONTROL_SERVICE_TOKEN 이 필요합니다.")
        return Config(
            env=env,
            service_url=environ.get("SERVICE_BASE_URL", "http://api:8080").rstrip("/"),
            token=token,
            mqtt_host=environ.get("MQTT_HOST", "mosquitto"),
            mqtt_port=int(environ.get("MQTT_PORT", "1883")),
            mqtt_username=environ.get("MQTT_USERNAME", "sensor-bridge") or None,
            mqtt_password=secret("MQTT_PASSWORD"),
            mqtt_client_id=environ.get("MQTT_CLIENT_ID") or f"signull-sensor-bridge-{env}",
            mqtt_tls_ca=environ.get("MQTT_TLS_CA") or None,
            keepalive=int(environ.get("MQTT_KEEPALIVE_S", "30")),
            session_expiry=int(environ.get("MQTT_SESSION_EXPIRY_S", "3600")),
            receive_maximum=int(environ.get("MQTT_RECEIVE_MAXIMUM", "20")),
            http_timeout=float(environ.get("BRIDGE_HTTP_TIMEOUT_S", "10")),
            retry_initial=float(environ.get("BRIDGE_RETRY_INITIAL_S", "1")),
            retry_max=float(environ.get("BRIDGE_RETRY_MAX_S", "60")),
            stats_interval=float(environ.get("BRIDGE_STATS_INTERVAL_S", "60")),
        )


@dataclass
class Message:
    topic: str
    payload: bytes
    mid: int
    qos: int


@dataclass
class Stats:
    """로그로 내보내는 계수. 프로세스 안에만 있고 저장하지 않는다."""
    counts: dict = field(default_factory=dict)
    gateways: dict = field(default_factory=dict)  # gatewayId → 마지막 status state
    lock: threading.Lock = field(default_factory=threading.Lock)

    def inc(self, key: str, n: int = 1) -> None:
        with self.lock:
            self.counts[key] = self.counts.get(key, 0) + n

    def snapshot(self) -> dict:
        with self.lock:
            return {"counts": dict(self.counts), "gateways": dict(self.gateways)}


def put_batch(url: str, token: str, body: dict, timeout: float) -> tuple[int | None, dict | None]:
    """서비스 서버로 묶음 하나를 보낸다. (HTTP 상태, 응답 JSON) — 연결 실패면 (None, None)."""
    req = urllib.request.Request(url + PATH, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), method="PUT",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, _json(r.read())
    except urllib.error.HTTPError as e:
        return e.code, _json(e.read())
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("서비스 서버 연결 실패: %s", e.__class__.__name__)
        return None, None


def _json(raw: bytes) -> dict | None:
    try:
        v = json.loads(raw.decode("utf-8"))
        return v if isinstance(v, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


class Relay:
    """MQTT 메시지 하나를 판정·전달하고 언제 ACK 할지 정한다. MQTT 클라이언트와 분리해 시험할 수 있게 했다.

    ack(mid, qos) 는 처리가 끝난 메시지에만 부른다. 재시도 중 stop 이 켜지면 ACK 하지 않고 돌아온다
    (브로커가 세션에 남겨 두었다가 다음 연결에 다시 보낸다).
    """

    def __init__(self, cfg: Config, ack: Callable[[int, int], None], stats: Stats | None = None,
                 send: Callable[[str, str, dict, float], tuple[int | None, dict | None]] = put_batch,
                 stop: threading.Event | None = None):
        self.cfg, self.ack, self.send = cfg, ack, send
        self.stats = stats or Stats()
        self.stop = stop or threading.Event()

    def handle(self, m: Message) -> bool:
        """메시지 하나 처리. ACK 했으면 True."""
        parsed = parse_topic(m.topic)
        if parsed is None or parsed[0] != self.cfg.env:
            self.stats.inc("unknown_topic")
            log.warning("계약 밖 토픽이라 버림")
            return self._ack(m)
        _, gateway, kind = parsed
        try:
            data = json.loads(m.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            data = None
        if not isinstance(data, dict):
            self.stats.inc(f"{kind}_bad_json")
            log.warning("JSON 객체가 아니라 버림 gateway=%s kind=%s", gateway, kind)
            return self._ack(m)
        if data.get("gateway_id") != gateway:
            self.stats.inc("topic_payload_mismatch")
            log.warning("토픽과 페이로드 gateway_id 가 달라 버림 topic_gateway=%s", gateway)
            return self._ack(m)
        if kind == "status":
            return self._status(m, gateway, data)
        return self._up(m, gateway, data)

    def _status(self, m: Message, gateway: str, data: dict) -> bool:
        state = data.get("state")
        state = state if state in ("online", "offline") else "unknown"
        with self.stats.lock:
            self.stats.gateways[gateway] = state
        self.stats.inc(f"status_{state}")
        log.info("게이트웨이 상태 gateway=%s state=%s", gateway, state)
        return self._ack(m)

    def _up(self, m: Message, gateway: str, data: dict) -> bool:
        body = convert(data)
        seq = data.get("seq")
        delay = self.cfg.retry_initial
        attempt = 0
        while True:
            attempt += 1
            status, resp = self.send(self.cfg.service_url, self.cfg.token, body, self.cfg.http_timeout)
            if status == 200:
                d = (resp or {}).get("data") or {}
                self.stats.inc("up_duplicate" if d.get("duplicate") else "up_stored")
                rejected = d.get("rejected")
                n_rej = len(rejected) if isinstance(rejected, list) else 0
                if n_rej:
                    self.stats.inc("items_rejected", n_rej)
                log.info("전달 gateway=%s seq=%s duplicate=%s accepted=%s overlapped=%s rejected=%d missingBefore=%s",
                         gateway, seq, d.get("duplicate"), d.get("accepted"), d.get("overlapped"), n_rej, d.get("missingBefore"))
                return self._ack(m)
            if status == 400:
                reason = (((resp or {}).get("error") or {}).get("details") or {}).get("reason")
                self.stats.inc("up_rejected_400")
                log.warning("서버가 묶음을 거부함(재시도 안 함) gateway=%s seq=%s reason=%s", gateway, seq, reason)
                return self._ack(m)
            if status == 409:
                self.stats.inc("up_conflict_409")
                log.warning("같은 (gatewayId, gwBootId, seq)에 다른 내용이 이미 있음(재시도 안 함) gateway=%s seq=%s", gateway, seq)
                return self._ack(m)
            self.stats.inc("up_retry")
            log.warning("전달 실패, %.1f s 뒤 다시 보냄 gateway=%s seq=%s status=%s attempt=%d",
                        delay, gateway, seq, status if status is not None else "연결 실패", attempt)
            if self.stop.wait(delay):
                return False
            delay = min(delay * 2, self.cfg.retry_max)

    def _ack(self, m: Message) -> bool:
        if m.qos > 0:
            self.ack(m.mid, m.qos)
        return True


def make_client(cfg: Config):
    """paho-mqtt 2.x 클라이언트와 CONNECT 속성을 만든다. MQTT 5, 수동 ACK, 세션 유지(clean start 끔은 connect 에서)."""
    import paho.mqtt.client as mqtt
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.properties import Properties

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.mqtt_client_id,
                         protocol=mqtt.MQTTv5, manual_ack=True)
    if cfg.mqtt_username:
        client.username_pw_set(cfg.mqtt_username, cfg.mqtt_password)
    if cfg.mqtt_tls_ca:
        client.tls_set(ca_certs=cfg.mqtt_tls_ca)
    client.reconnect_delay_set(1, 60)
    props = Properties(PacketTypes.CONNECT)
    props.SessionExpiryInterval = cfg.session_expiry
    props.ReceiveMaximum = cfg.receive_maximum  # ACK 안 한 묶음이 이만큼 쌓이면 브로커가 더 보내지 않는다
    return client, props


def run(cfg: Config) -> int:  # pragma: no cover - 실제 브로커가 필요해 단위 시험에서 제외
    from paho.mqtt.subscribeoptions import SubscribeOptions

    stop = threading.Event()
    stats = Stats()
    inbox: "queue.Queue[Message]" = queue.Queue()
    client, props = make_client(cfg)
    relay = Relay(cfg, ack=lambda mid, qos: client.ack(mid, qos), stats=stats, stop=stop)
    topics = [f"signull/{cfg.env}/v1/gw/+/up", f"signull/{cfg.env}/v1/gw/+/status"]

    def on_connect(c, _u, _flags, reason, _props):
        if reason.is_failure:
            log.error("브로커 연결 거부: %s", reason)
            return
        log.info("브로커 연결 %s:%s session_present=%s", cfg.mqtt_host, cfg.mqtt_port, _flags.session_present)
        c.subscribe([(t, SubscribeOptions(qos=1)) for t in topics])

    def on_disconnect(_c, _u, _flags, reason, _props):
        log.warning("브로커 연결 끊김: %s", reason)

    def on_message(_c, _u, msg):
        # 네트워크 스레드를 막지 않도록 작업 스레드로 넘긴다(재시도 중에도 keepalive 유지)
        inbox.put(Message(msg.topic, msg.payload, msg.mid, msg.qos))

    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message

    def worker():
        while not stop.is_set():
            try:
                m = inbox.get(timeout=1)
            except queue.Empty:
                continue
            try:
                relay.handle(m)
            except Exception:  # 한 메시지 오류로 중계기 전체가 멈추지 않게 한다. ACK 하지 않아 다음 연결에 다시 온다
                stats.inc("handler_error")
                log.exception("메시지 처리 오류")

    def reporter():
        while not stop.wait(cfg.stats_interval):
            log.info("계수 %s", json.dumps(stats.snapshot(), ensure_ascii=False, sort_keys=True))

    def shutdown(*_):
        stop.set()
        client.disconnect()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    threading.Thread(target=worker, name="relay", daemon=True).start()
    threading.Thread(target=reporter, name="stats", daemon=True).start()

    log.info("시작 env=%s service=%s broker=%s:%s user=%s", cfg.env, cfg.service_url, cfg.mqtt_host, cfg.mqtt_port,
             cfg.mqtt_username or "-")
    while not stop.is_set():
        try:
            client.connect(cfg.mqtt_host, cfg.mqtt_port, keepalive=cfg.keepalive, clean_start=False, properties=props)
            break
        except OSError as e:
            log.warning("브로커 접속 실패, 5 s 뒤 다시: %s", e.__class__.__name__)
            stop.wait(5)
    if stop.is_set():
        return 0
    client.loop_forever(retry_first_connection=True)
    log.info("종료 %s", json.dumps(stats.snapshot(), ensure_ascii=False, sort_keys=True))
    return 0


def main() -> int:  # pragma: no cover
    logging.basicConfig(level=os.environ.get("BRIDGE_LOG_LEVEL", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s %(message)s", stream=sys.stdout)
    return run(Config.from_env())


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
