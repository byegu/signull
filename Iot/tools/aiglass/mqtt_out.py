"""make live 출력 → MQTT `up` 발행 (S15P31B104-110, 팀 저장소 docs/sensor-mqtt-contract.md v1 초안 §2·§3·§6·§7).

live 가 받은 줄을 Recorder 와 같은 모양(src session·node·dgram·marker·pin)으로 순서대로 모아, 1초마다 묶어
`signull/{env}/v1/gw/{gateway_id}/up` 으로 보낸다(QoS 1). 페이로드 규칙은 현장 노트북 프로그램
(팀 저장소 infra/sensor-forwarder/gateway_publish.py)과 같게 맞춘다. 토픽·페이로드·설정값은 제안이며 팀 확인이 필요하다.

- 페이로드: {v:1, gateway_id, gw_boot_id, seq, data_kind, record_file, record_from, t_publish_ms, items}
  - items 는 기록 줄을 고치지 않고 순서대로 싣는다. 한 묶음은 2000줄 이하, 900 KiB 이하(브로커 한도 1 MiB).
  - gw_boot_id 는 make live 실행마다 새 값(UTC 시각 + 임의 4자), record_file = <gw_boot_id>.jsonl,
    record_from = 그 스트림 안에서 묶음 첫 줄의 번호(0 = 맨 앞 session 줄).
  - seq 는 PUBACK 을 받은 뒤에만 +1. 끊기면 다시 연결해 확인된 record_from 부터 같은 seq 로 다시 보낸다.
    확인 안 된 묶음은 만든 바이트 그대로 보관했다가 그대로 다시 보낸다(gateway_publish 의 pending 과 같음).
    PUBACK 만 늦고 브로커는 이미 받은 경우 같은 (gateway_id, gw_boot_id, seq) 에 다른 내용이 가면
    서버가 내용 불일치(409)로 거절해 줄이 유실되기 때문이다.
- data_kind: 실장비(serial) = LIVE, 기록 재생(replay) = REPLAY, 합성(demo) = SYNTHETIC. live.run 이 원천으로 정한다.
- LIVE 이고 녹화가 허용된 설정이면 같은 줄을 data/raw/<EXP>/mqtt/<gw_boot_id>.jsonl 에도 남긴다(로컬 원본).
  REPLAY·SYNTHETIC 은 메모리에만 두고 파일을 만들지 않는다.
- status: 연결하면 retained {"v":1,"gateway_id":…,"state":"online"}, 비정상으로 끊기면 Will 로 offline,
  정상 종료하면 offline 을 직접 보내고 DISCONNECT 한다.
- 개인정보 사전 차단: schema.FORBIDDEN_COLUMNS 의 키나 MAC 형태 값이 있는 줄은 보내지 않고 건수만 센다.
- 비밀번호는 환경변수 MQTT_PASS 로만 받는다. 화면·로그·예외 메시지에 넣지 않는다.

사용(브로커가 없으면 연결을 계속 다시 시도하고, 화면·녹화는 그대로 동작한다):
  make live EXP=… SOURCE=demo MQTT=127.0.0.1:1884 MQTT_ENV=local GATEWAY_ID=LAB-GW-1
  make live EXP=… SOURCE=replay FILE=data/raw/<EXP>/live/<run_id>.jsonl MQTT=… GATEWAY_ID=…   (77 실측 재생 → REPLAY)
  MQTT_PASS=… make live EXP=… PORT=… MQTT=브로커:8883 MQTT_TLS=1 MQTT_ENV=dev GATEWAY_ID=… MQTT_USER=…
MQTT= 를 주지 않으면 이 모듈은 import 되지 않고 live 는 예전과 똑같이 동작한다.
"""

from __future__ import annotations

import json
import re
import secrets
import sys
import threading
import time
from collections import deque
from pathlib import Path

from . import mqtt_lite
from .common import ConfigError, run_id, utc_now
from .schema import FORBIDDEN_COLUMNS, MAC_RE

DATA_KINDS = {"serial": "LIVE", "replay": "REPLAY", "demo": "SYNTHETIC"}
ENVS = ("local", "dev", "prod")
GATEWAY_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
OUT_SRCS = ("node", "dgram", "marker", "pin")   # 계약 §3 items 의 src (session 은 이 모듈이 맨 앞에 한 줄 만든다)
BATCH_S = 1.0
MAX_ITEMS = 2000             # 서버 한도(묶음 원소 수)
MAX_BYTES = 900 * 1024       # 브로커 message_size_limit 1 MiB 보다 여유(gateway_publish.MAX_PAYLOAD 와 같음)
KEEPALIVE_S = 30
MAX_BUFFER = 200_000         # 보내지 못한 줄을 메모리에 쌓는 한도. 넘치면 오래된 줄부터 버리고 센다
RETRY_S = (1, 2, 5, 10, 30)  # 연결 실패 뒤 다시 시도할 간격


def blocked(obj) -> bool:
    """금지 키(소문자 비교)나 MAC 형태 문자열 값이 하나라도 있으면 True. 중첩 dict·list 도 본다."""
    if isinstance(obj, dict):
        return any(str(k).lower() in FORBIDDEN_COLUMNS or blocked(v) for k, v in obj.items())
    if isinstance(obj, list):
        return any(blocked(v) for v in obj)
    return isinstance(obj, str) and bool(MAC_RE.match(obj.strip()))


def parse_broker(s: str) -> tuple[str, int]:
    host, sep, port = s.strip().rpartition(":")
    if not sep or not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise ConfigError(f"MQTT= 는 호스트:포트 형식입니다 (입력: {s!r}). 예: MQTT=127.0.0.1:1884")
    return host, int(port)


class MqttOut:
    """기록 줄 → up 묶음 발행기. put 은 원천 스레드에서, run 은 전용 스레드에서 돈다."""

    def __init__(self, host: str, port: int, env: str, gateway_id: str, data_kind: str, *,
                 username: str | None = None, password: str | None = None, tls: bool = False,
                 spool_dir: Path | None = None, session: dict | None = None, client_factory=None,
                 batch_s: float = BATCH_S, max_items: int = MAX_ITEMS, max_bytes: int = MAX_BYTES,
                 max_buffer: int = MAX_BUFFER, keepalive: int = KEEPALIVE_S, log=None):
        if env not in ENVS:
            raise ConfigError(f"MQTT_ENV 는 {' | '.join(ENVS)} 중 하나입니다 (입력: {env!r})")
        if not GATEWAY_RE.match(gateway_id or ""):
            raise ConfigError("GATEWAY_ID= 가 필요합니다. 영문·숫자·_·- 1–32자 (예: GATEWAY_ID=LAB-GW-1)")
        if data_kind not in DATA_KINDS.values():
            raise ConfigError(f"data_kind 는 {', '.join(DATA_KINDS.values())} 중 하나입니다")
        self.host, self.port, self.env, self.gateway_id, self.data_kind = host, int(port), env, gateway_id, data_kind
        self.username, self._password, self.tls = username or None, password or None, tls
        self.client_factory = client_factory or mqtt_lite.Client
        self.batch_s, self.max_items, self.max_bytes = batch_s, max_items, max_bytes
        self.max_buffer, self.keepalive = max_buffer, keepalive
        self.log = log or (lambda s: print(s, file=sys.stderr))
        self.gw_boot_id = run_id(utc_now()) + "-" + secrets.token_hex(2)   # 같은 초에 다시 켜도 겹치지 않게(gateway_publish 와 같은 형식)
        self.record_file = f"{self.gw_boot_id}.jsonl"
        base = f"signull/{env}/v1/gw/{gateway_id}"
        self.topic_up, self.topic_status = f"{base}/up", f"{base}/status"
        self.lock = threading.Lock()
        self.buf: deque[str] = deque()   # 아직 PUBACK 을 못 받은 줄(JSON 문자열)
        self.base = 0                    # buf[0] 의 스트림 줄 번호 = 다음 record_from
        self.next_no = 0                 # 다음에 받을 줄 번호
        self.seq = 0
        # 보냈지만 PUBACK 을 못 받은 묶음 (seq, record_from, 줄 수, 페이로드 바이트). 다시 보낼 때 그대로 쓴다
        self.pending: tuple[int, int, int, bytes] | None = None
        self.stats = {"sent_items": 0, "sent_batches": 0, "blocked": 0, "overflow": 0, "too_big": 0, "resent": 0}
        self.client = None
        self.error: str | None = None
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.spool = None
        if spool_dir is not None:
            spool_dir.mkdir(parents=True, exist_ok=True)
            self.spool = (spool_dir / self.record_file).open("x", encoding="utf-8")
        self.put({"t_host_ms": int(time.time() * 1000), "src": "session", "gateway_id": gateway_id,
                  "gw_boot_id": self.gw_boot_id, "data_kind": data_kind, **(session or {})}, force=True)

    def __repr__(self) -> str:   # 비밀번호가 디버그 출력에 나오지 않게
        return f"MqttOut({self.host}:{self.port}, {self.topic_up}, {self.data_kind})"

    # --- 입력 (원천 스레드) ---
    def put(self, line: dict, force: bool = False) -> bool:
        """줄 하나를 보낼 차례에 넣는다. 계약 밖 src·개인정보 의심 줄은 넣지 않는다(False)."""
        if not force and line.get("src") not in OUT_SRCS:
            return False
        if blocked(line):
            with self.lock:
                self.stats["blocked"] += 1
            return False
        s = json.dumps(line, ensure_ascii=False, separators=(",", ":"))
        with self.lock:
            if self.spool is not None and not self.spool.closed:
                self.spool.write(s + "\n")
                self.spool.flush()
            self.buf.append(s)
            self.next_no += 1
            while len(self.buf) > self.max_buffer:   # 브로커가 오래 없을 때: 오래된 줄부터 버린다(받는 쪽은 record_from 틈으로 안다)
                self.buf.popleft()
                p = self.pending
                if p is None or self.base >= p[1] + p[2]:   # 확인 안 된 묶음에 든 줄은 바이트로 보관 중이라 유실이 아니다
                    self.stats["overflow"] += 1
                self.base += 1
        return True

    # --- 발행 (전용 스레드) ---
    def payload(self, items: list[str], record_from: int, seq: int) -> bytes:
        head = json.dumps({"v": 1, "gateway_id": self.gateway_id, "gw_boot_id": self.gw_boot_id, "seq": seq,
                           "data_kind": self.data_kind, "record_file": self.record_file,
                           "record_from": record_from, "t_publish_ms": int(time.time() * 1000)},
                          ensure_ascii=False, separators=(",", ":"))
        return (head[:-1] + ',"items":[' + ",".join(items) + "]}").encode("utf-8")

    def status_payload(self, state: str) -> bytes:
        return json.dumps({"v": 1, "gateway_id": self.gateway_id, "state": state},
                          separators=(",", ":")).encode("utf-8")

    def connect(self) -> None:
        c = self.client_factory(self.host, self.port, f"{self.gateway_id}-{self.gw_boot_id}",
                                keepalive=self.keepalive, clean_start=True, username=self.username,
                                password=self._password, tls=self.tls,
                                will=mqtt_lite.Will(self.topic_status, self.status_payload("offline"), 1, True))
        c.connect()
        if c.max_packet_size:   # 브로커가 알려 준 최대 패킷 크기 안에 들게(토픽·고정 머리 몫을 뺀다)
            self.max_bytes = min(self.max_bytes, c.max_packet_size - len(self.topic_up.encode()) - 16)
        c.publish(self.topic_status, self.status_payload("online"), qos=1, retain=True)
        self.client, self.error = c, None

    def flush(self) -> int:
        """쌓인 줄을 묶음으로 보낸다. 보낸 묶음 수. 실패하면 MqttError(확인 안 된 줄은 buf 에, 묶음 바이트는 pending 에 남는다).

        확인 안 된 묶음이 있으면 새로 만들지 않고 보관한 바이트를 그대로 다시 보낸다(t_publish_ms·items 도 같음).
        그 사이 넘침으로 buf 앞줄이 버려져도 묶음 내용은 바뀌지 않고, 확인되면 그 묶음 끝 번호까지만 buf 에서 지운다.
        """
        n_batches = 0
        while True:
            if self.pending is None:
                with self.lock:
                    if not self.buf:
                        return n_batches
                    items = [self.buf[i] for i in range(min(self.max_items, len(self.buf)))]
                    record_from, seq = self.base, self.seq
                data = self.payload(items, record_from, seq)
                while len(data) > self.max_bytes and len(items) > 1:   # 1 MiB 를 넘으면 반씩 줄인다
                    items = items[:len(items) // 2]
                    data = self.payload(items, record_from, seq)
                if len(data) > self.max_bytes:   # 줄 하나가 한도를 넘음: 보내지 않고 센다
                    with self.lock:
                        if self.base == record_from and self.buf:
                            self.buf.popleft()
                            self.base += 1
                            self.stats["too_big"] += 1
                    continue
                with self.lock:
                    self.pending = (seq, record_from, len(items), data)
            else:
                with self.lock:
                    self.stats["resent"] += 1
            seq, record_from, n, data = self.pending
            self.client.publish(self.topic_up, data, qos=1)   # PUBACK 까지 기다림. 실패하면 pending 그대로 다음 연결에서 다시
            with self.lock:
                # 기다리는 동안 넘침으로 앞줄이 버려졌을 수 있으니 이번 묶음 끝 번호까지만 지운다
                drop = min(max(0, record_from + n - self.base), len(self.buf))
                for _ in range(drop):
                    self.buf.popleft()
                self.base += drop
                self.pending = None
                self.seq = seq + 1
                self.stats["sent_items"] += n
                self.stats["sent_batches"] += 1
            n_batches += 1

    def run(self) -> None:
        """연결 → 1초마다 flush. 끊기면 RETRY_S 간격으로 다시 연결한다. stop 이면 남은 줄을 보내고 offline 후 종료."""
        tries = 0
        while True:
            stopping = self.stop.is_set()
            if self.client is None or not self.client.connected:
                try:
                    self.connect()
                    if tries:
                        self.log(f"MQTT 다시 연결됨: {self.host}:{self.port}")
                    tries = 0
                except (OSError, mqtt_lite.MqttError) as e:
                    self._drop_client(e)
                    if stopping:
                        break
                    wait = RETRY_S[min(tries, len(RETRY_S) - 1)]
                    if tries in (0, len(RETRY_S)):   # 같은 실패를 계속 찍지 않는다
                        self.log(f"MQTT 연결 실패 {self.host}:{self.port} — {self.error}. {wait}s 뒤 다시 시도")
                    tries += 1
                    self.stop.wait(wait)
                    continue
            try:
                self.flush()
            except (OSError, mqtt_lite.MqttError) as e:
                self._drop_client(e)
                if stopping:
                    break
                continue
            if stopping:
                break
            self.stop.wait(self.batch_s)
        c, self.client = self.client, None
        if c is not None and c.connected:
            try:
                c.publish(self.topic_status, self.status_payload("offline"), qos=1, retain=True, timeout=3)
            except (OSError, mqtt_lite.MqttError):
                pass
            c.disconnect()
        with self.lock:
            left = len(self.buf)
            if self.spool is not None:
                self.spool.close()
        st = self.stats
        self.log(f"MQTT 발행 종료: {st['sent_batches']}묶음 {st['sent_items']}줄 보냄, 못 보냄 {left}줄, "
                 f"개인정보 의심 차단 {st['blocked']}줄, 넘침 버림 {st['overflow']}줄")

    def _drop_client(self, e: Exception) -> None:
        self.error = str(e) if isinstance(e, mqtt_lite.MqttError) else e.__class__.__name__
        c, self.client = self.client, None
        if c is not None:
            c.close()

    def start(self) -> None:
        self.thread = threading.Thread(target=self.run, name="mqtt-out", daemon=True)
        self.thread.start()

    def close(self, timeout: float = 5.0) -> None:
        """남은 줄을 보내고(연결돼 있을 때) offline 을 알린 뒤 끝낸다."""
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout)


def from_env(env: dict, source: str, spool_dir: Path | None = None, session: dict | None = None,
             **kw) -> MqttOut | None:
    """Makefile 이 넘긴 AIGLASS_MQTT* 환경변수 → MqttOut. AIGLASS_MQTT 가 비어 있으면 None(발행 끔)."""
    broker = (env.get("AIGLASS_MQTT") or "").strip()
    if not broker:
        return None
    host, port = parse_broker(broker)
    return MqttOut(host, port, (env.get("AIGLASS_MQTT_ENV") or "local").strip(),
                   (env.get("AIGLASS_GATEWAY_ID") or "").strip(), DATA_KINDS[source],
                   username=(env.get("AIGLASS_MQTT_USER") or "").strip() or None,
                   password=env.get("MQTT_PASS") or None,
                   tls=(env.get("AIGLASS_MQTT_TLS") or "").strip() in ("1", "true", "yes"),
                   spool_dir=spool_dir if source == "serial" else None, session=session, **kw)
