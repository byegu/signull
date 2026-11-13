"""node_ble NET_UPLINK 보드(XIAO ESP32-C3) 단독 동작 설정 — USB 로 한 번만 (make net-setup).

보내는 것: NETSSID, NETPASS(화면에서 입력, 되울리지 않고 기록하지 않음), NETHOST <PC IP> <포트>,
ID <보드 ID> + IDSAVE(포트 하나로 여러 보드를 받을 때 구분), KEY <실험 키> + KEYSAVE(키를 보드 플래시에 저장 → 이후 네트워크로 키를 보내지 않음),
전송 설정 NETPROTO / NETFMT / NETZ / NETBATCH (기본값 = docs/decisions.md G-27: UDP·BIN·압축 끔·1000 ms, 펌웨어 0.5.x 이상), NET ON, NETINFO.
비밀번호와 키는 화면·파일·기록에 남기지 않는다. 보드는 이 설정으로 Wi-Fi 에 접속해 송신한다(G-21).
"""

from __future__ import annotations

import getpass
import json
import os
import select
import sys
import time

from . import anonymize
from .common import ConfigError

STATE = {0: "꺼짐", 1: "Wi-Fi 접속 중", 2: "IP 받음(PC 접속 대기)", 3: "PC 에 TCP 연결됨"}


def _open(port: str):
    if os.name != "posix":
        raise ConfigError("net-setup 은 Linux/WSL 에서만 지원합니다")
    import termios
    import tty
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY)
    tty.setraw(fd)
    attrs = termios.tcgetattr(fd)
    attrs[4] = attrs[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    return fd


def _exchange(fd: int, cmd: str, wait_s: float = 1.0, want: str | None = None) -> list[dict]:
    os.write(fd, (cmd + "\n").encode())
    out, buf, end = [], b"", time.time() + wait_s
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            buf += os.read(fd, 4096)
            *ls, buf = buf.split(b"\n")
            for ln in ls:
                try:
                    m = json.loads(ln)
                except ValueError:
                    continue
                out.append(m)
                if want and m.get("type") == want:
                    return out
                if m.get("type") in ("ack", "err") and m.get("cmd") == cmd.split(" ")[0].upper() and not want:
                    return out
    return out


def _check(msgs: list[dict], name: str) -> None:
    for m in msgs:
        if m.get("type") == "err" and m.get("cmd") == name:
            raise ConfigError(f"{name} 실패: {m.get('msg')}"
                              + (" — 이 보드 펌웨어가 node_ble NET_UPLINK 빌드인지 확인하세요" if m.get("msg") == "unknown command" else ""))
        if m.get("type") == "ack" and m.get("cmd") == name:
            return
    raise ConfigError(f"{name}: 보드 응답 없음 (PORT 확인, make live 가 같은 포트를 쓰고 있으면 끄세요)")


def run(exp: str, port: str, ssid: str, host: str, net_port: int, observer_id: str, wait_s: float = 20.0,
        uplink: dict | None = None) -> None:
    if not observer_id:
        raise ConfigError("ID=<보드 ID> 가 필요합니다(예 OBS-C1-BLE). PC 는 포트 하나로 여러 보드를 받고 이 ID 로 구분합니다")
    if not ssid or not host:
        raise ConfigError("SSID= 와 HOST=(PC 의 IP) 가 필요합니다. 예: make net-setup EXP=… PORT=/dev/ttyACM0 SSID=lab-ap HOST=192.168.31.146")
    pw = getpass.getpass(f"'{ssid}' Wi-Fi 비밀번호 (개방 네트워크면 그냥 Enter, 화면에 안 보임): ")
    key, key_path = anonymize.load_or_create_key(exp)
    fd = _open(port)
    try:
        _exchange(fd, "STOP")
        pong = [m for m in _exchange(fd, "PING", 1.5, want="pong") if m.get("type") == "pong"]
        hw = pong[-1].get("hw", "") if pong else ""
        if hw:  # 보드 식별 펌웨어(0.5.6-net 이상): 대장(devices/boards.csv)과 ID 중복 검사 — 새 보드 ID 는 make board-id 로
            from . import board_id
            rows = board_id.load_registry()
            if rows:
                board_id.check_assign(observer_id, hw, rows)
        _check(_exchange(fd, f"ID {observer_id}"), "ID")
        _check(_exchange(fd, "IDSAVE"), "IDSAVE")
        _check(_exchange(fd, f"NETSSID {ssid}"), "NETSSID")
        _check(_exchange(fd, f"NETPASS {pw}"), "NETPASS")
        pw = ""
        _check(_exchange(fd, f"NETHOST {host} {net_port}"), "NETHOST")
        _check(_exchange(fd, "KEY " + key.hex()), "KEY")
        _check(_exchange(fd, "KEYSAVE"), "KEYSAVE")
        up = uplink or {"proto": "UDP", "fmt": "BIN", "batch_ms": 1000, "z": "OFF"}
        try:
            _check(_exchange(fd, f"NETPROTO {up['proto']}"), "NETPROTO")
            if up["proto"] == "UDP":
                _check(_exchange(fd, f"NETFMT {up['fmt']}"), "NETFMT")
                _check(_exchange(fd, f"NETZ {up['z']}"), "NETZ")
            _check(_exchange(fd, f"NETBATCH {up['batch_ms']}"), "NETBATCH")
        except ConfigError as e:
            raise ConfigError(f"{e} — 전송 설정(NETPROTO 등)은 node_ble 0.5.x-net 이상이 필요합니다. 펌웨어를 올리거나 PROTO=TCP 로 하세요") from e
        _check(_exchange(fd, "NET ON"), "NET")
        print(f"설정 저장: 보드 ID {observer_id}, SSID '{ssid}', 서버 {host}:{net_port}, 실험 키({exp}) 보드에 저장, "
              f"전송 {up['proto']}" + (f"·{up['fmt']}·압축 {up['z']}" if up["proto"] == "UDP" else "") + f"·묶음 {up['batch_ms']} ms. 접속 확인 중…")
        end, last = time.time() + wait_s, None
        while time.time() < end:
            info = [m for m in _exchange(fd, "NETINFO", 1.0, want="net") if m.get("type") == "net"]
            if info:
                last = info[-1]
                if last.get("state", 0) >= 2:
                    break
            time.sleep(1.0)
        if not last:
            raise ConfigError("NETINFO 응답 없음")
        print(f"보드 상태: {STATE.get(last.get('state'), last.get('state'))}, 보드 IP {last.get('ip')}")
        if last.get("state", 0) < 2:
            print("⚠ Wi-Fi 에 아직 못 붙었습니다. SSID·비밀번호(2.4 GHz 인지)를 확인하세요.", file=sys.stderr)
        else:
            if up["proto"] == "UDP":
                print(f"다음: make live EXP={exp} PORT=udp:{net_port} (보드 여러 대도 같은 포트). Windows 모바일 핫스팟 + WSL2 면 "
                      f"먼저 make net-relay UDP=1 을 띄우고 make live EXP={exp} PORT=udp:17777")
            else:
                print(f"다음: make live EXP={exp} PORT=tcp:{net_port} → 보드({observer_id})가 PC 에 붙습니다. 보드 여러 대도 같은 포트(USB 를 빼도 됨, 전원만 있으면).")
    finally:
        os.close(fd)
