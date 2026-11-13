"""보드 식별: 센서·게이트웨이마다 서로 다른 ID 를 주고 보드 플래시(NVS)에 저장한다 (make board-id, 2026-11-05).

- 보드 태그(hw): 펌웨어가 hello·pong 에 싣는 8 hex = SHA-256("aiglass-hw-v1" + 칩 MAC) 앞 4바이트.
  MAC 원문은 보드 밖으로 나오지 않는다. 같은 ID 가 두 보드에 들어갔는지, 플래시를 지워 ID 를 잃은 보드가 어느 것인지 가린다.
  (aiglass_common: node_ble 0.5.6-net, node_wifi 0.5.2-ble, node_gw 0.3.1 이상)
- 대장: devices/boards.csv (id, hw, chip, role, fw, assigned_utc). 연구실 소유 장비만 적는다.
- 이름 규칙(제안 기본값): BLE 센서(C3) OBS-B01…, Wi-Fi 센서(C5) OBS-W01…, 게이트웨이 OBS-GW-1….
  보드에 같은 ID 를 적은 스티커를 붙인다(대장의 hw 와 보드가 짝인지 make board-id PORT= 로 언제든 확인).

make board-id PORT=…            : 보드의 펌웨어·칩·태그·현재 ID, 대장과 맞는지, 다음 빈 ID 제안
make board-id PORT=… ID=…       : 검사(형식·중복) → ID·IDSAVE → 보드 재시작 → 저장 확인 → 대장·장비 기록 갱신
                       FORCE=1  : 대장의 다른 보드가 쓰던 ID 를 넘겨받거나 이 보드의 ID 를 바꿀 때
"""

from __future__ import annotations

import csv
import os
import re
import time

from .common import DEVICES, TEMPLATES, ConfigError, rel, utc_now
from .net_setup import _check, _exchange, _open

REGISTRY = DEVICES / "boards.csv"
COLLECTORS = DEVICES / "collectors"
TEMPLATE = TEMPLATES / "device_collector.md"
FIELDS = ["id", "hw", "chip", "role", "fw", "assigned_utc"]
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,31}$")
PENDING = "(보드 미배정 — make board-setup / make board-id 가 채움)"
PREFIX = {"ble": ("OBS-B", "{:02d}"), "wifi": ("OBS-W", "{:02d}"), "gw": ("OBS-GW-", "{:d}")}


def role_of(fw: str) -> str:
    fw = fw or ""
    if fw.startswith("node_gw"):
        return "gw"
    if fw.startswith("node_wifi"):
        return "wifi"
    if fw.startswith("node_ble"):
        return "ble"
    return "other"


def load_registry(path=REGISTRY) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f)]


def save_registry(rows: list[dict], path=REGISTRY) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in sorted(rows, key=lambda r: r["id"]):
            w.writerow({k: r.get(k, "") for k in FIELDS})


def next_id(role: str, rows: list[dict], taken_names: set[str] = frozenset()) -> str | None:
    """대장과 기존 장비 기록에 없는 가장 작은 번호."""
    if role not in PREFIX:
        return None
    pre, fmt = PREFIX[role]
    used = {r["id"] for r in rows} | set(taken_names)
    n = 1
    while pre + fmt.format(n) in used:
        n += 1
    return pre + fmt.format(n)


def check_assign(new_id: str, hw: str, rows: list[dict], force: bool = False) -> list[str]:
    """ID 를 이 보드(hw)에 줄 수 있는지. 막히면 ConfigError, 경고는 목록으로 돌려준다."""
    if not ID_RE.match(new_id):
        raise ConfigError(f"ID '{new_id}' 형식 오류: 영문·숫자·-·_ 1–31자")
    if not hw or hw == "00000000":
        raise ConfigError("보드 태그(hw)를 못 받았습니다 — 보드 식별을 지원하는 펌웨어(node_ble 0.5.6-net, node_wifi 0.5.2-ble, "
                          "node_gw 0.3.1 이상)를 먼저 올리세요")
    warn = []
    other = [r for r in rows if r["id"] == new_id and r["hw"] != hw]
    if other:
        msg = f"ID {new_id} 는 이미 다른 보드(hw {other[0]['hw']})에 줬습니다"
        if not force:
            raise ConfigError(msg + " — 다른 ID 를 쓰거나, 그 보드를 폐기·교체한 경우 FORCE=1")
        warn.append(msg + " → 대장에서 그 보드 줄을 지웁니다(FORCE)")
    mine = [r for r in rows if r["hw"] == hw and r["id"] != new_id]
    if mine:
        msg = f"이 보드(hw {hw})는 대장에 {mine[0]['id']} 로 있습니다"
        if not force:
            raise ConfigError(msg + " — 같은 ID 를 다시 주려면 ID=" + mine[0]["id"] + ", 바꾸려면 FORCE=1")
        warn.append(msg + f" → {new_id} 로 바꿉니다(FORCE)")
    return warn


def apply_assign(new_id: str, info: dict, rows: list[dict], now: str) -> list[dict]:
    keep = [r for r in rows if r["id"] != new_id and r["hw"] != info["hw"]]
    return keep + [{"id": new_id, "hw": info["hw"], "chip": info.get("chip", ""), "role": role_of(info.get("fw", "")),
                    "fw": info.get("fw", ""), "assigned_utc": now}]


def _reset(fd: int) -> None:
    """USB Serial/JTAG 보드 재시작(esptool hard_reset 과 같은 RTS 펄스, DTR 은 내림)."""
    import fcntl
    import struct
    import termios
    get = lambda: struct.unpack("I", fcntl.ioctl(fd, termios.TIOCMGET, struct.pack("I", 0)))[0]
    put = lambda v: fcntl.ioctl(fd, termios.TIOCMSET, struct.pack("I", v))
    st = get() & ~termios.TIOCM_DTR
    put(st | termios.TIOCM_RTS)
    time.sleep(0.1)
    put(st & ~termios.TIOCM_RTS)


def _pong(fd: int) -> dict:
    for m in _exchange(fd, "PING", 1.5, want="pong"):
        if m.get("type") == "pong":
            return m
    raise ConfigError("PING 응답 없음 (PORT 확인, make live 등 같은 포트를 쓰는 프로그램을 끄세요)")


def _collector_record(new_id: str, info: dict, now: str) -> str:
    """devices/collectors/<ID>.md 가 없으면 서식에서 만들고, 있으면 변경 이력에 한 줄 더한다."""
    p = COLLECTORS / f"{new_id}.md"
    role = role_of(info.get("fw", ""))
    line = f"| {now[:10]} | make board-id: 보드 태그 hw `{info['hw']}`({info.get('chip', '')}, {info.get('fw', '')})에 ID 저장(NVS) |\n"
    if p.exists():
        s = p.read_text(encoding="utf-8")
        filled = PENDING in s
        s = s.replace(PENDING, f"{info.get('chip', '')} / {info.get('fw', '')} (보드 태그 hw `{info['hw']}`, devices/boards.csv)")
        p.write_text(s.rstrip("\n") + "\n" + line, encoding="utf-8")
        return f"{rel(p)} " + ("보드 정보 채움·" if filled else "") + "변경 이력 추가"
    s = TEMPLATE.read_text(encoding="utf-8").replace("<ID>", new_id)
    kind = {"ble": "ble (C3 BLE 센서, Wi-Fi UDP 업링크)", "wifi": "wifi (C5 엿듣기 센서, BLE 업링크)",
            "gw": "전송 장비 (BLE 게이트웨이, 관측 안 함)"}.get(role, "")
    s = s.replace("| ID | |", f"| ID | {new_id} |", 1).replace("| 관측 방식 | ble / wifi |", f"| 관측 방식 | {kind} |", 1)
    s = s.replace("| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | |",
                  f"| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | {info.get('chip', '')} / {info.get('fw', '')} (보드 태그 hw `{info['hw']}`, devices/boards.csv) |", 1)
    s = s.replace("| 시간 동기화 방법 | |", "| 시간 동기화 방법 | SYNC (make sync-check) |", 1)
    s = s.rstrip("\n") + "\n" + line
    p.write_text(s, encoding="utf-8")
    return f"{rel(p)} 새로 만듦(나머지 칸은 채워 주세요)"


def pong_or_reset(fd: int) -> dict:
    """PING 무응답이면 한 번 재시작하고 다시 묻는다(2026-11-05: C5 가 오래 놓여 있다가 USB 명령에 무응답, RTS 재시작으로 회복 — 원인 미확인)."""
    try:
        return _pong(fd)
    except ConfigError:
        print("PING 무응답 → 보드 재시작 후 다시 시도")
        _reset(fd)
        time.sleep(2.0)
        return _pong(fd)


def describe(fd: int, rows: list[dict]) -> tuple[dict, dict | None]:
    """보드 정보(pong)와 대장의 짝(없으면 None)을 화면에 보이고 돌려준다."""
    info = pong_or_reset(fd)
    hw, fw, cur = info.get("hw", ""), info.get("fw", ""), info.get("observer_id", "")
    print(f"보드: 펌웨어 {fw or '?(옛 펌웨어)'}, 칩 {info.get('chip', '?')}, 태그 hw {hw or '없음'}, 현재 ID {cur}")
    reg = next((r for r in rows if hw and r["hw"] == hw), None)
    if reg:
        print(f"대장: {reg['id']} ({reg['assigned_utc']} 저장)" + ("" if reg["id"] == cur else f" ⚠ 보드의 현재 ID({cur})와 다름 — 플래시가 지워졌을 수 있음"))
    else:
        print("대장: 없음(아직 ID 를 준 적 없는 보드)")
    return info, reg


def suggest(info: dict, rows: list[dict]) -> str | None:
    # 대장만 본다: 실험 config 가 미리 만든 장비 기록(보드 미배정, PENDING)은 번호를 차지하지 않는다
    return next_id(role_of(info.get("fw", "")), rows)


def assign(fd: int, info: dict, new_id: str, rows: list[dict], force: bool = False, record: bool = True) -> dict:
    """검사 → ID·IDSAVE → 재시작 → 저장 확인 → 대장·장비 기록. 재시작 뒤 pong 을 돌려준다."""
    hw = info.get("hw", "")
    for w in check_assign(new_id, hw, rows, force):
        print("⚠ " + w)
    if info.get("started"):
        _exchange(fd, "STOP")
    _check(_exchange(fd, f"ID {new_id}"), "ID")
    _check(_exchange(fd, "IDSAVE"), "IDSAVE")
    _reset(fd)
    time.sleep(1.5)  # 부팅
    after = None
    for _ in range(3):
        try:
            after = _pong(fd)
            break
        except ConfigError:
            time.sleep(1.0)
    if after is None:
        raise ConfigError("재시작 뒤 응답 없음 — 포트가 바뀌었을 수 있습니다(WSL usbipd 재연결). 다시 make board-id PORT=… 로 확인하세요")
    if after.get("observer_id") != new_id or after.get("hw") != hw:
        raise ConfigError(f"저장 확인 실패: 재시작 뒤 ID {after.get('observer_id')}, hw {after.get('hw')}")
    now = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")
    if not any(r["id"] == new_id and r["hw"] == hw for r in rows) or force:
        save_registry(apply_assign(new_id, info, rows, now))
        extra = _collector_record(new_id, info, now) if record else "장비 기록은 devices/targets/ 에서 직접"
        print(f"저장 확인: 재시작 뒤에도 ID {new_id} (hw {hw}). 대장 {rel(REGISTRY)} 갱신, {extra}")
    else:
        print(f"저장 확인: 재시작 뒤에도 ID {new_id} (hw {hw}). 대장은 이미 같은 짝")
    return after


def run(port: str, new_id: str | None = None, force: bool = False) -> None:
    rows = load_registry()
    fd = _open(port)
    try:
        info, reg = describe(fd, rows)
        if not new_id:
            sug = suggest(info, rows)
            if sug and not reg:
                print(f"제안: make board-id PORT={port} ID={sug}")
            return
        assign(fd, info, new_id, rows, force)
        print(f"보드에 '{new_id}' 스티커를 붙이세요.")
    finally:
        os.close(fd)
