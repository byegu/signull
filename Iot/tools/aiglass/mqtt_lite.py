"""표준 라이브러리만 쓰는 최소 MQTT 5 발행 클라이언트 (S15P31B104-110).

원본: infra/sensor-forwarder/mqtt_lite.py (팀 저장소, S15P31B104-110 브랜치 커밋 0878df9) — 동기 사본. 고칠 때는 원본과 함께 고친다.

현장 노트북 프로그램(agent.py)이 센서 관측을 108 계약의 `up`·`status` 토픽으로 보내는 데 쓴다.
설치본(zip)은 표준 라이브러리만 쓰므로 paho-mqtt 대신 필요한 것만 직접 구현한다(지시서 J-3, 제안·팀 확인 필요).

- 있는 것: CONNECT(clean start, keepalive, 사용자명·비밀번호, Will 토픽·페이로드·retain·QoS, session expiry),
  CONNACK reason 처리, PUBLISH QoS 0/1(packet id, PUBACK 대기·시간 제한), PINGREQ, DISCONNECT, ssl TLS 선택.
- 없는 것: SUBSCRIBE·수신 처리, QoS 2, 토픽 별칭, 인증 확장(AUTH), 자동 재연결.
  재연결과 재발행은 호출자(gateway_publish.py)가 한다. 한 번에 PUBLISH 하나만 기다리는 사용을 전제로 한다.
- 비밀번호는 CONNECT 패킷에만 싣고 로그·예외 메시지에 넣지 않는다.
"""
from __future__ import annotations

import select
import socket
import ssl
import struct
import threading
import time
from dataclasses import dataclass

# 패킷 종류(고정 머리 상위 4비트)
CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
PINGREQ, PINGRESP, DISCONNECT = 12, 13, 14
# 속성 식별자 (MQTT 5 §2.2.2.2)
PROP_SESSION_EXPIRY = 0x11
PROP_RECEIVE_MAXIMUM = 0x21
PROP_MAXIMUM_PACKET_SIZE = 0x27
PROP_REASON_STRING = 0x1F
VARINT_MAX = 268_435_455

CONNACK_REASONS = {
    0x80: "알 수 없는 오류", 0x81: "형식 오류", 0x82: "프로토콜 오류", 0x83: "구현별 오류",
    0x84: "지원하지 않는 프로토콜 버전", 0x85: "클라이언트 ID 거부", 0x86: "사용자명·비밀번호가 맞지 않음",
    0x87: "권한 없음", 0x88: "서버 사용 불가", 0x89: "서버 바쁨", 0x8A: "차단됨", 0x8C: "인증 방식 오류",
    0x90: "토픽 이름 오류", 0x95: "패킷이 너무 큼", 0x97: "할당량 초과", 0x99: "페이로드 형식 오류",
    0x9A: "retain 미지원", 0x9B: "QoS 미지원", 0x9C: "다른 서버 사용", 0x9D: "서버 이동", 0x9F: "연결 속도 초과",
}


class MqttError(Exception):
    """연결·프로토콜 오류. 메시지에 비밀값을 넣지 않는다."""


class ConnectRefused(MqttError):
    def __init__(self, reason: int):
        super().__init__(f"브로커가 연결을 거부함 0x{reason:02X} {CONNACK_REASONS.get(reason, '')}".rstrip())
        self.reason = reason


class PublishRejected(MqttError):
    def __init__(self, reason: int):
        super().__init__(f"브로커가 PUBLISH 를 거부함 0x{reason:02X}")
        self.reason = reason


class PublishTimeout(MqttError):
    """PUBACK 을 시간 안에 받지 못함. 연결은 끊긴 것으로 본다(호출자가 다시 연결해 재발행)."""


# ---------------- 인코딩 ----------------

def encode_varint(n: int) -> bytes:
    """가변 길이 정수 (MQTT §1.5.5). 0 ~ 268,435,455."""
    if not 0 <= n <= VARINT_MAX:
        raise ValueError(f"가변 길이 정수 범위 밖: {n}")
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def decode_varint(buf: bytes, i: int = 0) -> tuple[int, int]:
    """(값, 다음 위치). 4바이트를 넘거나 잘리면 MqttError."""
    v = 0
    for k in range(4):
        if i >= len(buf):
            raise MqttError("가변 길이 정수가 잘림")
        b = buf[i]
        i += 1
        v |= (b & 0x7F) << (7 * k)
        if not b & 0x80:
            return v, i
    raise MqttError("가변 길이 정수가 4바이트를 넘음")


def enc_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return enc_bin(b)


def enc_bin(b: bytes) -> bytes:
    if len(b) > 0xFFFF:
        raise ValueError("문자열·이진 값은 65535 바이트 이하")
    return struct.pack("!H", len(b)) + b


def enc_props(props: bytes = b"") -> bytes:
    """속성 묶음 = 속성 길이(가변 길이 정수) + 속성들."""
    return encode_varint(len(props)) + props


def packet(kind: int, flags: int, body: bytes) -> bytes:
    return bytes([(kind << 4) | flags]) + encode_varint(len(body)) + body


@dataclass
class Will:
    """연결이 비정상으로 끊기면 브로커가 대신 발행할 메시지(status offline 용)."""
    topic: str
    payload: bytes
    qos: int = 1
    retain: bool = True


def connect_packet(client_id: str, keepalive: int = 30, clean_start: bool = True, username: str | None = None,
                   password: str | None = None, will: Will | None = None, session_expiry: int = 0) -> bytes:
    if not 0 <= keepalive <= 0xFFFF:
        raise ValueError("keepalive 는 0~65535 초")
    flags = 0x02 if clean_start else 0
    if will is not None:
        if will.qos not in (0, 1, 2):
            raise ValueError("Will QoS 는 0~2")
        flags |= 0x04 | (will.qos << 3) | (0x20 if will.retain else 0)
    if username is not None:
        flags |= 0x80
    if password is not None:
        flags |= 0x40
    props = struct.pack("!BI", PROP_SESSION_EXPIRY, session_expiry) if session_expiry else b""
    body = enc_str("MQTT") + bytes([5, flags]) + struct.pack("!H", keepalive) + enc_props(props)
    body += enc_str(client_id)
    if will is not None:
        body += enc_props() + enc_str(will.topic) + enc_bin(will.payload)
    if username is not None:
        body += enc_str(username)
    if password is not None:
        body += enc_bin(password.encode("utf-8"))
    return packet(CONNECT, 0, body)


def publish_packet(topic: str, payload: bytes, qos: int = 0, retain: bool = False, packet_id: int = 0,
                   dup: bool = False) -> bytes:
    if qos not in (0, 1):
        raise ValueError("이 클라이언트는 QoS 0·1 만 보낸다")
    if not topic or "+" in topic or "#" in topic:
        raise ValueError("발행 토픽에는 와일드카드를 쓸 수 없다")
    body = enc_str(topic)
    if qos:
        if not 1 <= packet_id <= 0xFFFF:
            raise ValueError("QoS 1 packet id 는 1~65535")
        body += struct.pack("!H", packet_id)
    body += enc_props() + payload
    return packet(PUBLISH, (0x08 if dup else 0) | (qos << 1) | (1 if retain else 0), body)


PINGREQ_PACKET = bytes([PINGREQ << 4, 0])
DISCONNECT_PACKET = bytes([DISCONNECT << 4, 0])   # reason 0(정상 종료) — Will 은 발행되지 않는다


def parse_props(buf: bytes, i: int) -> tuple[dict, int]:
    """CONNACK 속성 중 쓰는 것만 읽고 나머지는 건너뛴다. 길이 정보는 속성 길이로 끝을 정한다."""
    n, i = decode_varint(buf, i)
    end, out = i + n, {}
    if end > len(buf):
        raise MqttError("속성 길이가 패킷보다 김")
    while i < end:
        pid = buf[i]
        i += 1
        if pid in (0x01, 0x17, 0x19, 0x24, 0x25, 0x28, 0x29, 0x2A):          # 1 바이트
            out[pid], i = buf[i], i + 1
        elif pid in (0x13, 0x21, 0x22):                                      # 2 바이트
            out[pid], i = struct.unpack_from("!H", buf, i)[0], i + 2
        elif pid in (0x02, 0x11, 0x18, 0x27):                                # 4 바이트
            out[pid], i = struct.unpack_from("!I", buf, i)[0], i + 4
        elif pid == 0x0B:                                                    # 가변 길이 정수
            out[pid], i = decode_varint(buf, i)
        elif pid in (0x03, 0x08, 0x09, 0x12, 0x15, 0x16, 0x1A, 0x1C, 0x1F):  # 문자열·이진
            ln = struct.unpack_from("!H", buf, i)[0]
            out[pid], i = buf[i + 2:i + 2 + ln], i + 2 + ln
        elif pid == 0x26:                                                    # 사용자 속성(문자열 쌍)
            for _ in range(2):
                i += 2 + struct.unpack_from("!H", buf, i)[0]
        else:
            raise MqttError(f"모르는 속성 0x{pid:02X}")
    return out, end


# ---------------- 클라이언트 ----------------

class Client:
    """연결 1회용 클라이언트. 끊기면 새 Client 를 만든다(재연결 정책은 호출자 몫).

    수신 스레드 하나가 CONNACK 이후 들어오는 PUBACK·PINGRESP·DISCONNECT 를 처리하고, keepalive 의 절반 동안
    보낸 것이 없으면 PINGREQ 를 보낸다. keepalive 의 1.5배 동안 아무것도 못 받으면 끊긴 것으로 본다.
    """

    def __init__(self, host: str, port: int = 1883, client_id: str = "", *, keepalive: int = 30,
                 clean_start: bool = True, session_expiry: int = 0, username: str | None = None,
                 password: str | None = None, will: Will | None = None, tls: bool = False,
                 ssl_context: ssl.SSLContext | None = None, timeout: float = 10.0):
        self.host, self.port, self.client_id = host, int(port), client_id
        self.keepalive, self.clean_start, self.session_expiry = int(keepalive), clean_start, int(session_expiry)
        self.username, self._password, self.will = username, password, will
        self.tls, self.ssl_context, self.timeout = tls, ssl_context, timeout
        self.sock: socket.socket | None = None
        self.session_present = False
        self.max_packet_size: int | None = None   # 브로커가 CONNACK 으로 알려 준 최대 패킷 크기
        self.connected = False
        self.error: str | None = None             # 끊긴 이유(화면 표시용, 비밀값 없음)
        self._wlock = threading.Lock()
        self._state = threading.Condition()
        self._acks: dict[int, int] = {}           # packet id → PUBACK reason
        self._next_id = 0
        self._last_tx = self._last_rx = time.monotonic()
        self._reader: threading.Thread | None = None

    def __repr__(self) -> str:   # 비밀번호가 디버그 출력에 나오지 않게
        return f"Client({self.host}:{self.port}, id={self.client_id!r}, tls={self.tls})"

    # --- 연결 ---
    def connect(self) -> None:
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        try:
            if self.tls:
                ctx = self.ssl_context or ssl.create_default_context()
                raw = ctx.wrap_socket(raw, server_hostname=self.host)
            self.sock = raw
            self._send(connect_packet(self.client_id, self.keepalive, self.clean_start, self.username,
                                      self._password, self.will, self.session_expiry))
            kind, _, body = self._read_packet()
            if kind != CONNACK or len(body) < 2:
                raise MqttError("CONNACK 이 아닌 응답")
            self.session_present = bool(body[0] & 0x01)
            if body[1] >= 0x80:
                raise ConnectRefused(body[1])
            props, _ = parse_props(body, 2) if len(body) > 2 else ({}, 2)
            self.max_packet_size = props.get(PROP_MAXIMUM_PACKET_SIZE)
            ka = props.get(0x13)   # 서버가 정한 keepalive 가 있으면 그것을 따른다
            if ka is not None:
                self.keepalive = ka
        except BaseException:
            raw.close()
            self.sock = None
            raise
        self.connected = True
        self._last_rx = time.monotonic()
        self._reader = threading.Thread(target=self._read_loop, name="mqtt-reader", daemon=True)
        self._reader.start()

    def disconnect(self) -> None:
        """정상 종료(DISCONNECT reason 0). Will 은 발행되지 않는다."""
        if self.sock is None:
            return
        try:
            if self.connected:
                self._send(DISCONNECT_PACKET)
        except OSError:
            pass
        self._close("정상 종료")

    def close(self) -> None:
        """DISCONNECT 없이 소켓만 닫는다(브로커는 Will 을 발행한다)."""
        self._close("닫음")

    # --- 발행 ---
    def publish(self, topic: str, payload: bytes | str, qos: int = 1, retain: bool = False,
                timeout: float | None = None) -> None:
        """QoS 1 이면 PUBACK 까지 기다린다. 시간 제한을 넘기면 연결을 닫고 PublishTimeout."""
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        if not self.connected:
            raise MqttError(self.error or "연결되지 않음")
        pid = self._alloc_id() if qos else 0
        pkt = publish_packet(topic, payload, qos, retain, pid)
        if self.max_packet_size and len(pkt) > self.max_packet_size:
            raise ValueError(f"패킷 {len(pkt)} 바이트가 브로커 한도 {self.max_packet_size} 를 넘음")
        self._send(pkt)
        if not qos:
            return
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        with self._state:
            while pid not in self._acks:
                left = deadline - time.monotonic()
                if not self.connected:
                    raise MqttError(self.error or "PUBACK 전에 연결이 끊김")
                if left <= 0:
                    break
                self._state.wait(left)
            reason = self._acks.pop(pid, None)
        if reason is None:
            self._close("PUBACK 시간 초과")
            raise PublishTimeout(f"PUBACK 을 {self.timeout if timeout is None else timeout}s 안에 받지 못함")
        if reason >= 0x80:
            raise PublishRejected(reason)

    # --- 내부 ---
    def _alloc_id(self) -> int:
        with self._state:
            self._next_id = self._next_id % 0xFFFF + 1
            return self._next_id

    def _send(self, data: bytes) -> None:
        sock = self.sock
        if sock is None:
            raise MqttError(self.error or "연결되지 않음")
        try:
            with self._wlock:
                sock.sendall(data)
                self._last_tx = time.monotonic()
        except OSError as e:
            self._close(f"보내기 실패 ({e.__class__.__name__})")
            raise MqttError(self.error) from None

    def _recv_exact(self, n: int) -> bytes:
        sock, buf = self.sock, bytearray()
        if sock is None:
            raise MqttError(self.error or "연결되지 않음")
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise MqttError("브로커가 연결을 닫음")
            buf += chunk
        return bytes(buf)

    def _read_packet(self) -> tuple[int, int, bytes]:
        h = self._recv_exact(1)[0]
        n = shift = 0
        for k in range(4):
            b = self._recv_exact(1)[0]
            n |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                break
        else:
            raise MqttError("남은 길이가 4바이트를 넘음")
        return h >> 4, h & 0x0F, self._recv_exact(n) if n else b""

    def _read_loop(self) -> None:
        sock = self.sock
        tick = max(0.2, min(1.0, self.keepalive / 4)) if self.keepalive else 1.0
        while self.connected and sock is self.sock:
            # 패킷 경계가 깨지지 않게 시간 제한은 첫 바이트를 기다리는 select 에만 둔다(TLS 는 이미 풀린 바이트 먼저)
            try:
                ready = (isinstance(sock, ssl.SSLSocket) and sock.pending()) or select.select([sock], [], [], tick)[0]
            except (OSError, ValueError):
                self._close("받기 실패")
                return
            if not ready:
                if self._keepalive_due():
                    return
                continue
            try:
                kind, _, body = self._read_packet()
            except (OSError, MqttError) as e:
                self._close(str(e) if isinstance(e, MqttError) else f"받기 실패 ({e.__class__.__name__})")
                return
            self._last_rx = time.monotonic()
            if kind == PUBACK and len(body) >= 2:
                pid = struct.unpack_from("!H", body)[0]
                with self._state:
                    self._acks[pid] = body[2] if len(body) > 2 else 0
                    self._state.notify_all()
            elif kind == DISCONNECT:
                self._close(f"브로커가 끊음 0x{body[0] if body else 0:02X}")
                return
            # PINGRESP 는 수신 시각 갱신으로 충분하다. 구독하지 않으므로 PUBLISH 는 오지 않는다.
            if self._keepalive_due():
                return

    def _keepalive_due(self) -> bool:
        """PINGREQ 를 보낼 때면 보내고, 오래 응답이 없으면 끊는다. 끊었으면 True."""
        if not self.keepalive or not self.connected:
            return not self.connected
        now = time.monotonic()
        if now - self._last_rx > self.keepalive * 1.5:
            self._close("keepalive 응답 없음")
            return True
        if now - self._last_tx >= self.keepalive / 2:
            try:
                self._send(PINGREQ_PACKET)
            except MqttError:
                return True
        return False

    def _close(self, why: str) -> None:
        with self._state:
            if self.connected or self.error is None:
                self.error = why
            self.connected = False
            self._state.notify_all()
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
