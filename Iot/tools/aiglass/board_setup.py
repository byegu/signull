"""보드 한 대 한 번에 세팅 (make board-setup, 2026-11-05) — 실험실에서 보드를 꽂고 이 명령 하나로 끝낸다.

순서: 펌웨어 굽기(칩이 역할과 다르면 esptool 이 멈춤) → 부팅·펌웨어 이름 확인 → 보드 ID(대장 중복 검사·NVS 저장·재시작 확인,
board_id.py) → 실험 키 KEYSAVE(센서만) → C3 는 Wi-Fi 업링크 설정(net_setup.py, 비밀번호는 입력창) → 최종 PING.

역할(ROLE):
  c3     BLE 센서: XIAO ESP32-C3, node_ble NET 빌드(build_c3net), Wi-Fi UDP 업링크 (G-27, G-29)
  c5     Wi-Fi 엿듣기 센서: ESP32-C5, node_wifi BLE 업링크 빌드(build_c5ble) (G-29)
  gw     BLE 게이트웨이: ESP32-C5, node_gw(build)
  beacon 기준 비컨: XIAO ESP32-C3, node_ble NET 빌드, Wi-Fi 끔. MODE BEACON + MODESAVE → 전원만 넣으면 혼자 비컨(0xFFFF, 100 ms)
ID 를 안 주면: 대장에 이 보드가 있으면 그 ID, 없으면 다음 빈 번호(OBS-B…/OBS-W…/OBS-GW-…, beacon 은 REF-BEACON).
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from . import anonymize, board_id, net_setup
from .common import ROOT, ConfigError, rel
from .net_setup import _check, _exchange, _open

FW = ROOT / "firmware"
ROLES = {
    "c3": {"dir": FW / "node_ble", "build": "build_c3net", "sdk": "sdkconfig.c3net", "defaults": "sdkconfig.defaults;sdkconfig.defaults.net",
           "chip": "esp32c3", "key": True, "net": True},
    "c5": {"dir": FW / "node_wifi", "build": "build_c5ble", "sdk": "sdkconfig.c5ble", "defaults": "sdkconfig.defaults;sdkconfig.defaults.ble",
           "chip": "esp32c5", "key": True, "net": False},
    "gw": {"dir": FW / "node_gw", "build": "build", "sdk": "sdkconfig", "defaults": "sdkconfig.defaults",
           "chip": "esp32c5", "key": False, "net": False},
    "beacon": {"dir": FW / "node_ble", "build": "build_c3net", "sdk": "sdkconfig.c3net", "defaults": "sdkconfig.defaults;sdkconfig.defaults.net",
               "chip": "esp32c3", "key": False, "net": False},
}


def idf_export() -> Path:
    """ESP-IDF v5.5 의 export.sh (IDF_PATH 또는 ~/esp/esp-idf)."""
    for c in ([Path(os.environ["IDF_PATH"])] if os.environ.get("IDF_PATH") else []) + [Path.home() / "esp" / "esp-idf"]:
        if (c / "export.sh").exists():
            return c / "export.sh"
    raise ConfigError("ESP-IDF 를 못 찾았습니다 — v5.5.6 을 ~/esp/esp-idf 에 설치하거나 IDF_PATH 를 지정하세요(README 준비)")


def build(role: str) -> None:
    """역할별 빌드(빌드 폴더·sdkconfig 를 역할마다 분리 — 서로 설정을 덮지 않음)."""
    r = ROLES[role]
    # 칩 종류는 저장소의 sdkconfig.* 에 들어 있다(set-target 은 sdkconfig 를 다시 만들어 설정을 잃으므로 쓰지 않음)
    cmd = (f'. "{idf_export()}" >/dev/null && idf.py -B {r["build"]} -DSDKCONFIG={r["sdk"]} '
           f'-DSDKCONFIG_DEFAULTS="{r["defaults"]}" build')
    print(f"빌드: {rel(r['dir'])} ({role}, {r['chip']}, {r['build']}) — 처음이면 몇 분 걸립니다")
    p = subprocess.run(["bash", "-c", cmd], cwd=r["dir"], capture_output=True, text=True)
    out = (p.stdout + p.stderr).splitlines()
    warns = [ln for ln in out if "warning:" in ln]
    if p.returncode != 0:
        raise ConfigError("빌드 실패:\n  " + "\n  ".join([ln for ln in out if "error" in ln.lower()][-8:] or out[-8:]))
    size = next((ln for ln in out if "binary size" in ln and ".bin" in ln), "")
    print(f"빌드 완료 {fw_name(role)}: {size.strip()}" + (f" ⚠ 경고 {len(warns)}개" if warns else " (경고 없음)"))


def esptool_python() -> str:
    """ESP-IDF 파이썬 환경의 esptool (tools 는 표준 라이브러리만 — esptool 은 ESP-IDF 가 깐 것을 별도 프로세스로 부른다)."""
    env = os.environ.get("IDF_PYTHON_ENV_PATH")
    cands = [Path(env) / "bin" / "python"] if env else []
    cands += sorted((Path.home() / ".espressif" / "python_env").glob("idf5.5_py*_env/bin/python"), reverse=True)
    for c in cands:
        if c.exists():
            return str(c)
    raise ConfigError("ESP-IDF 파이썬 환경을 못 찾았습니다(~/.espressif/python_env/idf5.5_*). ESP-IDF v5.5 설치를 확인하세요")


def fw_name(role: str) -> str:
    r = ROLES[role]
    m = re.search(r'^CONFIG_AIGLASS_FW_NAME="([^"]+)"', (r["dir"] / r["sdk"]).read_text(encoding="utf-8"), re.M)
    if not m:
        raise ConfigError(f"{rel(r['dir'] / r['sdk'])} 에 CONFIG_AIGLASS_FW_NAME 이 없습니다")
    return m.group(1)


def flash(role: str, port: str) -> None:
    r = ROLES[role]
    b = r["dir"] / r["build"]
    if not (b / "flash_args").exists():
        raise ConfigError(f"빌드가 없습니다: {rel(b)} — 먼저 빌드하세요(firmware/README.md 빌드·업로드)")
    print(f"펌웨어 굽기: {fw_name(role)} ({rel(b)}) → {port}")
    # flash_args 의 경로가 빌드 폴더 기준이라 빌드 폴더에서 실행한다
    p = subprocess.run([esptool_python(), "-m", "esptool", "--chip", r["chip"], "-p", port, "-b", "460800",
                        "--before", "default_reset", "--after", "hard_reset", "write_flash", "@flash_args"],
                       cwd=b, capture_output=True, text=True)
    if p.returncode != 0:
        tail = (p.stdout + p.stderr).strip().splitlines()[-3:]
        hint = " — 역할(ROLE)과 칩이 맞는지 확인하세요" if any("Wrong --chip" in t or "This chip is" in t for t in tail) else ""
        raise ConfigError("굽기 실패: " + " / ".join(tail) + hint)
    print("굽기 완료(해시 확인됨)")


def _wait_pong(fd: int, wait_s: float = 8.0) -> dict:
    end = time.time() + wait_s
    while True:
        try:
            return board_id._pong(fd)
        except ConfigError:
            if time.time() > end:
                raise
            time.sleep(0.5)


def run(exp: str, port: str, role: str, new_id: str | None = None, ssid: str = "", host: str = "", net_port: int = 7777,
        uplink: dict | None = None, force: bool = False, no_flash: bool = False) -> None:
    if role not in ROLES:
        raise ConfigError(f"ROLE={role}: c3 | c5 | gw | beacon 중 하나")
    r = ROLES[role]
    if r["net"] and (not ssid or not host):
        raise ConfigError("ROLE=c3 는 SSID= 와 HOST=(노트북 핫스팟 IP, 흔히 192.168.137.1 — ipconfig 로 확인)가 필요합니다")
    if not no_flash:
        flash(role, port)
        time.sleep(1.5)
    want = fw_name(role)
    rows = board_id.load_registry()
    fd = _open(port)
    try:
        _wait_pong(fd)
        info, reg = board_id.describe(fd, rows)
        if info.get("fw") != want:
            raise ConfigError(f"보드 펌웨어 {info.get('fw')} ≠ 기대 {want} (NOFLASH=1 이면 먼저 굽거나 ROLE 확인)")
        if not new_id:
            new_id = reg["id"] if reg else ("REF-BEACON" if role == "beacon" else board_id.suggest(info, rows))
            print(f"ID 자동: {new_id}")
        board_id.assign(fd, info, new_id, rows, force, record=(role != "beacon"))
        if r["key"] and not r["net"]:  # C3 는 net_setup 이 KEY·KEYSAVE 를 한다
            key, _ = anonymize.load_or_create_key(exp)
            _check(_exchange(fd, "KEY " + key.hex()), "KEY")  # 키는 화면·기록에 남기지 않는다
            _check(_exchange(fd, "KEYSAVE"), "KEYSAVE")
            print(f"실험 키({exp}) 보드에 저장")
        if role == "beacon":
            _exchange(fd, "NET OFF")
            _check(_exchange(fd, "MODE BEACON"), "MODE")
            _check(_exchange(fd, "MODESAVE"), "MODESAVE")
            board_id._reset(fd)
            time.sleep(2.0)
            st = _wait_pong(fd)
            if not st.get("started"):
                raise ConfigError("재시작 뒤 비컨이 혼자 켜지지 않았습니다(pong started=false) — 펌웨어 0.5.6-net 이상인지 확인")
            print("비컨 저장: 재시작 뒤 혼자 켜짐 확인(전원만 넣으면 비컨). 해제는 USB 로 STOP → MODE SCAN → MODESAVE")
        elif role == "c3":
            _exchange(fd, "MODE SCAN")
            _exchange(fd, "MODESAVE")  # 비컨으로 쓰던 보드를 센서로 돌릴 때 자동 비컨 해제
    finally:
        os.close(fd)
    if r["net"]:
        net_setup.run(exp, port, ssid, host, net_port, new_id, uplink=uplink)
    fd = _open(port)
    try:
        last = board_id._pong(fd)
    finally:
        os.close(fd)
    print(f"완료: {new_id} — 펌웨어 {last.get('fw')}, hw {last.get('hw')}, 키 {'있음' if last.get('key_set') else '없음'}. "
          f"보드에 '{new_id}' 스티커를 붙이세요.")
