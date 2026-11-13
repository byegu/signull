"""python3 -m unittest -v test_mqtt_lite  (infra/sensor-forwarder 에서)

FakeBroker 는 socket 으로 만든 가짜 브로커다. 패킷 해석을 mqtt_lite 와 따로 구현해 바이트 단위로 대조한다.
test_gateway_publish.py 도 이 가짜 브로커를 쓴다. 실제 mosquitto 는 쓰지 않는다(README 의 수동 확인 참고).
"""
from __future__ import annotations

import socket
import struct
import threading
import time
import unittest

import mqtt_lite as m


def read_varint(buf: bytes, i: int) -> tuple[int, int]:
    v = shift = 0
    while True:
        b = buf[i]
        i += 1
        v |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return v, i


def read_str(buf: bytes, i: int) -> tuple[bytes, int]:
    n = struct.unpack_from("!H", buf, i)[0]
    return buf[i + 2:i + 2 + n], i + 2 + n


class Conn:
    """가짜 브로커가 받은 연결 1개의 기록."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.connect: dict | None = None
        self.packets: list[tuple[int, int, bytes]] = []   # (종류, 플래그, 본문)
        self.publishes: list[dict] = []
        self.closed = threading.Event()


class FakeBroker:
    """CONNECT → CONNACK, PUBLISH QoS1 → PUBACK, PINGREQ → PINGRESP 만 하는 가짜 브로커.

    connack_reason: CONNACK reason. puback: packet 순번(1부터, 연결 무관 누적) → None(응답 안 함)·reason 정수.
    drop_after: 이 개수만큼 PUBLISH 를 받으면 PUBACK 없이 연결을 끊는다(끊김 재현). retained: 토픽별 마지막 retain 값.
    Will 은 DISCONNECT 없이 끊긴 연결의 Will 을 retained·will_published 에 반영한다.
    auth: (사용자명, 비밀번호) → CONNACK reason. 있으면 connack_reason 대신 쓴다(자격 증명 교체 시험).
    """

    def __init__(self, connack_reason: int = 0, connack_props: bytes = b""):
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.port = self.srv.getsockname()[1]
        self.connack_reason, self.connack_props = connack_reason, connack_props
        self.puback: dict[int, int | None] = {}
        self.drop_after: int | None = None
        self.auth = None
        self.conns: list[Conn] = []
        self.retained: dict[str, bytes] = {}
        self.will_published: list[tuple[str, bytes]] = []
        self.n_publish = 0
        self.lock = threading.Lock()
        self.stopped = False
        threading.Thread(target=self._accept, daemon=True).start()

    def stop(self) -> None:
        self.stopped = True
        try:
            self.srv.shutdown(socket.SHUT_RDWR)   # Linux 는 close 만으로 accept 대기가 풀리지 않아 계속 연결을 받는다
        except OSError:
            pass
        self.srv.close()
        for c in self.conns:
            try:
                c.sock.close()
            except OSError:
                pass

    def kill_all(self) -> None:
        """브로커 쪽에서 모든 연결을 끊는다(네트워크 끊김 재현)."""
        for c in list(self.conns):
            try:
                c.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def wait(self, cond, timeout: float = 5.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.01)
        return cond()

    def all_publishes(self) -> list[dict]:
        with self.lock:
            return [p for c in self.conns for p in c.publishes]

    def _accept(self) -> None:
        while not self.stopped:
            try:
                s, _ = self.srv.accept()
            except OSError:
                return
            c = Conn(s)
            with self.lock:
                self.conns.append(c)
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    @staticmethod
    def _recv(s: socket.socket, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError
            buf += chunk
        return buf

    def _read(self, s: socket.socket) -> tuple[int, int, bytes]:
        h = self._recv(s, 1)[0]
        n = shift = 0
        while True:
            b = self._recv(s, 1)[0]
            n |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                break
        return h >> 4, h & 0x0F, self._recv(s, n) if n else b""

    def _serve(self, c: Conn) -> None:
        graceful = False
        try:
            while True:
                kind, flags, body = self._read(c.sock)
                c.packets.append((kind, flags, body))
                if kind == 1:
                    c.connect = parse_connect(body)
                    reason = (self.auth(c.connect.get("username"), c.connect.get("password")) if self.auth
                              else self.connack_reason)
                    c.sock.sendall(bytes([0x20, 3 + len(self.connack_props), 0, reason,
                                          len(self.connack_props)]) + self.connack_props)
                    if reason >= 0x80:
                        return
                elif kind == 3:
                    qos, retain = (flags >> 1) & 3, flags & 1
                    topic, i = read_str(body, 0)
                    pid = None
                    if qos:
                        pid = struct.unpack_from("!H", body, i)[0]
                        i += 2
                    plen, i = read_varint(body, i)
                    i += plen
                    pub = {"topic": topic.decode(), "payload": body[i:], "qos": qos, "retain": bool(retain),
                           "pid": pid}
                    with self.lock:
                        self.n_publish += 1
                        k = self.n_publish
                        c.publishes.append(pub)
                        if retain:
                            self.retained[pub["topic"]] = pub["payload"]
                    if self.drop_after is not None and k >= self.drop_after:
                        self.drop_after = None
                        return
                    if qos:
                        reason = self.puback.get(k, 0)
                        if reason is None:
                            continue
                        c.sock.sendall(bytes([0x40, 2, pid >> 8, pid & 0xFF]) if reason == 0 else
                                       bytes([0x40, 4, pid >> 8, pid & 0xFF, reason, 0]))
                elif kind == 12:
                    c.sock.sendall(bytes([0xD0, 0]))
                elif kind == 14:
                    graceful = True
                    return
        except (ConnectionError, OSError, IndexError):
            pass
        finally:
            w = c.connect and c.connect.get("will")
            if w and not graceful:
                with self.lock:
                    self.will_published.append((w["topic"], w["payload"]))
                    if w["retain"]:
                        self.retained[w["topic"]] = w["payload"]
            c.closed.set()
            try:
                c.sock.close()
            except OSError:
                pass


def parse_connect(body: bytes) -> dict:
    name, i = read_str(body, 0)
    level, flags = body[i], body[i + 1]
    keepalive = struct.unpack_from("!H", body, i + 2)[0]
    i += 4
    plen, i = read_varint(body, i)
    props = body[i:i + plen]
    i += plen
    cid, i = read_str(body, i)
    out = {"name": name, "level": level, "flags": flags, "keepalive": keepalive, "props": props,
           "client_id": cid.decode(), "clean_start": bool(flags & 2), "will": None}
    if flags & 0x04:
        wplen, i = read_varint(body, i)
        i += wplen
        topic, i = read_str(body, i)
        payload, i = read_str(body, i)
        out["will"] = {"topic": topic.decode(), "payload": payload, "qos": (flags >> 3) & 3,
                       "retain": bool(flags & 0x20)}
    if flags & 0x80:
        u, i = read_str(body, i)
        out["username"] = u.decode()
    if flags & 0x40:
        p, i = read_str(body, i)
        out["password"] = p.decode()
    return out


class EncodingTest(unittest.TestCase):
    def test_varint_boundaries(self):
        cases = {0: b"\x00", 127: b"\x7f", 128: b"\x80\x01", 16383: b"\xff\x7f", 16384: b"\x80\x80\x01",
                 2097151: b"\xff\xff\x7f", 2097152: b"\x80\x80\x80\x01", 268435455: b"\xff\xff\xff\x7f"}
        for n, enc in cases.items():
            self.assertEqual(m.encode_varint(n), enc, n)
            self.assertEqual(m.decode_varint(enc + b"\x99"), (n, len(enc)), n)
        for bad in (-1, 268435456):
            with self.assertRaises(ValueError):
                m.encode_varint(bad)
        with self.assertRaises(m.MqttError):
            m.decode_varint(b"\xff\xff\xff\xff\x01")
        with self.assertRaises(m.MqttError):
            m.decode_varint(b"\x80")

    def test_connect_bytes_minimal(self):
        pkt = m.connect_packet("gw", keepalive=30)
        body = b"\x00\x04MQTT" + b"\x05" + b"\x02" + b"\x00\x1e" + b"\x00" + b"\x00\x02gw"
        self.assertEqual(pkt, b"\x10" + bytes([len(body)]) + body)

    def test_connect_properties_length_and_flags(self):
        will = m.Will("signull/local/v1/gw/G1/status", b'{"state":"offline"}', qos=1, retain=True)
        pkt = m.connect_packet("G1-x", keepalive=30, clean_start=False, username="u", password="pw",
                               will=will, session_expiry=3600)
        rem, i = m.decode_varint(pkt, 1)
        self.assertEqual(len(pkt) - i, rem)
        c = parse_connect(pkt[i:])
        self.assertEqual((c["name"], c["level"], c["keepalive"]), (b"MQTT", 5, 30))
        self.assertEqual(c["props"], b"\x11\x00\x00\x0e\x10")   # session expiry 3600, 속성 길이 5
        self.assertEqual(c["flags"], 0x80 | 0x40 | 0x20 | 0x08 | 0x04)   # user, pass, will retain, will QoS1, will
        self.assertFalse(c["clean_start"])
        self.assertEqual(c["will"]["topic"], will.topic)
        self.assertEqual((c["username"], c["password"]), ("u", "pw"))

    def test_publish_bytes(self):
        pkt = m.publish_packet("a/b", b"hi", qos=1, retain=True, packet_id=258)
        self.assertEqual(pkt, b"\x33" + bytes([10]) + b"\x00\x03a/b" + b"\x01\x02" + b"\x00" + b"hi")
        self.assertEqual(m.publish_packet("a", b"", qos=0), b"\x30\x04\x00\x01a\x00")
        with self.assertRaises(ValueError):
            m.publish_packet("a/#", b"", qos=0)
        with self.assertRaises(ValueError):
            m.publish_packet("a", b"", qos=1, packet_id=0)

    def test_large_payload_uses_multibyte_length(self):
        pkt = m.publish_packet("t", b"x" * 300, qos=0)
        rem, i = m.decode_varint(pkt, 1)
        self.assertEqual((rem, i), (2 + 1 + 1 + 300, 3))

    def test_connack_props_skip_unknown_and_read_max_packet(self):
        props = b"\x27\x00\x00\x10\x00" + b"\x1f\x00\x02ok" + b"\x26\x00\x01k\x00\x01v" + b"\x21\x00\x0a"
        out, end = m.parse_props(m.enc_props(props), 0)
        self.assertEqual(out[m.PROP_MAXIMUM_PACKET_SIZE], 4096)
        self.assertEqual(out[m.PROP_RECEIVE_MAXIMUM], 10)
        self.assertEqual(end, 1 + len(props))

    def test_repr_hides_password(self):
        self.assertNotIn("secret", repr(m.Client("h", password="secret")))


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.b = FakeBroker()

    def tearDown(self):
        self.b.stop()

    def client(self, **kw) -> m.Client:
        c = m.Client("127.0.0.1", self.b.port, "G1-test", timeout=2, **kw)
        c.connect()
        self.addCleanup(c.close)
        return c

    def test_qos1_waits_puback_and_ids_increase(self):
        c = self.client()
        c.publish("t/up", b"1", qos=1)
        c.publish("t/up", b"2", qos=1)
        c.publish("t/up", b"3", qos=0)
        self.assertTrue(self.b.wait(lambda: len(self.b.all_publishes()) == 3))
        pubs = self.b.all_publishes()
        self.assertEqual([p["pid"] for p in pubs], [1, 2, None])
        self.assertEqual([p["payload"] for p in pubs], [b"1", b"2", b"3"])

    def test_puback_timeout_closes(self):
        self.b.puback[1] = None
        c = self.client()
        with self.assertRaises(m.PublishTimeout):
            c.publish("t/up", b"x", timeout=0.3)
        self.assertFalse(c.connected)
        with self.assertRaises(m.MqttError):
            c.publish("t/up", b"y")

    def test_puback_error_reason(self):
        self.b.puback[1] = 0x87
        c = self.client()
        with self.assertRaises(m.PublishRejected) as cm:
            c.publish("t/up", b"x")
        self.assertEqual(cm.exception.reason, 0x87)
        self.assertTrue(c.connected)

    def test_connection_lost_while_waiting(self):
        self.b.drop_after = 1
        c = self.client()
        with self.assertRaises(m.MqttError):
            c.publish("t/up", b"x", timeout=3)
        self.assertFalse(c.connected)

    def test_connack_refused(self):
        self.b.connack_reason = 0x86
        c = m.Client("127.0.0.1", self.b.port, "G1", username="u", password="wrong", timeout=2)
        with self.assertRaises(m.ConnectRefused) as cm:
            c.connect()
        self.assertEqual(cm.exception.reason, 0x86)
        self.assertNotIn("wrong", str(cm.exception))

    def test_will_published_on_abrupt_close_not_on_disconnect(self):
        will = m.Will("t/status", b'{"state":"offline"}')
        c = self.client(will=will)
        c.publish("t/status", b'{"state":"online"}', retain=True)
        self.assertEqual(self.b.retained["t/status"], b'{"state":"online"}')
        c.close()
        self.assertTrue(self.b.wait(lambda: self.b.retained["t/status"] == b'{"state":"offline"}'))
        c2 = self.client(will=will)
        c2.publish("t/status", b'{"state":"online"}', retain=True)
        c2.disconnect()
        self.assertTrue(self.b.conns[-1].closed.wait(2))
        self.assertEqual(self.b.retained["t/status"], b'{"state":"online"}')
        self.assertEqual(len(self.b.will_published), 1)
        self.assertEqual(self.b.conns[-1].packets[-1][0], 14)

    def test_pingreq_when_idle(self):
        c = self.client(keepalive=1)
        self.assertTrue(self.b.wait(lambda: any(k == 12 for k, _, _ in self.b.conns[-1].packets), 3))
        self.assertTrue(c.connected)

    def test_max_packet_size_from_connack(self):
        self.b.connack_props = b"\x27\x00\x00\x00\x20"
        c = self.client()
        self.assertEqual(c.max_packet_size, 32)
        with self.assertRaises(ValueError):
            c.publish("t/up", b"x" * 64)


if __name__ == "__main__":
    unittest.main()
