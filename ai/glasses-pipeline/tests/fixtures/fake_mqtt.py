"""시험용 최소 MQTT 브로커(3.1.1·5, QoS 0/1, 와일드카드 +/#). 표준 라이브러리만 쓴다.

용도: `python -m glasspipe` 를 실제 브로커 없이 띄워 up 묶음을 넣고, 연결 끊김을 흉내 낸다.
- 시험 코드는 클라이언트 없이 `broker.publish(topic, payload)` 로 구독자에게 직접 보낸다.
- 인증은 받지 않는다(사용자 이름만 기록, 비밀번호는 저장하지 않음).
- retained·Will·세션 지속·QoS 2 는 구현하지 않는다(분석기 수신 경로 확인 범위 밖).
"""
from __future__ import annotations

import socket
import struct
import threading
import time


def _enc_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n:
            b |= 0x80
        out.append(b)
        if not n:
            return bytes(out)


def _dec_varint(buf: bytes, i: int) -> tuple[int, int]:
    mult, val = 1, 0
    while True:
        b = buf[i]
        i += 1
        val += (b & 0x7F) * mult
        if not b & 0x80:
            return val, i
        mult *= 128


def _enc_str(s: str | bytes) -> bytes:
    b = s.encode() if isinstance(s, str) else s
    return struct.pack("!H", len(b)) + b


def _dec_str(buf: bytes, i: int) -> tuple[str, int]:
    n = struct.unpack_from("!H", buf, i)[0]
    return buf[i + 2:i + 2 + n].decode("utf-8", "replace"), i + 2 + n


def topic_matches(flt: str, topic: str) -> bool:
    f, t = flt.split("/"), topic.split("/")
    for i, part in enumerate(f):
        if part == "#":
            return True
        if i >= len(t):
            return False
        if part != "+" and part != t[i]:
            return False
    return len(f) == len(t)


class _Client:
    def __init__(self, broker: "FakeMqttBroker", sock: socket.socket):
        self.broker = broker
        self.sock = sock
        self.level = 4
        self.client_id = ""
        self.username: str | None = None
        self.subs: dict[str, int] = {}
        self.lock = threading.Lock()
        self.alive = True
        self.next_pid = 1

    def send(self, data: bytes) -> None:
        with self.lock:
            try:
                self.sock.sendall(data)
            except OSError:
                self.alive = False

    def read_packet(self) -> tuple[int, int, bytes] | None:
        hdr = self._recv(1)
        if not hdr:
            return None
        mult, rem = 1, 0
        while True:
            b = self._recv(1)
            if not b:
                return None
            rem += (b[0] & 0x7F) * mult
            if not b[0] & 0x80:
                break
            mult *= 128
        body = self._recv(rem) if rem else b""
        if body is None:
            return None
        return hdr[0] >> 4, hdr[0] & 0x0F, body

    def _recv(self, n: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < n:
            try:
                chunk = self.sock.recv(n - len(buf))
            except OSError:
                return None
            if not chunk:
                return None
            buf += chunk
        return bytes(buf)

    def props_len(self, body: bytes, i: int) -> int:
        if self.level != 5:
            return i
        n, i = _dec_varint(body, i)
        return i + n

    def run(self) -> None:
        try:
            while self.alive and not self.broker._stopping:
                pkt = self.read_packet()
                if pkt is None:
                    break
                ptype, flags, body = pkt
                if ptype == 1:  # CONNECT
                    _, i = _dec_str(body, 0)
                    self.level = body[i]
                    cflags = body[i + 1]
                    i += 4
                    i = self.props_len(body, i)
                    self.client_id, i = _dec_str(body, i)
                    if cflags & 0x04:  # will
                        i = self.props_len(body, i)
                        _, i = _dec_str(body, i)
                        _, i = _dec_str(body, i)
                    if cflags & 0x80:
                        self.username, i = _dec_str(body, i)
                    if self.broker.reject_connect:
                        rc = b"\x00\x87\x00" if self.level == 5 else b"\x00\x05"
                        self.send(b"\x20" + _enc_varint(len(rc)) + rc)
                        break
                    ack = b"\x00\x00" + (b"\x00" if self.level == 5 else b"")
                    self.send(b"\x20" + _enc_varint(len(ack)) + ack)
                    self.broker._on_connect(self)
                elif ptype == 8:  # SUBSCRIBE
                    pid = body[0:2]
                    i = self.props_len(body, 2)
                    codes = bytearray()
                    while i < len(body):
                        flt, i = _dec_str(body, i)
                        opts = body[i]
                        i += 1
                        q = min(opts & 0x03, 1)
                        self.subs[flt] = q
                        codes.append(q)
                    payload = pid + (b"\x00" if self.level == 5 else b"") + bytes(codes)
                    self.send(b"\x90" + _enc_varint(len(payload)) + payload)
                    self.broker._on_subscribe(self)
                elif ptype == 10:  # UNSUBSCRIBE
                    pid = body[0:2]
                    i = self.props_len(body, 2)
                    n = 0
                    while i < len(body):
                        flt, i = _dec_str(body, i)
                        self.subs.pop(flt, None)
                        n += 1
                    payload = pid + ((b"\x00" + b"\x00" * n) if self.level == 5 else b"")
                    self.send(b"\xb0" + _enc_varint(len(payload)) + payload)
                elif ptype == 3:  # PUBLISH (클라이언트 → 브로커)
                    qos = (flags >> 1) & 0x03
                    topic, i = _dec_str(body, 0)
                    pid = None
                    if qos:
                        pid = body[i:i + 2]
                        i += 2
                    i = self.props_len(body, i)
                    if qos == 1:
                        self.send(b"\x40\x02" + pid)
                    self.broker.publish(topic, body[i:])
                elif ptype == 4:  # PUBACK (구독자 → 브로커)
                    self.broker._acks += 1
                elif ptype == 12:  # PINGREQ
                    self.send(b"\xd0\x00")
                elif ptype == 14:  # DISCONNECT
                    break
        finally:
            self.alive = False
            try:
                self.sock.close()
            except OSError:
                pass
            self.broker._on_close(self)

    def deliver(self, topic: str, payload: bytes, qos: int) -> None:
        props = b"\x00" if self.level == 5 else b""
        if qos:
            pid = self.next_pid
            self.next_pid = pid % 65535 + 1
            var = _enc_str(topic) + struct.pack("!H", pid) + props
            hdr = 0x32
        else:
            var = _enc_str(topic) + props
            hdr = 0x30
        self.send(bytes([hdr]) + _enc_varint(len(var) + len(payload)) + var + payload)


class FakeMqttBroker:
    """`with FakeMqttBroker() as b:` → `b.port`. 구독 대기 `b.wait_subscribed(pattern)`, 끊기 `b.kick_all()`."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0):
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind((host, port))
        self._srv.listen(16)
        self.host, self.port = self._srv.getsockname()
        self._clients: list[_Client] = []
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._stopping = False
        self.reject_connect = False
        self.connects = 0
        self.usernames: list[str | None] = []
        self.published = 0
        self._acks = 0
        self._thread = threading.Thread(target=self._accept, name="fake-mqtt", daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self):
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stopping = True
        try:
            self._srv.close()
        except OSError:
            pass
        self.kick_all()

    def _accept(self) -> None:
        while not self._stopping:
            try:
                s, _ = self._srv.accept()
            except OSError:
                return
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            c = _Client(self, s)
            with self._lock:
                self._clients.append(c)
            threading.Thread(target=c.run, daemon=True).start()

    def _on_connect(self, c: _Client) -> None:
        with self._cond:
            self.connects += 1
            self.usernames.append(c.username)
            self._cond.notify_all()

    def _on_subscribe(self, c: _Client) -> None:
        with self._cond:
            self._cond.notify_all()

    def _on_close(self, c: _Client) -> None:
        with self._cond:
            if c in self._clients:
                self._clients.remove(c)
            self._cond.notify_all()

    def subscriptions(self) -> list[str]:
        with self._lock:
            return [f for c in self._clients for f in c.subs]

    def wait_subscribed(self, topic: str, timeout: float = 30.0) -> bool:
        """`topic`(구체 토픽)을 받는 구독자가 생길 때까지 기다린다."""
        end = time.monotonic() + timeout
        with self._cond:
            while True:
                if any(topic_matches(f, topic) for c in self._clients for f in c.subs):
                    return True
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(left)

    def publish(self, topic: str, payload: bytes | str, qos: int = 1) -> int:
        """구독자에게 전달. 반환 = 전달한 구독자 수."""
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        with self._lock:
            targets = [(c, max(q for f, q in c.subs.items() if topic_matches(f, topic)))
                       for c in self._clients if any(topic_matches(f, topic) for f in c.subs)]
        for c, q in targets:
            c.deliver(topic, payload, min(q, qos))
        self.published += 1
        return len(targets)

    def kick_all(self) -> None:
        """모든 연결을 끊는다(브로커 장애 흉내). 리스너는 살아 있으므로 재연결은 가능."""
        with self._lock:
            cl = list(self._clients)
        for c in cl:
            c.alive = False
            try:
                c.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
