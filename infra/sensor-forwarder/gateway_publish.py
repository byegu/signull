"""현장 게이트웨이의 로컬 JSONL 기록과 MQTT `up`/`status` 발행 (S15P31B104-110).

계약: 108 초안 `docs/sensor-mqtt-contract.md`(MR !101) 의 게이트웨이 원본 묶음안(지시서 J-1, 제안·팀 확인 필요).

흐름: 받은 줄 → (개인정보 사전 차단) → 쓰기 큐 → 기록 스레드가 <gw_boot_id>.jsonl 에 1줄씩 추가
      → 발행 스레드가 1초마다 파일을 따라 읽어 최대 2000줄씩 `up` 으로 발행(QoS 1).
- 파일 첫 줄은 src "session"(기록 머리말). 이후 줄은 make live Recorder 와 같은 src "dgram"·"node".
- 묶음은 연속한 줄이다. record_from 은 첫 줄의 파일 안 번호(0부터), items 는 줄을 고치지 않고 그대로.
- seq 는 (gateway_id, gw_boot_id) 안에서 0부터. PUBACK 을 받은 뒤에만 다음 값으로 간다.
  PUBACK 전에 끊기면 다시 연결해 **같은 묶음(같은 seq·record_from·내용)**을 다시 보낸다. 서버는 seq 로 중복을 버린다.
- status 토픽: 연결 직후 retained {"v":1,"gateway_id":…,"state":"online"}, Will 은 같은 형식의 "offline"(retained).
  정상 종료 때는 offline 을 직접 발행하고 DISCONNECT 한다.
- 개인정보: Iot schema.py 의 금지 키나 MAC 형태 문자열이 있는 줄은 **기록·발행하지 않고** 건수만 센다.
  센서 펌웨어는 원래 이런 값을 내지 않는다. 내면 펌웨어 문제이므로 화면에 건수를 보여 준다.
- MQTT 실패는 이 모듈 안에서만 다룬다. 호출자(agent.py)의 heartbeat 보고를 막지 않는다.
- 자격 증명 교체(S15P31B104-207): update_credentials 는 새 값과 세대 번호만 바꾼다. 연결은 발행 스레드만 만지고,
  다음 주기에 세대가 바뀐 것을 보고 정상 종료(DISCONNECT) 뒤 새 값으로 바로 다시 연결한다. gw_boot_id·기록 파일·seq·
  확인 안 된 묶음은 그대로라 끊긴 사이 묶음은 같은 seq 로 다시 간다. 서버가 비밀번호를 바꾸며 기존 연결을 끊어도 같다.
  CONNACK 이 인증 거부면 on_auth_refused() 를 부른다(지금 세대의 값으로 시도했을 때만).
표준 라이브러리만 쓴다(mqtt_lite).
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import threading
import time
from pathlib import Path

import mqtt_lite

# ---- 원본: Iot/tools/aiglass/schema.py FORBIDDEN_COLUMNS·MAC_RE, 동기 사본 ----
FORBIDDEN_KEYS = {
    "mac", "mac_address", "macaddr", "src_mac", "dst_mac", "bssid", "bd_addr", "bdaddr",
    "address", "addr", "payload", "raw_payload", "adv_data", "raw", "raw_bytes", "data",
    "ssid", "probe_ssid", "local_name", "device_name", "name", "ip", "ip_address",
    "content", "message", "imei", "phone", "email", "owner", "person", "person_name",
}

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$")
# ---- 사본 끝 ----

ENVS = ("local", "dev", "prod")
AUTH_REFUSED = (0x86, 0x87, 0x8A, 0x8C)   # 사용자명·비밀번호 틀림, 권한 없음, 차단됨, 인증 방식 오류
CREDENTIAL_KEYS = ("host", "port", "tls", "username", "password")
GATEWAY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MAX_ITEMS = 2000                 # 서버(23) 한도와 같게 (J-5)
MAX_PAYLOAD = 900 * 1024         # 브로커 message_size_limit 1 MiB 보다 여유를 둔다 (J-5)
MAX_LINE = 64 * 1024             # 펌웨어 줄은 1024 B 이하. 이보다 긴 줄은 기록·발행하지 않는다(묶음 한도를 넘지 않게)
READ_CHUNK = 1024 * 1024


def topic(env: str, gateway_id: str, kind: str) -> str:
    """signull/{env}/v1/gw/{gatewayId}/{up|status}."""
    if env not in ENVS:
        raise ValueError(f"env 는 {'/'.join(ENVS)} 중 하나")
    if not GATEWAY_ID_RE.match(gateway_id or ""):
        raise ValueError("gateway_id 는 영문·숫자·_·- 1~32자")
    if kind not in ("up", "status"):
        raise ValueError("kind 는 up/status")
    return f"signull/{env}/v1/gw/{gateway_id}/{kind}"


def new_boot_id(now: float | None = None) -> str:
    """프로그램 시작마다 새 값. UTC 시각 + 임의 4자(같은 초에 다시 켜도 겹치지 않게). 32자 이하."""
    t = time.gmtime(time.time() if now is None else now)
    return time.strftime("%Y%m%dT%H%M%SZ", t) + "-" + secrets.token_hex(2)


def has_private(obj) -> bool:
    """금지 키(대소문자 무시)나 MAC 형태 문자열이 어디든(중첩 포함) 있으면 True."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in FORBIDDEN_KEYS or has_private(v):
                return True
        return False
    if isinstance(obj, (list, tuple)):
        return any(has_private(v) for v in obj)
    if isinstance(obj, str):
        return bool(MAC_RE.match(obj.strip()))
    return False


def status_payload(gateway_id: str, state: str) -> bytes:
    return json.dumps({"v": 1, "gateway_id": gateway_id, "state": state}, separators=(",", ":")).encode()


class JsonlRecorder:
    """<gw_boot_id>.jsonl 에 줄을 덧붙인다. 새 파일만 만든다(덮어쓰지 않음). 첫 줄은 src "session"."""

    def __init__(self, folder: Path, gw_boot_id: str, header: dict):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{gw_boot_id}.jsonl"
        self.f = self.path.open("x", encoding="utf-8", newline="\n")
        self.lock = threading.Lock()
        self.n = 0
        self.write({"t_host_ms": int(time.time() * 1000), "src": "session", **header})

    def write(self, rec: dict) -> None:
        with self.lock:
            if self.f.closed:
                return
            self.f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
            self.f.flush()
            self.n += 1

    def close(self) -> None:
        with self.lock:
            if not self.f.closed:
                self.f.flush()
                try:
                    os.fsync(self.f.fileno())
                except OSError:
                    pass
                self.f.close()


class FileTail:
    """기록 파일을 줄 번호·바이트 위치로 따라 읽는다. 끝의 줄바꿈 없는 줄(쓰는 중)은 다음에 읽는다."""

    def __init__(self, path: Path):
        self.path = path

    def read(self, offset: int, max_items: int, max_bytes: int) -> tuple[list[bytes], int]:
        """offset 바이트부터 (줄 바이트 목록, 끝 바이트 위치). 줄 수·바이트 합 한도까지, 첫 줄은 항상 포함."""
        out: list[bytes] = []
        size = pos = 0
        buf = b""
        with self.path.open("rb") as f:
            f.seek(offset)
            while len(out) < max_items:
                nl = buf.find(b"\n", pos)
                if nl < 0:
                    more = f.read(READ_CHUNK)
                    if not more:
                        break
                    buf, pos = buf[pos:] + more, 0
                    continue
                ln = buf[pos:nl]
                if out and size + len(ln) + 1 > max_bytes:
                    break
                out.append(ln)
                size += len(ln) + 1
                pos = nl + 1
        return out, offset + size


class GatewayPublisher:
    """기록 스레드 + 발행 스레드. add_lines 는 큐에 넣기만 하므로 수신 루프를 막지 않는다.

    cfg: env, gateway_id, host, port, tls, username, password(메모리에만 두고 출력하지 않음), keepalive(30).
    client_factory(**kw) → mqtt_lite.Client 와 같은 인터페이스. 테스트가 바꿔 끼운다.
    on_auth_refused() → 브로커가 지금 자격 증명을 인증 거부했을 때 발행 스레드에서 부른다. 막지 않아야 한다.
    """

    def __init__(self, cfg: dict, record_dir: Path, header: dict | None = None, *, interval_s: float = 0.25,
                 max_items: int = MAX_ITEMS, max_payload: int = MAX_PAYLOAD, publish_timeout: float = 10.0,
                 reconnect_s: tuple[float, float] = (1.0, 30.0), client_factory=None, log=print,
                 gw_boot_id: str | None = None, data_kind: str = "LIVE", on_auth_refused=None):
        self.env, self.gateway_id = cfg["env"], cfg["gateway_id"]
        self.up_topic = topic(self.env, self.gateway_id, "up")
        self.status_topic = topic(self.env, self.gateway_id, "status")
        self.cfg = dict(cfg)
        self.on_auth_refused = on_auth_refused
        self.gw_boot_id = gw_boot_id or new_boot_id()
        self.data_kind = data_kind
        self.interval_s, self.max_items, self.max_payload = interval_s, max_items, max_payload
        self.publish_timeout, self.reconnect_s = publish_timeout, reconnect_s
        self.client_factory = client_factory or mqtt_lite.Client
        self.log = log
        head = {"agent": "signull-sensor", "gateway_id": self.gateway_id, "gw_boot_id": self.gw_boot_id,
                "data_kind": data_kind, **(header or {})}
        self.recorder = JsonlRecorder(Path(record_dir), self.gw_boot_id, head)
        self.tail = FileTail(self.recorder.path)
        self.q: queue.Queue = queue.Queue(maxsize=200_000)
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.client = None
        # 발행 위치: next_line 번 줄(파일 offset 바이트)부터 아직 확인 안 됨. pending 은 PUBACK 못 받은 묶음.
        self.seq = 0
        self.next_line, self.offset = 0, 0
        self.pending: tuple[bytes, int, int] | None = None   # (페이로드, 끝 줄 번호, 끝 offset)
        self.stats = {"connected": False, "error": None, "published": 0, "blocked": 0, "dropped": 0, "resent": 0}
        self._threads: list[threading.Thread] = []
        self._retry_at = 0.0
        self._backoff = reconnect_s[0]
        # 자격 증명 세대. update_credentials 가 올리고, 발행 스레드는 연결에 쓴 세대(_conn_gen)와 비교한다
        self._cred_gen = 0
        self._conn_gen = self._tried_gen = 0

    def update_credentials(self, creds: dict) -> None:
        """host·port·tls·username·password 만 바꾼다(다른 스레드에서 불러도 됨). gateway_id·env 는 바꿀 수 없다 —
        바뀌면 호출자가 새 발행기를 만든다(새 gw_boot_id). 재연결은 발행 스레드가 다음 주기에 한다."""
        with self.lock:
            self.cfg = {**self.cfg, **{k: creds[k] for k in CREDENTIAL_KEYS if k in creds}}
            self._cred_gen += 1

    # --- 입력 ---
    def add_lines(self, lines: list[dict]) -> None:
        """수신 스레드에서 부른다. 막지 않는다(큐가 차면 버리고 센다)."""
        for ln in lines:
            if has_private(ln):
                with self.lock:
                    self.stats["blocked"] += 1
                continue
            if len(json.dumps(ln, ensure_ascii=False)) > MAX_LINE:
                with self.lock:
                    self.stats["dropped"] += 1
                continue
            try:
                self.q.put_nowait(ln)
            except queue.Full:
                with self.lock:
                    self.stats["dropped"] += 1

    # --- 스레드 ---
    def start(self) -> None:
        for fn, name in ((self._write_loop, "gw-record"), (self._publish_loop, "gw-publish")):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout: float = 5.0) -> None:
        """남은 줄을 기록하고, 연결돼 있으면 남은 묶음을 한 번 더 보내고 offline 을 알린 뒤 끊는다."""
        self.stop_event.set()
        end = time.monotonic() + timeout
        for t in self._threads:
            t.join(max(0.1, end - time.monotonic()))
        self._drain_queue()
        if self.client is not None and self.client.connected:
            try:
                self._flush(deadline=end)
                self.client.publish(self.status_topic, status_payload(self.gateway_id, "offline"), qos=1,
                                    retain=True, timeout=max(0.5, end - time.monotonic()))
            except (mqtt_lite.MqttError, OSError, ValueError):
                pass
            self.client.disconnect()
        self.recorder.close()

    def _drain_queue(self) -> int:
        n = 0
        while True:
            try:
                ln = self.q.get_nowait()
            except queue.Empty:
                return n
            self.recorder.write(ln)
            n += 1

    def _write_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                ln = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            self.recorder.write(ln)
            self._drain_queue()

    def _publish_loop(self) -> None:
        while not self.stop_event.wait(self.interval_s):
            try:
                if self._ensure_connected():
                    self._flush()
            except Exception as e:  # noqa: BLE001 — 발행 오류는 화면에 이유만 보이고 다음 주기에 다시
                self._drop(f"{e.__class__.__name__}: {e}")

    # --- 연결 ---
    def _ensure_connected(self) -> bool:
        with self.lock:
            cfg, gen = self.cfg, self._cred_gen
        c = self.client
        if c is not None and c.connected and self._conn_gen == gen:
            return True
        if c is not None and c.connected:      # 자격 증명이 바뀜 → 정상 종료(Will 없음) 뒤 새 값으로
            self.client = None
            c.disconnect()
            self._set(connected=False, error="새 자격 증명으로 다시 연결하는 중")
        elif c is not None:
            self._drop(c.error or "연결 끊김")
        if gen != self._tried_gen:             # 새 자격 증명은 재시도 간격을 기다리지 않는다
            self._tried_gen = gen
            self._retry_at, self._backoff = 0.0, self.reconnect_s[0]
        now = time.monotonic()
        if now < self._retry_at:
            return False
        will = mqtt_lite.Will(self.status_topic, status_payload(self.gateway_id, "offline"), qos=1, retain=True)
        c = self.client_factory(cfg["host"], int(cfg.get("port") or 8883), self.gateway_id,
                                keepalive=int(cfg.get("keepalive") or 30), clean_start=True,
                                username=cfg.get("username") or None, password=cfg.get("password") or None,
                                will=will, tls=bool(cfg.get("tls", True)), timeout=self.publish_timeout)
        try:
            c.connect()
            c.publish(self.status_topic, status_payload(self.gateway_id, "online"), qos=1, retain=True,
                      timeout=self.publish_timeout)
        except (mqtt_lite.MqttError, OSError) as e:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
            self._retry_at = time.monotonic() + self._backoff
            self._backoff = min(self._backoff * 2, self.reconnect_s[1])
            self._set(connected=False, error=self._why(e))
            if (isinstance(e, mqtt_lite.ConnectRefused) and e.reason in AUTH_REFUSED and self.on_auth_refused
                    and gen == self._cred_gen):
                self.on_auth_refused()
            return False
        self.client, self._conn_gen = c, gen
        self._backoff = self.reconnect_s[0]
        self._set(connected=True, error=None)
        self.log(f"[관측] MQTT 연결됨 {self.gateway_id} {self.cfg['host']}:{self.cfg.get('port') or 8883} "
                 f"gw_boot_id={self.gw_boot_id} 이어 보낼 seq={self.seq} 줄={self.next_line}")
        return True

    def _drop(self, why: str) -> None:
        c, self.client = self.client, None
        if c is not None:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
        self._retry_at = time.monotonic() + self._backoff
        self._backoff = min(self._backoff * 2, self.reconnect_s[1])
        self._set(connected=False, error=why)

    @staticmethod
    def _why(e: Exception) -> str:
        if isinstance(e, mqtt_lite.ConnectRefused):
            return str(e)
        if isinstance(e, OSError):
            return f"브로커에 연결하지 못함 ({e.__class__.__name__})"
        return str(e)

    # --- 발행 ---
    def _next_batch(self) -> tuple[bytes, int, int] | None:
        """확인된 위치부터 다음 묶음(페이로드, 끝 줄 번호, 끝 offset). 새 줄이 없으면 None."""
        envelope = {"v": 1, "gateway_id": self.gateway_id, "gw_boot_id": self.gw_boot_id, "seq": self.seq,
                    "data_kind": self.data_kind, "record_file": self.recorder.path.name,
                    "record_from": self.next_line, "t_publish_ms": 0, "items": []}
        overhead = len(json.dumps(envelope).encode()) + 32
        raw, end = self.tail.read(self.offset, self.max_items, self.max_payload - overhead)
        if not raw:
            return None
        envelope["t_publish_ms"] = int(time.time() * 1000)
        head = json.dumps({k: v for k, v in envelope.items() if k != "items"}, ensure_ascii=False,
                          separators=(",", ":")).encode()
        payload = head[:-1] + b',"items":[' + b",".join(raw) + b"]}"   # 기록 줄을 다시 직렬화하지 않고 그대로 싣는다
        return payload, self.next_line + len(raw), end

    def _flush(self, deadline: float | None = None) -> None:
        """밀린 묶음을 차례로 보낸다. 실패하면 예외 — 위치·seq 는 그대로라 다음 연결에서 같은 묶음부터 다시."""
        while not (deadline is None and self.stop_event.is_set()):
            if deadline is not None and time.monotonic() >= deadline:
                return
            if self.pending is None:
                self.pending = self._next_batch()
                if self.pending is None:
                    return
            else:
                with self.lock:
                    self.stats["resent"] += 1
            payload, end_line, end_off = self.pending
            c = self.client
            if c is None:
                raise mqtt_lite.MqttError("연결되지 않음")
            c.publish(self.up_topic, payload, qos=1, timeout=self.publish_timeout)
            self.pending = None
            self.next_line, self.offset = end_line, end_off
            self.seq += 1
            with self.lock:
                self.stats["published"] += 1

    # --- 화면용 ---
    def _set(self, **kw) -> None:
        with self.lock:
            before = (self.stats["connected"], self.stats["error"])
            self.stats.update(kw)
            after = (self.stats["connected"], self.stats["error"])
        if after != before and not after[0] and after[1]:   # 끊김·연결 실패는 이유가 바뀔 때만 남긴다(재시도마다 X)
            self.log(f"[경고] MQTT {self.gateway_id} 끊김/연결 실패: {after[1]} · seq={self.seq} 줄={self.next_line}")

    def snapshot(self) -> dict:
        with self.lock:
            s = dict(self.stats)
        s.update(seq=self.seq, sent_lines=self.next_line, recorded_lines=self.recorder.n,
                 backlog_lines=max(0, self.recorder.n - self.next_line), record_file=self.recorder.path.name)
        return s
