"""MQTT 구독 수집원(`ObservationSource` 구현). 분석 전용 읽기 계정, MQTT 5, QoS 1, 자동 ACK.

스레드 구성
- paho 네트워크 스레드(`loop_start`): `on_message` 는 (토픽, 페이로드, 도착 시각)을 제한 큐에 넣기만 한다(막히지 않음).
  큐가 차면 가장 오래된 메시지를 버리고 `queue_drop` 으로 센다(drop_oldest).
- 수집 작업 스레드: 큐에서 꺼내 `Ingestor.handle_message` 로 처리한다. 추론·전송과 무관하게 돈다.
- 엔진(소비자)은 버퍼 읽기 API(`window`, `source_obs`, `watermark_ms` …)만 쓴다.

clean start 기본 켬(01 §4.11: 재연결 뒤 backlog 재생 없음). 접속 정보·비밀은 IngestConfig(GlasspipeConfig.ingest_config() 가 GLASSPIPE_* 에서 만듦).
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from typing import Callable

from ..contract.errors import RejectReason
from ..contract.interfaces import ContextProvider
from ..contract.types import IngestStats, Observation
from .config import IngestConfig
from .pipeline import IngestCounters, Ingestor

log = logging.getLogger("glasspipe.ingest.mqtt")


class DropOldestQueue:
    """상한이 있는 FIFO. 가득 차면 가장 오래된 원소를 버리고 버린 수를 돌려준다."""

    def __init__(self, maxlen: int):
        self.maxlen = maxlen
        self._d: collections.deque = collections.deque()
        self._cv = threading.Condition()

    def put(self, item) -> int:
        dropped = 0
        with self._cv:
            while len(self._d) >= self.maxlen:
                self._d.popleft()
                dropped += 1
            self._d.append(item)
            self._cv.notify()
        return dropped

    def get(self, timeout: float | None = None):
        """원소 1개. 시간 안에 없으면 None."""
        with self._cv:
            if not self._d and not self._cv.wait_for(lambda: bool(self._d), timeout):
                return None
            return self._d.popleft()

    def __len__(self) -> int:
        with self._cv:
            return len(self._d)


def paho_client_factory(cfg: IngestConfig):  # pragma: no cover - 실제 paho 가 필요
    """paho-mqtt 2.x 클라이언트(MQTT 5, 자동 ACK)와 connect_async 인자."""
    import paho.mqtt.client as mqtt
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.properties import Properties

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.mqtt_client_id, protocol=mqtt.MQTTv5)
    if cfg.mqtt_username:
        client.username_pw_set(cfg.mqtt_username, cfg.mqtt_password)
    if cfg.mqtt_tls_ca:
        client.tls_set(ca_certs=cfg.mqtt_tls_ca)
    client.reconnect_delay_set(1, 60)
    props = Properties(PacketTypes.CONNECT)
    props.SessionExpiryInterval = cfg.session_expiry_s
    return client, {"clean_start": cfg.clean_start, "properties": props}


def _subscribe_args(cfg: IngestConfig):
    try:
        from paho.mqtt.subscribeoptions import SubscribeOptions
        return [(t, SubscribeOptions(qos=1)) for t in cfg.topics()]
    except ImportError:  # 시험용 가짜 클라이언트
        return [(t, 1) for t in cfg.topics()]


class MqttObservationSource:
    """`ObservationSource` 구현. `client_factory(cfg) -> (client, connect_kwargs)` 로 가짜 클라이언트를 주입할 수 있다."""

    def __init__(self, cfg: IngestConfig, context: ContextProvider,
                 client_factory: Callable = paho_client_factory, now_ms: Callable[[], int] | None = None):
        self.cfg = cfg
        self.counters = IngestCounters()
        self.ingestor = Ingestor(cfg, context, self.counters)
        self.queue = DropOldestQueue(cfg.queue_max)
        self._factory = client_factory
        self._now_ms = now_ms or (lambda: int(time.time() * 1000))
        self._client = None
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._connected = False
        self._subscribed = False
        self._reason: str | None = "not started"

    # ------------------------------------------------------------ 수명

    def start(self) -> None:
        if self._worker is not None:
            return
        self._stop.clear()
        self._worker = threading.Thread(target=self._work, name="glasspipe-ingest", daemon=True)
        self._worker.start()
        client, kwargs = self._factory(self.cfg)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        if hasattr(client, "on_subscribe"):
            client.on_subscribe = self._on_subscribe
        self._client = client
        self._reason = "connecting"
        log.info("브로커 접속 시작 %s:%s user=%s", self.cfg.mqtt_host, self.cfg.mqtt_port, self.cfg.mqtt_username or "-")
        client.connect_async(self.cfg.mqtt_host, self.cfg.mqtt_port, keepalive=self.cfg.keepalive_s, **kwargs)
        client.loop_start()

    def stop(self, timeout: float | None = 5.0) -> None:
        self._stop.set()
        c = self._client
        if c is not None:
            try:
                c.disconnect()
                c.loop_stop()
            except Exception:  # 종료 중 오류는 무시
                log.warning("MQTT 종료 중 오류", exc_info=True)
        if self._worker is not None:
            self._worker.join(timeout)
            self._worker = None
        self._connected = self._subscribed = False
        self._reason = "stopped"

    # ------------------------------------------------------------ paho 콜백(네트워크 스레드)

    def _on_connect(self, client, _userdata, _flags, reason, _props=None):
        if getattr(reason, "is_failure", False):
            self._connected = False
            self._reason = f"connect refused: {reason}"
            log.error("브로커 연결 거부: %s", reason)
            return
        self._connected = True
        self._reason = "subscribing"
        log.info("브로커 연결됨, 구독 %s", self.cfg.topics())
        client.subscribe(_subscribe_args(self.cfg))
        if not hasattr(client, "on_subscribe"):
            self._subscribed = True
            self._reason = None

    def _on_subscribe(self, _client, _userdata, _mid, reason_codes, _props=None):
        if any(getattr(rc, "is_failure", False) for rc in (reason_codes or [])):
            self._subscribed = False
            self._reason = "subscribe refused"
            log.error("구독 거부(ACL 확인)")
            return
        self._subscribed = True
        self._reason = None

    def _on_disconnect(self, _client, _userdata, _flags=None, reason=None, _props=None):
        self._connected = self._subscribed = False
        self._reason = f"disconnected: {reason}"
        self.counters.inc("disconnects")
        log.warning("브로커 연결 끊김: %s", reason)

    def _on_message(self, _client, _userdata, msg):
        dropped = self.queue.put((msg.topic, msg.payload, self._now_ms()))
        if dropped:
            self.counters.inc(RejectReason.QUEUE_DROP, dropped)

    # ------------------------------------------------------------ 수집 작업 스레드

    def _work(self) -> None:
        while not self._stop.is_set():
            item = self.queue.get(timeout=0.5)
            if item is None:
                continue
            self.ingestor.handle_message(*item)

    def process_pending(self, max_items: int | None = None) -> int:
        """큐에 쌓인 메시지를 현재 스레드에서 처리(시험·재생용, start 없이 쓸 때). 처리한 메시지 수."""
        n = 0
        while max_items is None or n < max_items:
            item = self.queue.get(timeout=0)
            if item is None:
                break
            self.ingestor.handle_message(*item)
            n += 1
        return n

    # ------------------------------------------------------------ ObservationSource

    @property
    def ready(self) -> bool:
        return self._connected and self._subscribed

    @property
    def not_ready_reason(self) -> str | None:
        return None if self.ready else (self._reason or "not connected")

    def rooms(self) -> list[str]:
        return self.ingestor.store.rooms()

    def t0_ms(self, room_session_id: str) -> int | None:
        return self.ingestor.store.t0_ms(room_session_id)

    def watermark_ms(self, room_session_id: str) -> int | None:
        return self.ingestor.store.watermark_ms(room_session_id)

    def mark_processed(self, room_session_id: str, end_ms: int) -> None:
        self.ingestor.store.mark_processed(room_session_id, end_ms)

    def window(self, room_session_id: str, start_ms: int, end_ms: int) -> list[Observation]:
        return self.ingestor.store.window(room_session_id, start_ms, end_ms)

    def source_obs(self, room_session_id: str, src_key: str, since_ms: int) -> list[Observation]:
        return self.ingestor.store.source_obs(room_session_id, src_key, since_ms)

    def drop_room(self, room_session_id: str) -> None:
        self.ingestor.store.drop_room(room_session_id)

    def stats(self) -> IngestStats:
        c = self.counters
        total, sources, rooms = self.ingestor.store.counts()
        return IngestStats(
            connected=self.ready, messages_in=c.get("messages_in"), items_in=c.get("items_in"),
            obs_accepted=c.get("obs_accepted"), dropped=c.get(RejectReason.QUEUE_DROP),
            parse_errors=c.get("parse_errors"), late_obs=c.get("late_obs"), queue_depth=len(self.queue),
            queue_max=self.queue.maxlen, buffered_obs=total, sources=sources, rooms=rooms,
            last_obs_ms=c.last_obs_ms, last_message_server_ms=c.last_message_server_ms, counts=c.snapshot())
