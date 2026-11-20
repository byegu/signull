"""Signull 센서 연결 프로그램의 핵심 (S15P31B104-197). 화면은 signull_sensor.pyw.

현장 노트북(Windows 모바일 핫스팟)에서 센서(node_ble NET_UPLINK)의 UDP 데이터그램을 직접 받고,
센서별 연결 상태를 판정해 서비스 서버로 1초마다 보낸다. make live·WSL·net-relay 없이 동작한다.
서버 인증은 웹 로그인과 같은 감독관 이름·개인 접속 코드로 한다. 로그인한 감독관이 볼 수 있는 고사실의 센서만
PUT /api/v1/rooms/{roomId}/sensor-heartbeats 로 올라간다(서버 전용 키를 노트북에 두지 않는다).

- 상태 판정은 데이터그램 머리말(observer_id·boot_id·seq)만 읽는다. 관측 내용은 MQTT 관측 전송이 켜졌을 때만 해석·기록·발행하고
  화면·로그에는 출력하지 않는다.
- 센서가 처음 보이거나 재부팅(boot_id 변경)하면 실험실 live 와 같은 설정 명령과 START 를 그 센서 주소로 보낸다.
  (센서 ID·키·Wi-Fi 는 보드에 저장된 값을 쓴다. 네트워크로 KEY·NET 명령은 보내지 않는다.)
- UDP 명령은 유실될 수 있어 START 를 keepalive_s 마다 다시 보낸다. 펌웨어는 이미 시작된 상태의 START 에 ack 만 한다
  (aiglass_common.c). START 를 못 받은 센서도 hb(5 s)는 보내므로 발견은 되지만 연결됨·응답 지연을 오간다.
- 데이터그램에는 인증이 없다. 같은 핫스팟의 기기가 센서 ID 를 흉내 낼 수 있으므로 설정한 센서 ID 만 다루고,
  센서당 설정 전송은 한 번에 하나·min_setup_gap_s 간격으로 제한한다. 현장 핫스팟을 신뢰하는 전제다.
- 상태: 마지막 수신 후 stale_s 이하 ONLINE, offline_s 이하 DELAYED, 그 밖 OFFLINE.
  기본 3 s·10 s 는 실험실 live.health 의 **실측 전 시작값**(G-28 미결정)이다.
- MQTT 관측 전송(S15P31B104-110)이 켜지면 데이터그램 본문을 해석해(net_decode) 사용자 폴더의 <gw_boot_id>.jsonl 에
  기록하고 108 계약 `up`·`status` 로 발행한다(gateway_publish). 켜지기 전에는 그 모듈들을 import 하지 않는다(J-7).
- 브로커 자격 증명(S15P31B104-207): 설정 "mqtt" 의 host 가 비어 있으면(기본) **자동 발급** — 로그인·고사실 선택 뒤
  POST /api/v1/rooms/{roomId}/sensor-gateway-credentials 로 받는다. 비밀번호는 메모리에만 두고 설정 파일·로그·창에 쓰지 않는다.
  host 가 있으면 예전처럼 설정 파일 값으로 켜는 **수동 모드**(실험실·로컬용)다.
  발급 호출은 별도 스레드(CredentialKeeper)라 서버가 느리거나 실패해도 서버 보고(heartbeat)는 그대로 간다.
  발행도 별도 스레드·큐라 브로커가 없거나 느려도 마찬가지다.
- 수집 화면 복사(S15P31B104-238): 설정 "mirror_to"(예 "127.0.0.1:17777")가 있으면 받은 데이터그램을 **고치지 않고**
  같은 노트북의 수집 화면(`make live PORT=udp:17777`)으로도 보낸다(Mirror). 분석 경로(기록·발행)에 넣은 뒤 복사하므로
  분석 지연은 늘지 않는다. 수집 화면이 보내는 명령은 센서로 넘기지 않고(SYNC 만 예외) 그 SYNC 답은 분석 경로에서 뺀다.
Python 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import json
import logging
import select
import logging.handlers
import os
import re
import secrets
import socket
import struct
import threading
import time
import urllib.error
from collections import deque
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from forward import iso

MAGIC = b"AG"
HEADER = struct.Struct("<2sBBIIHHB")  # magic, ver, flags, boot_id, seq, n_lines, raw_len, oid_len (실험실 net_udp.py 와 같음)
# 받는 데이터그램 버전 — net_decode.VERSIONS 와 같아야 한다(test_agent 가 확인). 3 = 펌웨어 0.5.8-net NETDETAIL ON 상세 확장.
# 여기서 빠지면 그 버전을 보내는 센서는 머리말에서 통째로 버려져 OFFLINE rx=0 으로만 보인다(S15P31B104-239, 2026-11-20).
VERSIONS = (1, 2, 3)
# 알려진 안경 이름 패턴. 펌웨어가 Local Name 에 이 문자열(소문자, 부분 일치)이 든 광고에 "P<번호>" 만 붙이고 이름 원문은 지운다.
# x01 = X01 Ultra (실험실 EXP-010 귀속 71/71, EXP-018~021 의 live.watch.name_patterns 와 같음). 펌웨어는 최대 4개·23자.
NAME_PATTERN = re.compile(r"[0-9a-z_-]{1,23}")


def setup_commands(name_patterns: list[str] | tuple[str, ...] = ()) -> tuple[str, ...]:
    """실험실 live.setup_commands 중 node_ble 에 필요한 것. NAMEPAT 은 STOP 으로 지워지지 않아 비었을 때도 보내 이전 값을 지운다."""
    pats = [str(p).strip().lower() for p in name_patterns][:4]
    pats = [p for p in pats if NAME_PATTERN.fullmatch(p)]
    return ("STOP", "FILTER ALL", "DETAIL OFF", ("NAMEPAT " + ",".join(pats)) if pats else "NAMEPAT", "START")


DEFAULTS = {
    "service": "https://k15b104.p.ssafy.io:8443",
    "name": "",          # 감독관 이름 (웹 로그인과 같음)
    "code": "",          # 개인 접속 코드 (웹 로그인과 같음)
    "room_id": "",       # 고른 고사실. 비면 배정 고사실이 하나일 때 자동 선택
    "listen_port": 7777,
    # 받침 S1~S4 마다 BLE(OBS-B0x, C3)·와이파이(OBS-W0x, C5) 센서가 하나씩. 이 프로그램은 UDP 로 오는 BLE 센서만 받는다
    # (와이파이 센서는 BLE 게이트웨이 경유라 아직 못 받음). 표시 이름은 개발 DB 라벨과 같은 "종류+받침 번호"
    "nodes": {"OBS-B01": "B1", "OBS-B02": "B2", "OBS-B03": "B3", "OBS-B04": "B4"},
    # 로그인·고사실 선택 뒤에는 서버의 그 고사실 "사용" 센서 목록(웹 센서·구역 지정)을 이 주기로 받아 nodes 를 바꾸고 저장한다.
    # 위 nodes 는 서버에 닿기 전·서버 목록을 못 받을 때만 쓴다
    "sensor_sync_s": 10.0,
    "stale_s": 3.0,
    "offline_s": 10.0,
    "report_s": 1.0,
    "keepalive_s": 10.0,
    "min_setup_gap_s": 2.0,
    # MQTT 관측 전송 수동 모드(실험실·로컬용). host 가 비면(기본) 서버에서 자격 증명을 자동으로 받는다.
    # 수동일 때 password 는 이 설정 파일에만 두고 화면·로그에 내지 않는다. username 은 비우면 gateway_id 를 쓴다.
    # 브로커 ACL 이 `signull/+/v1/gw/%u/...`(사용자명=게이트웨이 ID)만 허용하기 때문
    "mqtt": {"host": "", "port": 8883, "tls": True, "env": "dev", "gateway_id": "", "username": "", "password": ""},
    "name_patterns": ["x01"],  # 센서에 NAMEPAT 으로 보내는 안경 이름 패턴(위 NAME_PATTERN 형식만)
    # 감독관 확인 단축키(S15P31B104-229): 창이 앞에 있을 때 숫자 키 → 그 고사실 배치의 좌석 번호로 확정 알림.
    # 같은 키를 다시 누르면 확정 취소(측정 모드), 다른 키를 누르면 그 자리로 바꿔 고정한다. 상태는 서버가 가진다.
    # 기본은 test01 제 1 고사실 받침 배치(1=A1, 2=A2, 3=B2, 4=B1). 좌석 번호는 서버가 배치에서 seatId 로 바꾼다
    "hotkey_seats": {"1": "A1", "2": "A2", "3": "B2", "4": "B1"},
    "record_dir": "",    # 관측 원본 JSONL 폴더. 비면 설정 파일 옆 records
    "device_key": "",    # 자동 발급용 노트북 식별값(16자리 소문자 hex, 비밀값 아님). 비면 처음 켤 때 만든다
    "summary_s": 60.0,   # 운영 로그 파일에 센서별 수신·서버 보고·관측 전송 요약을 남기는 주기
    # 수집 화면 복사(S15P31B104-238, 실험실 실측용). 비면 끔. "127.0.0.1:17777" 이면 받은 데이터그램을 그대로 그 포트로도 보낸다
    # (WSL mirrored 모드면 WSL 의 make live PORT=udp:17777 이 받는다). 관측을 망 밖으로 보내지 않게 루프백 주소만 받는다
    "mirror_to": "",
}
SETUP_COMMANDS = setup_commands(DEFAULTS["name_patterns"])  # 기본 설정의 명령(시험·문서용)
MQTT_ENVS = ("local", "dev", "prod")
GATEWAY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
DEVICE_KEY = re.compile(r"[0-9a-f]{16}")


def config_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "Signull" / "sensor-agent.json"


def log_dir() -> Path:
    """운영 로그 폴더(%APPDATA%\\Signull\\logs). 설정 파일과 같은 사용자 폴더."""
    return config_path().parent / "logs"


def file_logger(folder: Path | None = None, max_bytes: int = 5 * 1024 * 1024, backups: int = 10):
    """운영 로그 파일에 한 줄씩 남기는 log 함수를 돌려준다(sensor-agent.log, 5 MiB × 10개 회전).

    남기는 것: 시작·종료, 로그인·고사실, 센서 상태 전이·재부팅, 서버 보고 상태 전이, 관측 전송 연결 전이, 주기 요약.
    남기지 않는 것: 접속 코드·토큰·브로커 비밀번호, BLE 관측 내용(관측 원본은 records 의 JSONL 에만).
    """
    folder = folder or log_dir()
    folder.mkdir(parents=True, exist_ok=True)
    lg = logging.getLogger("signull.sensor")
    path = folder / "sensor-agent.log"
    if not any(getattr(h, "baseFilename", None) == str(path) for h in lg.handlers):
        h = logging.handlers.RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        lg.addHandler(h)
    lg.setLevel(logging.INFO)
    lg.propagate = False

    def log(msg) -> None:
        text = str(msg)
        lg.log(logging.WARNING if text.startswith(("[경고]", "[오류]")) else logging.INFO, text)
    log.path = path
    return log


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


def mqtt_manual(cfg: dict) -> bool:
    """설정 파일에 브로커 주소가 있으면 수동 모드(실험실·로컬). 없으면 서버 자동 발급."""
    m = cfg.get("mqtt") or {}
    return bool(str(m.get("host", "")).strip())


def ensure_device_key(cfg: dict, path: Path | None = None) -> str:
    """자동 발급용 노트북 식별값. 처음 한 번 만들어 설정 파일 최상위 device_key 에 저장한다(비밀값 아님)."""
    key = str(cfg.get("device_key") or "")
    if not DEVICE_KEY.fullmatch(key):
        key = cfg["device_key"] = secrets.token_hex(8)
        try:
            save_config(cfg, path)
        except OSError:   # 저장 못 해도 이번 실행은 이 값으로(다음 실행 때 새 게이트웨이 ID 가 될 수 있다)
            pass
    return key


def parse_instant(v) -> float:
    """서버 시각(ISO-8601 UTC 'Z', 소수 초 9자리까지, 또는 epoch 초) → epoch 초. Python 3.10 도 읽게 고친다."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip()
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError("시간대 없는 시각")
    return t.timestamp()


def refresh_delay(life_s: float, min_gap_s: float = 30.0) -> float:
    """남은 수명 life_s 인 자격 증명을 다시 받을 때까지 기다릴 초. 만료 max(60 s, 수명 10%) 전, 최소 min_gap_s."""
    return max(min_gap_s, life_s - max(60.0, life_s * 0.1))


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
    if ver not in VERSIONS or len(data) < HEADER.size + oid_len or oid_len == 0:
        return None
    oid = data[HEADER.size:HEADER.size + oid_len].decode("ascii", "replace")
    return oid, boot_id, seq


MIRROR_HOSTS = ("127.0.0.1", "localhost")


def mirror_target(value) -> tuple[str, int] | None:
    """설정 mirror_to → (주소, 포트). 비면 None. 루프백(127.0.0.1·localhost)이 아니거나 형식이 틀리면 ValueError."""
    v = str(value or "").strip()
    if not v:
        return None
    host, sep, port = v.rpartition(":")
    if not sep or host not in MIRROR_HOSTS or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"mirror_to 는 127.0.0.1:<포트> 형식(루프백만): {v!r}")
    return ("127.0.0.1", int(port))


class Mirror:
    """받은 데이터그램을 수집 화면(실험실 make live PORT=udp:<포트>)으로 그대로 복사한다 (S15P31B104-238).

    - 센서(observer_id)마다 소켓 하나를 두어(실험실 win_relay 와 같은 방식) 수집 화면이 그 소켓으로 보낸 명령이 어느 센서
      것인지 안다. 수집 화면은 센서마다 설정 명령(STOP·FILTER·START …)을 보내지만 센서 설정은 이 프로그램이 맡으므로
      **SYNC 만** 그 센서로 넘기고 나머지는 세기만 한다(dropped_cmds).
    - SYNC 답(sync 줄, t_ref_ms = 수집 화면 시계)은 데이터그램 안에 섞여 오므로 분석 경로에 넣기 전에 뺀다(filter).
      복사본은 원본 그대로라 수집 화면은 자기 SYNC 답을 받아 시각을 맞춘다. 분석 경로가 받는 줄은 복사를 켜기 전과 같다.
    - 보내기는 막지 않는 소켓 send 한 번이다. 수집 화면이 없으면(Windows 는 ICMP 로 연결 재설정) 실패만 센다.
    - WSL2 mirrored 모드의 루프백은 1472 B(IP 조각 없는 UDP 최대)보다 큰 데이터그램을 버리는 것을 봤다(2026-11-20, 이 저장소
      WSL 에서 1473 B 부터 수신 0). 펌웨어 데이터그램은 1400 B 이하(net_uplink.c DG_MAX)라 해당 없지만, 넘는 것은 oversize 로 센다.
    """

    SYNC_KEEP = 64   # 센서마다 기억하는 최근 SYNC 기준 시각 수(sync_s 5 s 면 5분 남짓)
    LOOPBACK_SAFE = 1472

    def __init__(self, target: tuple[str, int], send_to_board, log=print):
        self.target = target
        self.send_to_board = send_to_board     # (observer_id, bytes) → None
        self.log = log
        self.lock = threading.Lock()
        self.socks: dict[str, socket.socket] = {}
        self.owner: dict[socket.socket, str] = {}
        self.refs: dict[str, deque] = {}
        self.sent = self.send_errors = self.sync_cmds = self.dropped_cmds = self.sync_filtered = self.oversize = 0
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._back_loop, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def copy(self, oid: str, data: bytes) -> None:
        """수신 스레드에서만 부른다."""
        s = self.socks.get(oid)
        if s is None:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setblocking(False)
            try:
                s.connect(self.target)
            except OSError:
                s.close()
                self.send_errors += 1
                return
            with self.lock:
                self.socks[oid], self.owner[s] = s, oid
        if len(data) > self.LOOPBACK_SAFE:
            self.oversize += 1
        try:
            s.send(data)
            self.sent += 1
        except OSError:   # 수집 화면이 아직 없음(연결 거부·재설정) 또는 버퍼 가득
            self.send_errors += 1

    def _back_loop(self) -> None:
        while not self.stop_event.is_set():
            with self.lock:
                socks = list(self.owner)
            if not socks:
                self.stop_event.wait(0.2)
                continue
            try:
                ready, _, _ = select.select(socks, [], [], 0.5)
            except (OSError, ValueError):   # 닫는 중
                self.stop_event.wait(0.1)
                continue
            for s in ready:
                try:
                    data = s.recv(65535)
                except OSError:   # Windows: 수집 화면이 꺼져 있을 때의 연결 재설정
                    continue
                oid = self.owner.get(s)
                if oid is None:
                    continue
                for ln in data.decode("ascii", "replace").splitlines():
                    self.on_command(oid, ln.strip())

    def on_command(self, oid: str, cmd: str) -> None:
        if not cmd:
            return
        parts = cmd.split()
        if parts[0].upper() == "SYNC" and len(parts) >= 2 and parts[1].isdigit():
            with self.lock:
                self.refs.setdefault(oid, deque(maxlen=self.SYNC_KEEP)).append(int(parts[1]))
            self.sync_cmds += 1
            self.send_to_board(oid, (cmd + "\n").encode("ascii", "replace"))
        else:
            self.dropped_cmds += 1

    def filter(self, oid: str, messages: list) -> list:
        """분석 경로에 넣을 메시지 목록. 수집 화면이 보낸 SYNC 의 답(같은 센서·같은 t_ref_ms)만 뺀다."""
        with self.lock:
            refs = self.refs.get(oid)
            if not refs:
                return messages
            refs = set(refs)
        out = []
        for m in messages:
            if isinstance(m, dict) and m.get("type") == "sync" and m.get("t_ref_ms") in refs:
                self.sync_filtered += 1
                continue
            out.append(m)
        return out

    def stats(self) -> dict:
        return {"target": f"{self.target[0]}:{self.target[1]}", "sensors": len(self.socks), "sent": self.sent,
                "send_errors": self.send_errors, "sync_cmds": self.sync_cmds, "dropped_cmds": self.dropped_cmds,
                "sync_filtered": self.sync_filtered, "oversize": self.oversize}

    def close(self) -> None:
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=2)
        with self.lock:
            for s in self.owner:
                s.close()
            self.socks.clear()
            self.owner.clear()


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

    def set_nodes(self, nodes: dict) -> bool:
        """센서 목록(장치 ID → 표시 이름)을 통째로 바꾼다. 바뀌었으면 True.
        dict 를 고치지 않고 새 dict 로 갈아 끼워, 다른 스레드가 이전 목록을 돌고 있어도 깨지지 않게 한다."""
        with self.lock:
            if nodes == self.nodes:
                return False
            self.nodes = dict(nodes)
            return True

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

    def call(self, method: str, path: str, body: dict | None = None, auth: bool = True, token: str | None = None) -> dict:
        """token 을 주면 그 토큰으로 부른다(다른 스레드가 재로그인해 바뀐 토큰과 401 을 구분하려고)."""
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        token = token or self.token
        if auth and token:
            headers["Authorization"] = f"Bearer {token}"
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

    def room_sensors(self, room_id: str) -> dict:
        """고사실의 "사용" 센서 {장치 ID: 라벨}. 웹 센서 연결 화면과 같은 기준(placement.enabled 가 false 인 센서는 뺌)."""
        out, cursor = {}, None
        for _ in range(20):   # 100개씩, 고사실 센서는 많지 않다. 서버가 커서를 잘못 줘도 끝나게 상한을 둔다
            q = f"/sensors?roomId={urllib.parse.quote(str(room_id))}&limit=100"
            if cursor:
                q += f"&cursor={urllib.parse.quote(str(cursor))}"
            page = self.call("GET", q)
            for s in page.get("items") or []:
                uid, placement = s.get("nodeUid"), s.get("placement") or {}
                if isinstance(uid, str) and uid and placement.get("enabled") is not False:
                    out[uid] = str(s.get("label") or uid)
            cursor = page.get("nextCursor")
            if not cursor:
                return out
        raise ValueError("센서 목록 페이지가 너무 많아요")

    def manual_detection(self, room_id: str, seat_label: str, token: str | None = None) -> dict:
        """감독관이 실물을 확인한 자리의 확정을 켜고 끈다(S15P31B104-229). 서버가 확정(CONFIRMED)·바꿈(SWITCHED)·취소(CANCELLED)로 답한다.
        누를 때마다 상태가 바뀌므로 자동 재시도는 401(처리 전 거절)일 때만 한다."""
        q = urllib.parse.quote
        return self.call("POST", f"/rooms/{q(str(room_id), safe='')}/manual-detections/{q(seat_label, safe='')}", token=token)

    def manual_state(self, room_id: str) -> dict:
        """고사실 진행 중 세션의 확정 상태 {sessionId, roomId, activeSeatLabel}. 진행 중 세션이 없으면 409."""
        return self.call("GET", f"/rooms/{urllib.parse.quote(str(room_id), safe='')}/manual-detections")

    def gateway_credentials(self, room_id: str, device_key: str, token: str) -> dict:
        """MQTT 자격 증명 발급(S15P31B104-207). 응답에 비밀번호가 있으므로 결과를 출력하지 않는다."""
        return self.call("POST", f"/rooms/{room_id}/sensor-gateway-credentials", {"deviceKey": device_key}, token=token)


FORBIDDEN_LINE = "관측 전송: 권한이 없거나 서버 준비 중이에요"


def credential_from(data: dict) -> dict:
    """발급 응답 → 발행기 설정. 형식이 틀리면 ValueError(메시지에 값을 넣지 않는다)."""
    gid = str(data.get("gatewayId") or "")
    port, tls = data.get("port"), data.get("tls")
    if not (GATEWAY_ID.fullmatch(gid) and data.get("username") == gid and str(data.get("host") or "").strip()
            and isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535 and isinstance(tls, bool)
            and data.get("env") in MQTT_ENVS and isinstance(data.get("password"), str) and data["password"]):
        raise ValueError("발급 응답 형식이 맞지 않음")
    return {"host": str(data["host"]).strip(), "port": port, "tls": tls, "env": data["env"], "gateway_id": gid,
            "username": gid, "password": data["password"], "expires": parse_instant(data.get("expiresAt"))}


class CredentialKeeper:
    """자동 발급 모드에서 MQTT 자격 증명을 받고 갱신한다(별도 스레드, S15P31B104-207 계약 §4).

    - 로그인·고사실 선택이 끝나면(보고 스레드가 한다) 발급을 부른다. 로그인 정보·고사실이 바뀌면 바로 다시 부른다.
    - 200: 발행기를 시작하거나(처음·gatewayId·env 가 바뀜 → 새 gw_boot_id) 자격 증명만 바꾼다(같은 gw_boot_id·기록 파일).
      만료 max(60 s, 수명 10%) 전에 다시 부른다.
    - 404·503·연결 실패·형식 오류: "서버 준비 중", retry_s(5분)마다. 이미 받은 자격 증명이 있으면 그대로 쓴다.
    - 401: 토큰을 비워 보고 스레드의 재로그인을 기다린 뒤 다시. 새 토큰에서도 401 이면 retry_s 뒤.
    - 403: "권한이 없거나 서버 준비 중" 으로 표시만 달리하고 404·503 과 같이 retry_s 마다 다시 부른다.
      서버에 이 API 가 배포되기 전에는 미등록 경로라 403 이 오고, 없는 고사실도 403 이라 권한 없음과 구분할 수 없다.
    - 브로커 인증 거부(on_auth_refused): 마지막 요청에서 min_gap_s(30 s) 지나면 바로 다시. 서버 준비 중일 때는 retry_s 를 따른다.
    비밀번호는 발행기 메모리에만 있고 agent.cfg·설정 파일·로그·상태 문구에 들어가지 않는다.
    보고 스레드와는 auth_lock 을 잠깐(값 읽기·토큰 비우기)만 같이 쓴다. 네트워크 호출 중에는 잠그지 않는다.
    """

    def __init__(self, agent: "Agent", retry_s: float = 300.0, min_gap_s: float = 30.0, tick_s: float = 1.0):
        self.agent = agent
        self.retry_s, self.min_gap_s, self.tick_s = retry_s, min_gap_s, tick_s
        self.wake = threading.Event()
        self.state, self.reason = "wait", None   # wait·on·preparing·forbidden(403, 재시도는 preparing 과 같음)
        self.gateway_id: str | None = None
        self.calls = 0
        self._key = None                # (ServiceClient, room_id) — 바뀌면 로그인·고사실이 바뀐 것
        self._next = 0.0                # 다음 정기 요청(monotonic)
        self._last = -1e9               # 마지막 요청 시각
        self._failing = False           # 서버 준비 중이면 인증 거부가 와도 retry_s 를 따른다
        self._refused = False
        self._unauthorized = 0
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="gw-credential", daemon=True)
        self.thread.start()

    def on_auth_refused(self) -> None:
        """발행 스레드에서 부른다 — 표시만 하고 바로 돌아간다."""
        self._refused = True
        self.wake.set()

    def _loop(self) -> None:
        stop = self.agent.stop_event
        while not stop.is_set():
            try:
                self.step()
            except Exception as e:  # noqa: BLE001 — 이 스레드는 멈추지 않는다(보고와 무관)
                self._set("preparing", f"{e.__class__.__name__}")
                self._next = time.monotonic() + self.retry_s
            self.wake.wait(self.tick_s)
            self.wake.clear()

    def step(self) -> None:
        a = self.agent
        with a.auth_lock:
            client, token = a.client, a.client.token
            room = a.cfg.get("room_id") if a.room_name else ""
        if not token or not room:
            return
        now = time.monotonic()
        key = self._key
        if key is None or key[0] is not client or key[1] != room:
            self._key, self._unauthorized = (client, room), 0
        elif not ((self._refused and not self._failing and now - self._last >= self.min_gap_s) or now >= self._next):
            return
        self.request(client, room, token)

    def request(self, client: ServiceClient, room: str, token: str) -> None:
        a = self.agent
        self._last, self._refused = time.monotonic(), False
        self.calls += 1
        try:
            cred = credential_from(client.gateway_credentials(room, a.device_key, token))
        except urllib.error.HTTPError as e:
            if e.code == 401 and self._unauthorized == 0:
                self._unauthorized = 1
                with a.auth_lock:   # 보고 스레드가 이미 새 토큰을 받았으면 지우지 않는다
                    if a.client is client and client.token == token:
                        client.token = None
                self._next = 0.0    # 새 토큰이 생기면 바로 다시
                return
            self._unavailable(f"HTTP {e.code}", "forbidden" if e.code == 403 else "preparing")
            return
        except (urllib.error.URLError, OSError, ValueError) as e:
            self._unavailable(e.__class__.__name__)
            return
        self._unauthorized, self._failing = 0, False
        expires = cred.pop("expires")
        a.apply_credentials(cred, self)
        self.gateway_id = cred["gateway_id"]
        self._set("on", None)
        self._next = time.monotonic() + refresh_delay(expires - time.time(), self.min_gap_s)

    def _unavailable(self, why: str, state: str = "preparing") -> None:
        self._failing, self._unauthorized = True, 0
        self._next = time.monotonic() + self.retry_s
        if self.state != "on":
            self._set(state, why)
        else:   # 이미 받은 자격 증명으로 계속 보낸다(만료되면 브로커가 거부)
            self.agent.log(f"[경고] 관측 전송 자격 증명 갱신 실패({why}), {self.retry_s:.0f}초 뒤 다시")

    def _set(self, state: str, reason: str | None) -> None:
        if state != self.state:
            self.agent.log("[관측] " + {"on": "관측 전송 자격 증명 받음", "preparing": "관측 전송: 서버 준비 중",
                            "forbidden": FORBIDDEN_LINE, "wait": "관측 전송: 로그인 확인 중"}[state]
                           + (f" ({reason})" if reason else ""))
        self.state, self.reason = state, reason


class Agent:
    """UDP 수신 스레드 + 서버 보고 스레드. 화면은 snapshot() 을 읽는다."""

    def __init__(self, cfg: dict, log=print, config_file: Path | None = None):
        self.cfg = cfg
        self.config_file = config_file   # device_key 저장 위치. None 이면 config_path()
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
        self.synced_room = ""      # 센서 목록을 받아 온 고사실. 고사실이 바뀌면 바로 다시 받는다
        self.next_sync = 0.0       # monotonic
        self.setup_lock = threading.Lock()
        self.setup_busy: set[str] = set()
        self.setup_at: dict[str, float] = {}
        self.gateway = None          # MQTT 를 켰을 때만 gateway_publish.GatewayPublisher
        self.net_decode = None
        self.mqtt_error: str | None = None
        self.decode_errors = 0
        self.gateway_lock = threading.Lock()   # 발행기 교체(자격 증명 스레드)와 종료가 겹치지 않게
        self.device_key = ""
        self.keeper: CredentialKeeper | None = None if mqtt_manual(cfg) else CredentialKeeper(self)
        # 운영 로그용(화면과 무관). 누적값만 올리고 요약은 직전 값과의 차이로 계산해 스레드 간 초기화 경쟁을 피한다
        self.rx_total: dict[str, int] = {}
        self.report_ok = self.report_fail = 0
        self._seen: dict = {"states": {}, "server": None, "mqtt": None, "room": None}
        self._summary_prev: dict = {"rx": {}, "ok": 0, "fail": 0, "published": 0, "mono": time.monotonic()}
        self._next_summary = time.monotonic() + float(cfg.get("summary_s") or 60.0)
        # 감독관 확인 단축키. 화면은 manual 을 읽는다. 보내는 중에는 다음 키를 받지 않는다(연타·키 반복)
        # active: 서버가 확정 중이라고 알려 준 자리. known: 서버 상태를 한 번이라도 받았는지(창을 다시 열면 서버에 확정이 남아 있을 수 있다)
        self.manual: dict = {"ok": None, "message": "", "active": None, "known": False}
        self.next_manual_sync = 0.0   # monotonic. 서버 확정 상태를 sensor_sync_s 마다 다시 읽는다
        self.manual_lock = threading.Lock()
        self.manual_busy = False
        self.mirror: Mirror | None = None   # 수집 화면 복사(mirror_to 설정 때만)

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
            for c in setup_commands(self.cfg.get("name_patterns") or ()):
                try:
                    self.sock.sendto((c + "\n").encode(), addr)
                except OSError:
                    return
                time.sleep(0.1)
            self.log(f"[센서] {self.label(oid)}({oid}) 설정·START 명령 보냄")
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
            self.rx_total[oid] = self.rx_total.get(oid, 0) + 1
            prev = self.tracker.boards.get(oid)
            if self.tracker.on_datagram(oid, boot, addr, time.monotonic()):
                what = "처음 수신" if prev is None else f"재부팅(boot {prev.boot_id}→{boot})"
                self.log(f"[센서] {self.label(oid)}({oid}) {what} · {addr[0]}:{addr[1]}")
                self.request_setup(oid, addr)
            gw = self.gateway
            if gw is not None:
                self.forward(data, gw)
            mirror = self.mirror
            if mirror is not None:   # 분석 경로(기록·발행 큐)에 넣은 뒤 복사 — 분석 지연에 끼지 않는다
                mirror.copy(oid, data)

    def start_mirror(self) -> None:
        """설정 mirror_to 가 있으면 수집 화면 복사를 켠다. 잘못된 값이면 끄고 이유만 남긴다(나머지 동작은 그대로)."""
        try:
            target = mirror_target(self.cfg.get("mirror_to"))
        except ValueError as e:
            self.log(f"[경고] 수집 화면 복사를 켜지 않았어요: {e}")
            return
        if target is None:
            return
        self.mirror = Mirror(target, self.send_to_board, log=self.log)
        self.mirror.start()

    def send_to_board(self, oid: str, data: bytes) -> None:
        """수집 화면이 보낸 SYNC 를 그 센서의 최근 주소로."""
        with self.tracker.lock:
            b = self.tracker.boards.get(oid)
            addr = b.addr if b else None
        if addr is not None and self.sock is not None:
            try:
                self.sock.sendto(data, addr)
            except OSError:
                pass

    # --- MQTT 관측 전송 (켰을 때만) ---
    def start_gateway(self) -> None:
        """수동 모드(설정 파일에 브로커 주소)면 기록·발행 스레드를 시작한다. 실패해도 heartbeat 보고는 계속한다(화면에 이유만).
        자동 발급 모드는 CredentialKeeper 가 자격 증명을 받은 뒤 apply_credentials 로 시작한다."""
        if not mqtt_manual(self.cfg):
            return
        m = dict(self.cfg["mqtt"])
        err = mqtt_config_error(m)
        if err:
            self.mqtt_error = err
            self.log(f"[경고] 관측 전송을 켜지 않았어요: {err}")
            return
        m["username"] = mqtt_username(m)
        try:
            self.gateway = self.new_publisher(m)
            self.gateway.start()
            self.log(f"[관측] 관측 전송 시작(수동): {m['gateway_id']} gw_boot_id={self.gateway.gw_boot_id} "
                     f"env={m['env']} 브로커={m['host']}:{m.get('port')} 기록={self.gateway.recorder.path}")
        except Exception as e:  # noqa: BLE001 — 설치본에 파일이 빠졌거나 기록 폴더를 못 만든 경우
            self.gateway, self.mqtt_error = None, f"관측 전송을 시작하지 못했어요 ({e.__class__.__name__})"
            self.log(f"[오류] {self.mqtt_error}")

    def new_publisher(self, m: dict, on_auth_refused=None):
        import gateway_publish   # J-7: MQTT 를 켤 때만 불러온다
        import net_decode
        self.net_decode = net_decode
        return gateway_publish.GatewayPublisher(
            m, record_dir(self.cfg), {"listen_port": int(self.cfg["listen_port"]), "nodes": list(self.tracker.nodes)},
            log=self.log, on_auth_refused=on_auth_refused)

    def apply_credentials(self, cred: dict, keeper: CredentialKeeper) -> None:
        """자동 발급 결과 적용(자격 증명 스레드). 같은 게이트웨이·환경이면 자격 증명만 바꾸고(같은 gw_boot_id·기록 파일),
        처음이거나 gatewayId·env 가 바뀌었으면 새 발행기를 먼저 띄워 바꿔 끼운 뒤 이전 것을 멈춘다(그 사이 줄을 잃지 않게)."""
        with self.gateway_lock:
            if self.stop_event.is_set():
                return
            old = self.gateway
            if old is not None and old.gateway_id == cred["gateway_id"] and old.env == cred["env"]:
                old.update_credentials(cred)
                return
            try:
                new = self.new_publisher(cred, on_auth_refused=keeper.on_auth_refused)
                new.start()
            except Exception as e:  # noqa: BLE001
                self.mqtt_error = f"관측 전송을 시작하지 못했어요 ({e.__class__.__name__})"
                self.log(f"[오류] {self.mqtt_error}")
                return
            self.gateway, self.mqtt_error = new, None
            self.log(f"[관측] 관측 전송 시작: {cred['gateway_id']} gw_boot_id={new.gw_boot_id} "
                     f"env={cred['env']} 기록={new.recorder.path}")
        if old is not None:
            old.stop(timeout=3)

    def forward(self, data: bytes, gw=None) -> None:
        """데이터그램 본문 → 기록 줄 → 기록·발행 큐. 큐에 넣기만 하므로 수신 루프를 막지 않는다."""
        nd, gw = self.net_decode, gw or self.gateway
        try:
            dg = nd.parse(data)
            if self.mirror is not None:
                dg.messages = self.mirror.filter(dg.observer_id, dg.messages)
            gw.add_lines(nd.datagram_lines(dg, nd.port_name(self.cfg["listen_port"], dg.observer_id),
                                           int(time.time() * 1000)))
        except Exception:  # noqa: BLE001 — 해석 못 한 데이터그램은 세기만 한다(내용은 출력하지 않음)
            self.decode_errors += 1

    def mqtt_status(self) -> dict | None:
        """화면용. MQTT 를 켜지 않았으면 None. 비밀번호는 들어가지 않는다."""
        gw = self.gateway
        if gw is None:
            return {"connected": False, "error": self.mqtt_error} if self.mqtt_error else None
        return {**gw.snapshot(), "gateway_id": gw.gateway_id, "decode_errors": self.decode_errors}

    def mqtt_line(self) -> tuple[bool | None, str]:
        """창의 관측 전송 상태 한 줄 (켜짐이면 True, 문제면 False, 기다리는 중이면 None)."""
        st, k = self.mqtt_status(), self.keeper
        if st is not None and "gateway_id" in st:
            if st["connected"]:
                return True, f"관측 전송 켜짐 · {st['gateway_id']}"
            return False, f"관측 전송 꺼짐 · {st['gateway_id']}: {st.get('error') or '연결 중'}"
        if st is not None:
            return False, f"관측 전송 꺼짐: {st['error']}"
        if k is None:
            return None, ""
        if k.state == "forbidden":
            return False, FORBIDDEN_LINE
        if k.state == "preparing":
            return None, "관측 전송: 서버 준비 중"
        return None, "관측 전송 꺼짐: 로그인·고사실 확인 중"

    # --- 로그인 ---
    def set_credentials(self, service: str, name: str, code: str) -> None:
        """화면에서 다시 입력했을 때. 다음 보고 때 새로 로그인하고 고사실을 다시 고른다.
        새 ServiceClient 라 자격 증명 스레드도 다시 발급받는다(다른 감독관이면 새 gatewayId)."""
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
                    self.log(f"[경고] 로그인 실패: {e}")
                    return False
                self.log("[서버] 감독관 로그인 성공(토큰 받음)")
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

    # --- 감독관 확인 단축키 (S15P31B104-229) ---
    def hotkey_seats(self) -> dict[str, str]:
        """설정의 {키: 좌석 번호}. 형식이 틀린 항목은 뺀다."""
        raw = self.cfg.get("hotkey_seats")
        if not isinstance(raw, dict):
            return {}
        return {str(k): v.strip() for k, v in raw.items()
                if isinstance(v, str) and 0 < len(v.strip()) <= 20 and len(str(k)) == 1}

    def confirm_seat(self, key: str, background: bool = True) -> bool:
        """단축키 하나를 처리한다. 매핑이 없으면 False. 보내기는 별도 스레드라 화면을 멈추지 않는다."""
        seat = self.hotkey_seats().get(key)
        if not seat:
            return False
        with self.manual_lock:
            if self.manual_busy:
                return True
            self.manual_busy = True
        self.manual = {**self.manual, "ok": None, "message": f"{seat} 키를 서버에 보내는 중…"}
        if background:
            threading.Thread(target=self._confirm, args=(seat,), name="manual-confirm", daemon=True).start()
        else:
            self._confirm(seat)
        return True

    def _confirm(self, seat: str) -> None:
        try:
            self.manual = self._send_confirm(seat)
        finally:
            with self.manual_lock:
                self.manual_busy = False

    def _send_confirm(self, seat: str) -> dict:
        for attempt in (1, 2):   # 토큰 만료(401)면 저장된 이름·코드로 한 번 다시 로그인해 보낸다
            try:
                if not self.ensure_ready():
                    return {**self.manual, "ok": False, "message": f"{seat} 처리 못 함 · " + (self.auth_error or "로그인·고사실 선택을 먼저 마쳐 주세요")}
                room = self.cfg.get("room_id") or ""
                res = self.client.manual_detection(room, seat)
            except urllib.error.HTTPError as e:
                code = e.code
                e.close()
                if code == 401 and attempt == 1:
                    self.client.token = None
                    continue
                why = {401: "로그인이 만료됐어요", 403: "이 고사실에 알림을 보낼 권한이 없어요",
                       404: f"고사실 배치에 {seat} 자리가 없어요", 409: "진행 중인 시험(세션)이 없어요"}.get(code, f"서버 오류 ({code})")
                self.log(f"[경고] [확정] {seat} 실패 HTTP {code}")
                return {**self.manual, "ok": False, "message": f"{seat} 처리 못 함 · {why}"}
            except Exception as e:  # noqa: BLE001 — 네트워크 오류: 화면에 알리고 감독관이 다시 누른다
                self.log(f"[경고] [확정] {seat} 실패 {e.__class__.__name__}")
                # 응답을 못 받았으면 서버가 처리했을 수도 있다. 다시 누르기 전에 웹 화면에서 확인하게 한다
                return {**self.manual, "ok": False, "message": f"{seat} 결과를 받지 못했어요 · 웹 화면에서 확정 여부를 확인하고 누르세요"}
            outcome, label, prev = res.get("outcome"), res.get("seatLabel") or seat, res.get("previousSeatLabel")
            active = res.get("activeSeatLabel")
            self.log(f"[확정] {label} outcome={outcome} active={active} previous={prev} eventId={res.get('eventId')} "
                     f"sessionId={res.get('sessionId')} roomId={res.get('roomId')} seatId={res.get('seatId')}")
            at = time.strftime("%H:%M:%S")
            if outcome == "CANCELLED":
                return {"ok": True, "known": True, "active": None, "message": f"{label} 확정 취소 · 측정 모드로 돌아감 · {at}"}
            if outcome == "SWITCHED":
                return {"ok": True, "known": True, "active": active, "message": f"{prev} → {label} 자리로 바꿔 확정 · 알림 보냄 · {at}"}
            return {"ok": True, "known": True, "active": active, "message": f"{label} 자리 확정 · 알림 보냄 · {at}"}
        return {**self.manual, "ok": False, "message": f"{seat} 처리 못 함 · 로그인이 만료됐어요"}

    def sync_manual(self, force: bool = False) -> None:
        """서버의 확정 상태를 읽어 화면에 맞춘다(창을 다시 열었거나 다른 노트북에서 바꾼 경우). 키를 보내는 중이면 건너뛴다."""
        room = self.cfg.get("room_id") or ""
        if not room or self.manual_busy or (not force and time.monotonic() < self.next_manual_sync):
            return
        self.next_manual_sync = time.monotonic() + float(self.cfg.get("sensor_sync_s", 10.0))
        try:
            res = self.client.manual_state(room)
        except urllib.error.HTTPError as e:
            code = e.code
            e.close()
            if code == 409:   # 진행 중인 시험이 없으면 확정도 없다
                self._set_manual_state(None, known=True)
            return
        except Exception:  # noqa: BLE001 — 다음 주기에 다시
            return
        self._set_manual_state(res.get("activeSeatLabel"), known=True)

    def _set_manual_state(self, active, known: bool) -> None:
        with self.manual_lock:
            if self.manual_busy:   # 그사이 키를 눌렀으면 그 응답이 더 새롭다
                return
            if self.manual.get("known") and self.manual.get("active") != active:
                self.log(f"[확정] 서버 상태 반영: {self.manual.get('active') or '측정 모드'} → {active or '측정 모드'}")
            self.manual = {**self.manual, "active": active, "known": known}

    # --- 센서 목록 ---
    def sync_nodes(self) -> None:
        """서버의 고사실 "사용" 센서 목록을 따른다(웹에서 센서를 더하거나 빼면 다음 주기에 반영).
        못 받으면 지금 목록을 그대로 쓴다(보고 실패 처리는 report_once 가 한다). 바뀌면 설정 파일에도 남겨
        다음 실행 때 서버에 닿기 전부터 같은 목록으로 받는다."""
        room = self.cfg.get("room_id") or ""
        if not room or (room == self.synced_room and time.monotonic() < self.next_sync):
            return
        self.next_sync = time.monotonic() + float(self.cfg.get("sensor_sync_s", 10.0))
        try:
            nodes = self.client.room_sensors(room)
        except urllib.error.HTTPError as e:   # 401·404 등: 다음 주기에 다시. 응답 연결은 바로 닫는다
            e.close()
            return
        except Exception:  # noqa: BLE001 — 네트워크·형식 오류: 다음 주기에 다시
            return
        self.synced_room = room
        if self.tracker.set_nodes(nodes):
            self.cfg["nodes"] = dict(nodes)
            self.log(f"[서버] 센서 목록 갱신: {', '.join(nodes.values()) or '없음'}")
            try:
                save_config(self.cfg, self.config_file)
            except OSError:
                pass

    # --- 보고 ---
    def report_once(self, all_offline: bool = False) -> None:
        try:
            if not self.ensure_ready():
                msg = self.auth_error or ("고사실을 골라 주세요" if self.rooms else "배정된 고사실이 없어요")
                self.server = {"ok": False, "message": msg, "unknown": []}
                return
            if not all_offline:
                self.sync_nodes()
                self.sync_manual()
            body = self.tracker.report(time.monotonic(), time.time(), all_offline)
            if not body["nodes"]:   # 서버가 빈 목록을 거절(400)하므로 보내지 않는다
                self.server = {"ok": True, "message": "서버 연결됨 · 이 고사실에 사용하는 센서가 없어요", "unknown": []}
                return
            res = self.client.call("PUT", f"/rooms/{self.cfg['room_id']}/sensor-heartbeats", body)
            self.rejected = 0
            self.report_ok += 1
            self.server = {"ok": True, "message": "서버 연결됨", "unknown": res.get("unknown", [])}
        except Exception as e:  # noqa: BLE001 — 화면에 원인만 보여 주고 계속 시도한다
            code = getattr(e, "code", None)
            self.report_fail += 1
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
        self.watch()
        next_keepalive = time.monotonic() + float(self.cfg["keepalive_s"])
        while not self.stop_event.wait(float(self.cfg["report_s"])):
            if time.monotonic() >= next_keepalive:
                self.keepalive()
                next_keepalive = time.monotonic() + float(self.cfg["keepalive_s"])
            self.report_once()
            self.watch()

    # --- 운영 로그 ---
    def watch(self) -> None:
        """보고 주기마다 바뀐 것만 로그에 남기고 summary_s 마다 요약을 남긴다. 로그 실패가 보고를 막지 않게 한다."""
        try:
            self._log_changes()
            if time.monotonic() >= self._next_summary:
                self._next_summary = time.monotonic() + float(self.cfg.get("summary_s") or 60.0)
                self.log_summary()
        except Exception as e:  # noqa: BLE001
            try:
                self.log(f"[오류] 운영 로그 기록 실패 ({e.__class__.__name__})")
            except Exception:  # noqa: BLE001
                pass

    def _log_changes(self) -> None:
        seen = self._seen
        room = (self.cfg.get("room_id") or "", self.room_name)
        if room != seen["room"]:
            seen["room"] = room
            if room[1]:
                self.log(f"[서버] 고사실: {room[1]} (roomId={room[0]})")
        s = self.server
        srv = (s["ok"], s["message"], tuple(s["unknown"]))
        if srv != seen["server"]:
            seen["server"] = srv
            extra = f" · 이 고사실에 없는 센서: {', '.join(s['unknown'])}" if s["unknown"] else ""
            self.log(("[서버] " if s["ok"] else "[경고] 서버: ") + s["message"] + extra)
        ok, line = self.mqtt_line()
        if line != seen["mqtt"]:
            seen["mqtt"] = line
            if line:
                self.log(("[관측] " if ok is not False else "[경고] ") + line)
        now = time.monotonic()
        for uid in list(self.tracker.nodes):
            st, age, _ = self.tracker.status(uid, now)
            old = seen["states"].get(uid)
            if st != old:
                seen["states"][uid] = st
                if old is None and st == "OFFLINE":
                    continue   # 시작 직후 신호 없음은 요약에서 보인다
                tag = "[센서]" if st == "ONLINE" else "[경고] 센서"
                when = "신호 없음" if age is None else f"마지막 수신 {age:.1f}초 전"
                self.log(f"{tag} {self.label(uid)}({uid}) {old or '시작'}→{st} · {when}")

    def log_summary(self, final: bool = False) -> None:
        """센서별 수신 데이터그램 수·초당, 서버 보고 성공·실패, 관측 전송 seq·밀린 줄을 한 묶음으로 남긴다."""
        now = time.monotonic()
        prev = self._summary_prev
        dt = max(1e-6, now - prev["mono"])
        parts = []
        for uid in list(self.tracker.nodes):
            st, age, _ = self.tracker.status(uid, now)
            total = self.rx_total.get(uid, 0)
            n = total - prev["rx"].get(uid, 0)
            prev["rx"][uid] = total
            b = self.tracker.boards.get(uid)
            parts.append(f"{self.label(uid)}({uid}) {st} rx={n}({n / dt:.1f}/s) 누적={total}"
                         + (f" boot={b.boot_id}" if b else "") + ("" if age is None else f" age={age:.1f}s"))
        ok, fail = self.report_ok - prev["ok"], self.report_fail - prev["fail"]
        prev.update(ok=self.report_ok, fail=self.report_fail, mono=now)
        room = f"{self.room_name}(roomId={self.cfg.get('room_id')})" if self.room_name else "미선택"
        head = "[요약·종료]" if final else "[요약]"
        self.log(f"{head} {dt:.0f}초 · 고사실 {room} · 서버 보고 성공 {ok} 실패 {fail} · 현재: {self.server['message']}")
        self.log(f"{head} 센서 " + (" | ".join(parts) or "없음"))
        st = self.mqtt_status()
        if st is not None and "gateway_id" in st:
            pub = st["published"] - prev["published"]
            prev["published"] = st["published"]
            self.log(f"{head} 관측 전송 {st['gateway_id']} {'연결' if st['connected'] else '끊김'}"
                     f" · seq={st['seq']} 묶음 +{pub} · 기록 {st['recorded_lines']}줄 보냄 {st['sent_lines']}줄"
                     f" 밀림 {st['backlog_lines']}줄 · 재전송 {st['resent']} 차단 {st['blocked']} 버림 {st['dropped']}"
                     f" 해석오류 {st['decode_errors']} · 파일 {st['record_file']}"
                     + (f" · 오류 {st['error']}" if st.get("error") else ""))
        elif st is not None:
            self.log(f"{head} 관측 전송 꺼짐: {st.get('error')}")
        else:
            self.log(f"{head} 관측 전송: {self.mqtt_line()[1] or '사용 안 함'}")
        if self.mirror is not None:
            m = self.mirror.stats()
            self.log(f"{head} 수집 화면 복사 → {m['target']} · 보냄 {m['sent']} 실패 {m['send_errors']}"
                     f" · 받은 명령 SYNC {m['sync_cmds']} 버림 {m['dropped_cmds']} · 분석에서 뺀 sync {m['sync_filtered']}"
                     + (f" · 1472 B 초과 {m['oversize']}(WSL 루프백에서 버려질 수 있음)" if m["oversize"] else ""))

    def start(self) -> None:
        self.open_socket()
        m = self.cfg.get("mqtt") or {}
        self.log(f"[시작] 서버={self.cfg['service']} UDP={self.cfg['listen_port']} "
                 f"관측 전송={'수동 ' + str(m.get('host')) if mqtt_manual(self.cfg) else '자동 발급'} "
                 f"센서={','.join(f'{v}({k})' for k, v in self.tracker.nodes.items()) or '없음'} "
                 f"NAMEPAT={','.join(self.cfg.get('name_patterns') or []) or '-'} "
                 f"판정 {self.cfg['stale_s']}s/{self.cfg['offline_s']}s 기록={record_dir(self.cfg)} "
                 f"수집화면복사={self.cfg.get('mirror_to') or '끔'}")
        self.start_gateway()
        self.start_mirror()
        if self.keeper is not None:
            self.device_key = ensure_device_key(self.cfg, self.config_file)
            self.keeper.start()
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
        try:
            self.log_summary(final=True)
        except Exception:  # noqa: BLE001
            pass
        with self.gateway_lock:          # 자격 증명 스레드가 발행기를 바꾸는 중이면 끝난 뒤
            gw = self.gateway
        if gw is not None:               # 남은 줄을 기록·발행하고 status offline 을 알린 뒤 끊는다
            try:
                gw.stop(timeout=3)
            except Exception:  # noqa: BLE001
                pass
        if self.mirror is not None:
            self.mirror.close()
        if self.sock:
            self.sock.close()
        self.log("[종료] 센서 STOP·서버 OFFLINE 보고·관측 전송 정리 끝")

    # --- 화면용 ---
    def label(self, oid: str) -> str:
        return self.tracker.nodes.get(oid, oid)

    def snapshot(self) -> list[tuple[str, str, float | None]]:
        now = time.monotonic()
        return [(self.label(uid), *self.tracker.status(uid, now)[:2]) for uid in self.tracker.nodes]
