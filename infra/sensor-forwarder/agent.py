"""Signull 센서 연결 프로그램의 핵심 (S15P31B104-197). 화면은 signull_sensor.pyw.

현장 노트북(Windows 모바일 핫스팟)에서 센서(node_ble NET_UPLINK)의 UDP 데이터그램을 직접 받고,
센서별 연결 상태를 판정해 서비스 서버로 1초마다 보낸다. make live·WSL·net-relay 없이 동작한다.
서버 인증은 웹 로그인과 같은 감독관 이름·개인 접속 코드로 한다. 로그인한 감독관이 볼 수 있는 고사실의 센서만
PUT /api/v1/rooms/{roomId}/sensor-heartbeats 로 올라간다(서버 전용 키를 노트북에 두지 않는다).

- 상태 판정은 데이터그램 머리말(observer_id·boot_id·seq)만 읽는다. 관측 내용은 MQTT 관측 전송을 켰을 때만 해석·기록·발행하고
  화면·로그에는 출력하지 않는다.
- 센서가 처음 보이거나 재부팅(boot_id 변경)하면 실험실 live 와 같은 설정 명령과 START 를 그 센서 주소로 보낸다.
  (센서 ID·키·Wi-Fi 는 보드에 저장된 값을 쓴다. 네트워크로 KEY·NET 명령은 보내지 않는다.)
- UDP 명령은 유실될 수 있어 START 를 keepalive_s 마다 다시 보낸다. 펌웨어는 이미 시작된 상태의 START 에 ack 만 한다
  (aiglass_common.c). START 를 못 받은 센서도 hb(5 s)는 보내므로 발견은 되지만 연결됨·응답 지연을 오간다.
- 데이터그램에는 인증이 없다. 같은 핫스팟의 기기가 센서 ID 를 흉내 낼 수 있으므로 설정한 센서 ID 만 다루고,
  센서당 설정 전송은 한 번에 하나·min_setup_gap_s 간격으로 제한한다. 현장 핫스팟을 신뢰하는 전제다.
- 상태: 마지막 수신 후 stale_s 이하 ONLINE, offline_s 이하 DELAYED, 그 밖 OFFLINE.
  기본 3 s·10 s 는 실험실 live.health 의 **실측 전 시작값**(G-28 미결정)이다.
- MQTT 관측 전송(S15P31B104-110)은 설정 "mqtt" 의 host·gateway_id 가 있을 때만 켠다. 켜면 데이터그램 본문을 해석해
  (net_decode) 사용자 폴더의 <gw_boot_id>.jsonl 에 기록하고 108 계약 `up`·`status` 로 발행한다(gateway_publish).
  꺼져 있으면 그 모듈들을 import 하지 않고 위의 머리말 처리만 한다(지시서 J-7, 제안·팀 확인 필요).
  발행은 별도 스레드·큐라 브로커가 없거나 느려도 서버 보고(heartbeat)는 그대로 간다.
Python 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import json
import os
import re
import socket
import struct
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from forward import iso

MAGIC = b"AG"
HEADER = struct.Struct("<2sBBIIHHB")  # magic, ver, flags, boot_id, seq, n_lines, raw_len, oid_len (실험실 net_udp.py 와 같음)
SETUP_COMMANDS = ("STOP", "FILTER ALL", "DETAIL OFF", "START")  # 실험실 live.setup_commands 중 node_ble 에 필요한 것
DEFAULTS = {
    "service": "https://k15b104.p.ssafy.io:8443",
    "name": "",          # 감독관 이름 (웹 로그인과 같음)
    "code": "",          # 개인 접속 코드 (웹 로그인과 같음)
    "room_id": "",       # 고른 고사실. 비면 배정 고사실이 하나일 때 자동 선택
    "listen_port": 7777,
    # 받침 S1~S4 마다 BLE(OBS-B0x, C3)·와이파이(OBS-W0x, C5) 센서가 하나씩. 이 프로그램은 UDP 로 오는 BLE 센서만 받는다
    # (와이파이 센서는 BLE 게이트웨이 경유라 아직 못 받음). 표시 이름은 개발 DB 라벨과 같은 "종류+받침 번호"
    "nodes": {"OBS-B01": "B1", "OBS-B02": "B2", "OBS-B03": "B3", "OBS-B04": "B4"},
    "stale_s": 3.0,
    "offline_s": 10.0,
    "report_s": 1.0,
    "keepalive_s": 10.0,
    "min_setup_gap_s": 2.0,
    # MQTT 관측 전송. host·gateway_id 가 비면 꺼짐. password 는 이 설정 파일에만 두고 화면·로그에 내지 않는다.
    # username 은 비우면 gateway_id 를 쓴다. 브로커 ACL 이 `signull/+/v1/gw/%u/...`(사용자명=게이트웨이 ID)만 허용하기 때문
    "mqtt": {"host": "", "port": 8883, "tls": True, "env": "dev", "gateway_id": "", "username": "", "password": ""},
    "record_dir": "",    # 관측 원본 JSONL 폴더. 비면 설정 파일 옆 records
}
MQTT_ENVS = ("local", "dev", "prod")
GATEWAY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "Signull" / "sensor-agent.json"


OLD_NODES = ({"OBS-B01": "S1", "OBS-B02": "S2", "OBS-B03": "S3", "OBS-B04": "S4"},       # 2026-11-12 이전 기본값
             {"OBS-B01": "S1-B", "OBS-B02": "S2-B", "OBS-B03": "S3-B", "OBS-B04": "S4-B"})


def load_config(path: Path | None = None) -> dict:
    path = path or config_path()
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    cfg["mqtt"] = {**DEFAULTS["mqtt"], **(cfg.get("mqtt") if isinstance(cfg.get("mqtt"), dict) else {})}
    if cfg.get("nodes") in OLD_NODES:   # 예전 기본 이름으로 저장된 설정은 새 이름으로
        cfg["nodes"] = dict(DEFAULTS["nodes"])
    return cfg


def save_config(cfg: dict, path: Path | None = None) -> None:
    """사용자 폴더(%APPDATA%)에만 저장한다. 키는 화면·로그에 출력하지 않는다.
    Windows 에서 chmod 는 효과가 없고 %APPDATA% 의 기본 사용자 권한에 기댄다(평문 저장). 공용 노트북이면 README 참고."""
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def mqtt_enabled(cfg: dict) -> bool:
    m = cfg.get("mqtt") or {}
    return bool(str(m.get("host", "")).strip() and str(m.get("gateway_id", "")).strip())


def mqtt_username(m: dict) -> str:
    """브로커 사용자명. 비어 있으면 게이트웨이 ID 를 쓴다(브로커 ACL 의 %u 가 게이트웨이 ID 와 같아야 발행된다)."""
    return str(m.get("username") or "").strip() or str(m.get("gateway_id", "")).strip()


def mqtt_config_error(m: dict) -> str | None:
    """MQTT 설정 확인(화면 입력·시작 때). 꺼짐(host 빈 값)이면 None. 비밀번호 값은 메시지에 넣지 않는다."""
    if not str(m.get("host", "")).strip():
        return None
    if not GATEWAY_ID.fullmatch(str(m.get("gateway_id", ""))):
        return "게이트웨이 ID 는 영문·숫자·_·- 1~32자예요"
    if mqtt_username(m) != str(m.get("gateway_id", "")):
        # 다르면 브로커가 발행을 계속 거부한다(PUBACK 0x87). 비밀값이 아닌 두 ID 만 알려 준다
        return (f"브로커 사용자명({mqtt_username(m)})이 게이트웨이 ID({m.get('gateway_id')})와 달라요. "
                "브로커는 사용자명이 게이트웨이 ID 와 같을 때만 발행을 받아요 — 사용자명을 비우거나 같게 맞춰 주세요")
    if m.get("env") not in MQTT_ENVS:
        return "환경은 local·dev·prod 중 하나예요"
    try:
        port = int(m.get("port"))
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        return "포트는 1~65535 예요"
    return None


def record_dir(cfg: dict) -> Path:
    return Path(cfg.get("record_dir") or config_path().parent / "records")


def parse_header(data: bytes) -> tuple[str, int, int] | None:
    """데이터그램 머리말 → (observer_id, boot_id, seq). 형식이 아니면 None. 내용(관측)은 읽지 않는다."""
    if len(data) < HEADER.size or data[:2] != MAGIC:
        return None
    _, ver, _, boot_id, seq, _, _, oid_len = HEADER.unpack_from(data)
    if ver not in (1, 2) or len(data) < HEADER.size + oid_len or oid_len == 0:
        return None
    oid = data[HEADER.size:HEADER.size + oid_len].decode("ascii", "replace")
    return oid, boot_id, seq


@dataclass
class Board:
    boot_id: int
    addr: tuple
    last_rx: float          # time.monotonic() — 상태 판정용(벽시계 보정에 흔들리지 않음)
    last_rx_wall: float     # time.time() — 서버에 보낼 lastReceivedAt 용


@dataclass
class Tracker:
    """센서별 마지막 수신 시각과 상태 판정. 여러 스레드에서 쓰므로 잠금으로 보호한다."""
    nodes: dict
    stale_s: float = 3.0
    offline_s: float = 10.0
    boards: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def on_datagram(self, oid: str, boot_id: int, addr: tuple, now: float, wall: float | None = None) -> bool:
        """수신 기록. now 는 monotonic 시각. 새 센서이거나 재부팅이면 True(설정·START 를 보내야 함)."""
        wall = time.time() if wall is None else wall
        with self.lock:
            b = self.boards.get(oid)
            new = b is None or b.boot_id != boot_id
            if new:
                self.boards[oid] = Board(boot_id, addr, now, wall)
            else:
                b.addr, b.last_rx, b.last_rx_wall = addr, now, wall
            return new

    def status(self, oid: str, now: float) -> tuple[str, float | None, float | None]:
        """(상태, 경과 초, 마지막 수신 벽시계). now 는 monotonic 시각."""
        with self.lock:
            b = self.boards.get(oid)
            if b is None:
                return "OFFLINE", None, None
            age, wall = now - b.last_rx, b.last_rx_wall
        st = "ONLINE" if age <= self.stale_s else "DELAYED" if age <= self.offline_s else "OFFLINE"
        return st, age, wall

    def report(self, now: float, wall_now: float, all_offline: bool = False) -> dict:
        nodes = []
        for uid in self.nodes:
            st, _, wall = self.status(uid, now)
            nodes.append({"nodeUid": uid, "status": "OFFLINE" if all_offline else st,
                          "lastReceivedAt": iso(wall) if wall is not None else None})
        return {"schemaVersion": 1, "reportedAt": iso(wall_now), "nodes": nodes}


class AuthError(Exception):
    """이름·코드가 틀렸거나 로그인이 막힘. 다시 입력할 때까지 재시도하지 않는다(로그인 시도 제한)."""


class ServiceClient:
    """서비스 서버 호출. 접근 토큰은 메모리에만 두고 화면·로그에 출력하지 않는다."""

    def __init__(self, service: str, timeout: float = 5.0):
        self.service = service.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None

    def call(self, method: str, path: str, body: dict | None = None, auth: bool = True) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.service + "/api/v1" + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}").get("data") or {}

    def login(self, name: str, code: str) -> None:
        try:
            self.token = self.call("POST", "/auth/proctor/login", {"name": name.strip(), "personalCode": code.strip()}, auth=False)["accessToken"]
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                raise AuthError("이름 또는 접속 코드가 맞지 않아요") from None
            if e.code == 429:
                raise AuthError("로그인 시도가 너무 많아요. 잠시 뒤 '로그인 정보 다시 입력'을 눌러 주세요") from None
            raise

    def rooms(self) -> list[tuple[str, str]]:
        """로그인한 감독관이 볼 수 있는 고사실 (ID, 이름)."""
        out = []
        for rid in self.call("GET", "/me").get("roomIds") or []:
            out.append((str(rid), self.call("GET", f"/rooms/{rid}").get("name") or f"고사실 {rid}"))
        return out


class Agent:
    """UDP 수신 스레드 + 서버 보고 스레드. 화면은 snapshot() 을 읽는다."""

    def __init__(self, cfg: dict, log=print):
        self.cfg = cfg
        self.log = log
        self.tracker = Tracker(dict(cfg["nodes"]), float(cfg["stale_s"]), float(cfg["offline_s"]))
        self.stop_event = threading.Event()
        self.sock: socket.socket | None = None
        self.server = {"ok": None, "message": "서버 연결 확인 중", "unknown": []}
        self.client = ServiceClient(cfg["service"])
        self.auth_error: str | None = None
        self.rooms: list[tuple[str, str]] = []   # 고사실이 여럿이라 화면에서 골라야 할 때 채운다
        self.room_name = ""
        self.auth_lock = threading.Lock()
        self.rejected = 0   # 새로 로그인한 직후에도 401 이 이어지면 로그인 연타를 막으려고 멈춘다
        self.report_thread: threading.Thread | None = None
        self.setup_lock = threading.Lock()
        self.setup_busy: set[str] = set()
        self.setup_at: dict[str, float] = {}
        self.gateway = None          # MQTT 를 켰을 때만 gateway_publish.GatewayPublisher
        self.net_decode = None
        self.mqtt_error: str | None = None
        self.decode_errors = 0

    # --- 수신 ---
    def open_socket(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Windows 는 다른 프로그램이 192.168.137.1:7777 처럼 특정 주소로 잡고 있어도 0.0.0.0:7777 을 허락하고,
        # 센서 데이터그램은 더 구체적인 쪽(예: 남아 있는 win_relay)으로만 간다. 그러면 창은 열리지만 신호가 없다.
        # 배타 사용으로 열어 그런 경우 바로 실패하게 한다.
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("0.0.0.0", int(self.cfg["listen_port"])))
        except OSError:
            s.close()
            raise
        s.settimeout(0.5)
        self.sock = s

    def request_setup(self, oid: str, addr: tuple) -> bool:
        """센서당 설정 전송은 한 번에 하나, min_setup_gap_s 간격. 흉내 낸 boot_id 연타로 스레드가 쌓이지 않게 한다."""
        now = time.monotonic()
        with self.setup_lock:
            if oid in self.setup_busy or now - self.setup_at.get(oid, -1e9) < float(self.cfg["min_setup_gap_s"]):
                return False
            self.setup_busy.add(oid)
            self.setup_at[oid] = now
        threading.Thread(target=self.send_setup, args=(oid, addr), daemon=True).start()
        return True

    def send_setup(self, oid: str, addr: tuple) -> None:
        try:
            for c in SETUP_COMMANDS:
                try:
                    self.sock.sendto((c + "\n").encode(), addr)
                except OSError:
                    return
                time.sleep(0.1)
            self.log(f"{self.label(oid)} 센서 시작 명령 보냄")
        finally:
            with self.setup_lock:
                self.setup_busy.discard(oid)

    def keepalive(self) -> None:
        """설정한 센서에 START 만 다시 보낸다(이미 시작이면 펌웨어가 ack 만 함). 첫 START 유실 대비."""
        with self.tracker.lock:
            addrs = [b.addr for oid, b in self.tracker.boards.items() if oid in self.tracker.nodes]
        for addr in addrs:
            try:
                self.sock.sendto(b"START\n", addr)
            except OSError:
                pass

    def receive_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                if self.stop_event.is_set():
                    return
                continue
            h = parse_header(data)
            if not h:
                continue
            oid, boot, _ = h
            if oid not in self.tracker.nodes:  # 설정하지 않은 ID(보조 센서·흉내)는 상태도 명령도 다루지 않는다
                continue
            if self.tracker.on_datagram(oid, boot, addr, time.monotonic()):
                self.request_setup(oid, addr)
            if self.gateway is not None:
                self.forward(data)

    # --- MQTT 관측 전송 (켰을 때만) ---
    def start_gateway(self) -> None:
        """설정이 있으면 기록·발행 스레드를 시작한다. 실패해도 heartbeat 보고는 계속한다(화면에 이유만)."""
        if not mqtt_enabled(self.cfg):
            return
        m = dict(self.cfg["mqtt"])
        err = mqtt_config_error(m)
        if err:
            self.mqtt_error = err
            self.log(f"관측 전송을 켜지 않았어요: {err}")
            return
        m["username"] = mqtt_username(m)
        try:
            import gateway_publish   # J-7: MQTT 를 켰을 때만 불러온다
            import net_decode
            self.net_decode = net_decode
            self.gateway = gateway_publish.GatewayPublisher(
                m, record_dir(self.cfg), {"listen_port": int(self.cfg["listen_port"]), "nodes": list(self.tracker.nodes)},
                log=self.log)
            self.gateway.start()
        except Exception as e:  # noqa: BLE001 — 설치본에 파일이 빠졌거나 기록 폴더를 못 만든 경우
            self.gateway, self.mqtt_error = None, f"관측 전송을 시작하지 못했어요 ({e.__class__.__name__})"

    def forward(self, data: bytes) -> None:
        """데이터그램 본문 → 기록 줄 → 기록·발행 큐. 큐에 넣기만 하므로 수신 루프를 막지 않는다."""
        nd = self.net_decode
        try:
            dg = nd.parse(data)
            self.gateway.add_lines(nd.datagram_lines(dg, nd.port_name(self.cfg["listen_port"], dg.observer_id),
                                                     int(time.time() * 1000)))
        except Exception:  # noqa: BLE001 — 해석 못 한 데이터그램은 세기만 한다(내용은 출력하지 않음)
            self.decode_errors += 1

    def mqtt_status(self) -> dict | None:
        """화면용. MQTT 를 켜지 않았으면 None."""
        if self.gateway is None:
            return {"connected": False, "error": self.mqtt_error} if self.mqtt_error else None
        return {**self.gateway.snapshot(), "decode_errors": self.decode_errors}

    # --- 로그인 ---
    def set_credentials(self, service: str, name: str, code: str) -> None:
        """화면에서 다시 입력했을 때. 다음 보고 때 새로 로그인하고 고사실을 다시 고른다."""
        with self.auth_lock:
            self.cfg.update(service=service, name=name, code=code, room_id="")
            self.client = ServiceClient(service)
            self.auth_error, self.rooms, self.room_name, self.rejected = None, [], "", 0

    def choose_room(self, room_id: str) -> None:
        with self.auth_lock:
            self.cfg["room_id"] = room_id
            self.room_name = dict(self.rooms).get(room_id, "")
            self.rooms = []

    def ensure_ready(self) -> bool:
        """로그인과 고사실 선택을 마쳤으면 True. AuthError 는 화면에 보여 주고 재입력까지 멈춘다."""
        with self.auth_lock:
            if self.auth_error:
                return False
            if not self.client.token:
                try:
                    self.client.login(self.cfg["name"], self.cfg["code"])
                except AuthError as e:
                    self.auth_error = str(e)
                    return False
            if self.cfg.get("room_id") and self.room_name:
                return True
            rooms = self.client.rooms()
            ids = [r for r, _ in rooms]
            if self.cfg.get("room_id") in ids:
                self.room_name = dict(rooms)[self.cfg["room_id"]]
                return True
            if len(rooms) == 1:
                self.cfg["room_id"], self.room_name = rooms[0]
                return True
            self.cfg["room_id"] = ""
            self.rooms = rooms   # 0개면 배정 없음, 여럿이면 화면에서 고른다
            return False

    # --- 보고 ---
    def report_once(self, all_offline: bool = False) -> None:
        body = self.tracker.report(time.monotonic(), time.time(), all_offline)
        try:
            if not self.ensure_ready():
                msg = self.auth_error or ("고사실을 골라 주세요" if self.rooms else "배정된 고사실이 없어요")
                self.server = {"ok": False, "message": msg, "unknown": []}
                return
            res = self.client.call("PUT", f"/rooms/{self.cfg['room_id']}/sensor-heartbeats", body)
            self.rejected = 0
            self.server = {"ok": True, "message": "서버 연결됨", "unknown": res.get("unknown", [])}
        except Exception as e:  # noqa: BLE001 — 화면에 원인만 보여 주고 계속 시도한다
            code = getattr(e, "code", None)
            if code == 401:      # 접근 토큰 만료(개발 서버 15분) — 다음 보고 때 저장된 이름·코드로 다시 로그인
                self.client.token = None
                self.rejected += 1
                if self.rejected >= 3:
                    self.auth_error = "로그인은 되지만 서버가 보고를 받지 않아요. 운영팀에 문의해 주세요"
                msg = self.auth_error or "다시 로그인하는 중"
            elif code == 403:    # 고사실 배정이 바뀜 — 다시 고른다
                with self.auth_lock:
                    self.cfg["room_id"], self.room_name = "", ""
                msg = "이 고사실에 접근할 수 없어요. 고사실을 다시 확인하는 중"
            elif code == 400:
                msg = "서버가 보고 형식을 거부했어요"
            else:
                msg = f"서버에 연결하지 못했어요 ({code or e.__class__.__name__})"
            self.server = {"ok": False, "message": msg, "unknown": []}

    def report_loop(self) -> None:
        self.report_once()
        next_keepalive = time.monotonic() + float(self.cfg["keepalive_s"])
        while not self.stop_event.wait(float(self.cfg["report_s"])):
            if time.monotonic() >= next_keepalive:
                self.keepalive()
                next_keepalive = time.monotonic() + float(self.cfg["keepalive_s"])
            self.report_once()

    def start(self) -> None:
        self.open_socket()
        self.start_gateway()
        threading.Thread(target=self.receive_loop, daemon=True).start()
        self.report_thread = threading.Thread(target=self.report_loop, daemon=True)
        self.report_thread.start()

    def shutdown(self) -> None:
        """센서에 STOP, 서버에 모두 OFFLINE 을 알리고 닫는다.
        진행 중인 보고가 OFFLINE 뒤에 도착해 ONLINE 으로 덮지 않도록(서버는 마지막 쓰기 유지) 보고 스레드를 먼저 끝낸다.
        오래 걸릴 수 있으므로(최대 보고 시간 제한 2회) 화면은 별도 스레드에서 부른다."""
        self.stop_event.set()
        if self.report_thread:
            self.report_thread.join(timeout=8)
        with self.tracker.lock:
            addrs = [b.addr for oid, b in self.tracker.boards.items() if oid in self.tracker.nodes]
        for addr in addrs:
            try:
                self.sock.sendto(b"STOP\n", addr)
            except OSError:
                pass
        self.report_once(all_offline=True)
        if self.gateway is not None:     # 남은 줄을 기록·발행하고 status offline 을 알린 뒤 끊는다
            try:
                self.gateway.stop(timeout=3)
            except Exception:  # noqa: BLE001
                pass
        if self.sock:
            self.sock.close()

    # --- 화면용 ---
    def label(self, oid: str) -> str:
        return self.tracker.nodes.get(oid, oid)

    def snapshot(self) -> list[tuple[str, str, float | None]]:
        now = time.monotonic()
        return [(self.label(uid), *self.tracker.status(uid, now)[:2]) for uid in self.tracker.nodes]
