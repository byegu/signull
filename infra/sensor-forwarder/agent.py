"""Signull 센서 연결 프로그램의 핵심 (S15P31B104-197). 화면은 signull_sensor.pyw.

현장 노트북(Windows 모바일 핫스팟)에서 센서(node_ble NET_UPLINK)의 UDP 데이터그램을 직접 받고,
센서별 연결 상태를 판정해 서비스 서버로 1초마다 보낸다. make live·WSL·net-relay 없이 동작한다.

- 데이터그램은 머리말(observer_id·boot_id·seq)만 읽는다. BLE 관측 내용은 해석·저장·출력하지 않는다.
- 센서가 처음 보이거나 재부팅(boot_id 변경)하면 실험실 live 와 같은 설정 명령과 START 를 그 센서 주소로 보낸다.
  (센서 ID·키·Wi-Fi 는 보드에 저장된 값을 쓴다. 네트워크로 KEY·NET 명령은 보내지 않는다.)
- 상태: 마지막 수신 후 stale_s 이하 ONLINE, offline_s 이하 DELAYED, 그 밖 OFFLINE.
  기본 3 s·10 s 는 실험실 live.health 의 **실측 전 시작값**(G-28 미결정)이다.
Python 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from forward import iso, send

MAGIC = b"AG"
HEADER = struct.Struct("<2sBBIIHHB")  # magic, ver, flags, boot_id, seq, n_lines, raw_len, oid_len (실험실 net_udp.py 와 같음)
SETUP_COMMANDS = ("STOP", "FILTER ALL", "DETAIL OFF", "START")  # 실험실 live.setup_commands 중 node_ble 에 필요한 것
DEFAULTS = {
    "service": "https://k15b104.p.ssafy.io:8443",
    "token": "",
    "listen_port": 7777,
    "nodes": {"OBS-B01": "S1", "OBS-B02": "S2", "OBS-B03": "S3", "OBS-B04": "S4"},
    "stale_s": 3.0,
    "offline_s": 10.0,
    "report_s": 1.0,
}


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "Signull" / "sensor-agent.json"


def load_config(path: Path | None = None) -> dict:
    path = path or config_path()
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict, path: Path | None = None) -> None:
    """사용자 폴더(%APPDATA%)에만 저장한다. 키는 화면·로그에 출력하지 않는다."""
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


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
    last_rx: float
    started: bool = False


@dataclass
class Tracker:
    """센서별 마지막 수신 시각과 상태 판정. 여러 스레드에서 쓰므로 잠금으로 보호한다."""
    nodes: dict
    stale_s: float = 3.0
    offline_s: float = 10.0
    boards: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def on_datagram(self, oid: str, boot_id: int, addr: tuple, now: float) -> bool:
        """수신 기록. 새 센서이거나 재부팅이면 True(설정·START 를 보내야 함)."""
        with self.lock:
            b = self.boards.get(oid)
            new = b is None or b.boot_id != boot_id
            if new:
                self.boards[oid] = Board(boot_id, addr, now)
            else:
                b.addr, b.last_rx = addr, now
            return new

    def status(self, oid: str, now: float) -> tuple[str, float | None]:
        with self.lock:
            b = self.boards.get(oid)
            if b is None:
                return "OFFLINE", None
            age = now - b.last_rx
        if age <= self.stale_s:
            return "ONLINE", b.last_rx
        if age <= self.offline_s:
            return "DELAYED", b.last_rx
        return "OFFLINE", b.last_rx

    def report(self, now: float, all_offline: bool = False) -> dict:
        nodes = []
        for uid in self.nodes:
            st, last = self.status(uid, now)
            nodes.append({"nodeUid": uid, "status": "OFFLINE" if all_offline else st,
                          "lastReceivedAt": iso(last) if last is not None else None})
        return {"schemaVersion": 1, "reportedAt": iso(now), "nodes": nodes}


class Agent:
    """UDP 수신 스레드 + 서버 보고 스레드. 화면은 snapshot() 을 읽는다."""

    def __init__(self, cfg: dict, log=print):
        self.cfg = cfg
        self.log = log
        self.tracker = Tracker(dict(cfg["nodes"]), float(cfg["stale_s"]), float(cfg["offline_s"]))
        self.stop_event = threading.Event()
        self.sock: socket.socket | None = None
        self.server = {"ok": None, "message": "서버 연결 확인 중", "unknown": []}
        self.listen_error: str | None = None

    # --- 수신 ---
    def open_socket(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("0.0.0.0", int(self.cfg["listen_port"])))
        s.settimeout(0.5)
        self.sock = s

    def send_setup(self, oid: str, addr: tuple) -> None:
        for c in SETUP_COMMANDS:
            try:
                self.sock.sendto((c + "\n").encode(), addr)
            except OSError:
                return
            time.sleep(0.1)
        self.log(f"{self.label(oid)} 센서 시작 명령 보냄")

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
            if self.tracker.on_datagram(oid, boot, addr, time.time()) and oid in self.tracker.nodes:
                threading.Thread(target=self.send_setup, args=(oid, addr), daemon=True).start()

    # --- 보고 ---
    def report_once(self, all_offline: bool = False) -> None:
        body = self.tracker.report(time.time(), all_offline)
        try:
            res = send(self.cfg["service"], self.cfg["token"], body, 3.0).get("data", {})
            self.server = {"ok": True, "message": "서버 연결됨", "unknown": res.get("unknown", [])}
        except Exception as e:  # noqa: BLE001 — 화면에 원인만 보여 주고 계속 시도한다
            code = getattr(e, "code", None)
            msg = {401: "접속 키가 맞지 않아요", 400: "서버가 보고 형식을 거부했어요"}.get(code, f"서버에 연결하지 못했어요 ({code or e.__class__.__name__})")
            self.server = {"ok": False, "message": msg, "unknown": []}

    def report_loop(self) -> None:
        while not self.stop_event.wait(float(self.cfg["report_s"])):
            self.report_once()

    def start(self) -> None:
        self.open_socket()
        threading.Thread(target=self.receive_loop, daemon=True).start()
        threading.Thread(target=self.report_loop, daemon=True).start()
        self.report_once()

    def shutdown(self) -> None:
        """센서에 STOP, 서버에 모두 OFFLINE 을 알리고 닫는다."""
        self.stop_event.set()
        with self.tracker.lock:
            addrs = [b.addr for oid, b in self.tracker.boards.items() if oid in self.tracker.nodes]
        for addr in addrs:
            try:
                self.sock.sendto(b"STOP\n", addr)
            except OSError:
                pass
        self.report_once(all_offline=True)
        if self.sock:
            self.sock.close()

    # --- 화면용 ---
    def label(self, oid: str) -> str:
        return self.tracker.nodes.get(oid, oid)

    def snapshot(self) -> list[tuple[str, str, float | None]]:
        now = time.time()
        out = []
        for uid in self.tracker.nodes:
            st, last = self.tracker.status(uid, now)
            out.append((self.label(uid), st, None if last is None else now - last))
        return out
