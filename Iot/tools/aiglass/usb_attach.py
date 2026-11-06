"""ESP32 보드(USB Serial/JTAG 303a:1001)를 WSL 에 붙인다 (make usb-attach, 2026-11-05).

- 공유된(Shared) 보드는 모두 `usbipd attach --wsl` (관리자 권한 불필요).
- 공유 안 된(Not shared) 보드는 관리자 PowerShell 에서 한 번 `usbipd bind --busid <id>` 가 필요 → 명령을 보여 준다.
- 끝나면 /dev/ttyACM* 목록. 어느 포트가 어느 보드인지는 `make board-id PORT=…`(보드 태그·ID)로 본다.
"""

from __future__ import annotations

import glob
import re
import subprocess
import time

from .common import ConfigError

USBIPD = "/mnt/c/Program Files/usbipd-win/usbipd.exe"
VIDPID = "303a:1001"


def parse_list(text: str) -> list[dict]:
    """`usbipd list` 의 Connected 표 → [{busid, vidpid, state}]."""
    out = []
    for ln in text.splitlines():
        m = re.match(r"^\s*(\d+-[\d.]+)\s+([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\s+(.*?)\s+(Not shared|Shared|Attached)\s*$", ln)
        if m:
            out.append({"busid": m.group(1), "vidpid": m.group(2).lower(), "state": m.group(4)})
    return out


def run() -> None:
    try:
        lst = subprocess.run([USBIPD, "list"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ConfigError(f"usbipd 실행 실패({e}) — usbipd-win 설치 확인") from e
    boards = [d for d in parse_list(lst) if d["vidpid"] == VIDPID]
    if not boards:
        print("꽂힌 ESP32 보드(303a:1001)가 없습니다")
        return
    for d in boards:
        if d["state"] == "Shared":
            r = subprocess.run([USBIPD, "attach", "--wsl", "--busid", d["busid"]], capture_output=True, text=True, timeout=60)
            print(f"{d['busid']}: 붙임 " + ("완료" if r.returncode == 0 else "실패 " + (r.stderr or r.stdout).strip()[-200:]))
        elif d["state"] == "Attached":
            print(f"{d['busid']}: 이미 WSL 에 붙어 있음")
        else:
            print(f"{d['busid']}: 공유 안 됨 → 관리자 PowerShell 에서 한 번: usbipd bind --busid {d['busid']}  (그다음 make usb-attach 다시)")
    time.sleep(1.5)
    print("포트: " + (" ".join(sorted(glob.glob("/dev/ttyACM*"))) or "없음"))
