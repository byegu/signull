"""실험실 실측 당일 점검 — 사람이 보지 않아도 AI·스크립트가 PASS/WARN/FAIL 로 판정한다 (S15P31B104-213).

체크리스트: docs/lab-run-checklist.md. 각 점검 ID(P·L·R·S)가 문서 항목과 1:1 로 맞는다.

    python3 infra/sensor-forwarder/lab_check.py preflight          # 출발 전·창 켜기 전
    python3 infra/sensor-forwarder/lab_check.py laptop             # 노트북 운영 로그(sensor-agent.log)
    python3 infra/sensor-forwarder/lab_check.py records            # 관측 기록 JSONL 최근 구간
    python3 infra/sensor-forwarder/lab_check.py server <파일|->     # 서버에서 받은 docker compose logs 출력
    python3 infra/sensor-forwarder/lab_check.py all [--server <파일>]
    python3 infra/sensor-forwarder/lab_check.py result <구간표.csv> [--server <파일>] [--out 결과.md]   # 측정 뒤
    공통: --json (AI 판정용 한 덩어리 JSON), 종료 코드 0=모두 PASS, 2=WARN 있음, 1=FAIL 있음

- 판정 임계값은 **운영 점검용 시작값**이다(실측 성공 기준 아님, G-28 등 미결정). 인자로 바꾼다.
- 접속 코드·토큰·비밀번호·이름·BLE 토큰 원문은 읽어도 출력하지 않는다. 기록은 개수만 센다.
- WSL 에서 돌리면 Windows 사용자 폴더(/mnt/c/Users/*/AppData)를 찾아 읽고, 핫스팟·UDP 포트는 powershell.exe 로 본다.
표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import email.utils
import glob
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

PASS, WARN, FAIL, INFO, SKIP, MEASURE = "PASS", "WARN", "FAIL", "INFO", "SKIP", "MEASURE"   # MEASURE=성능 값(판정 없음)
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.(\d{3}) (\w+) (.*)$")
SENSOR = re.compile(r"(\S+)\((OBS-[\w.-]+)\) (ONLINE|DELAYED|OFFLINE) rx=(\d+)\(([\d.]+)/s\) 누적=(\d+)")
TRANS = re.compile(r"(\S+)\((OBS-[\w.-]+)\) (\S+)→(ONLINE|DELAYED|OFFLINE)")
MQTT_SUM = re.compile(r"관측 전송 (\S+) (연결|끊김) · seq=(\d+) 묶음 \+(\d+) · 기록 (\d+)줄 보냄 (\d+)줄 밀림 (\d+)줄"
                      r" · 재전송 (\d+) 차단 (\d+) 버림 (\d+) 해석오류 (\d+)")
REPORT_SUM = re.compile(r"서버 보고 성공 (\d+) 실패 (\d+) · 현재: (.*)$")
FORBIDDEN = {"mac", "mac_address", "bssid", "bd_addr", "address", "addr", "payload", "raw", "ssid", "local_name",
             "device_name", "name", "ip", "imei", "phone", "email"}
MAC = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")


class Report:
    def __init__(self):
        self.items: list[dict] = []
        self.facts: dict = {}

    def add(self, cid: str, status: str, what: str, detail: str = "", fix: str = "") -> None:
        self.items.append({"id": cid, "status": status, "check": what, "detail": detail, "fix": fix})

    def code(self) -> int:
        st = {i["status"] for i in self.items}
        return 1 if FAIL in st else 2 if WARN in st else 0

    def print(self, as_json: bool) -> None:
        if as_json:
            print(json.dumps({"exit": self.code(), "facts": self.facts, "checks": self.items}, ensure_ascii=False, indent=1))
            return
        for i in self.items:
            print(f"[{i['status']:4}] {i['id']:4} {i['check']}" + (f" — {i['detail']}" if i["detail"] else ""))
            if i["fix"] and i["status"] in (FAIL, WARN):
                print(f"            조치: {i['fix']}")
        if self.facts:
            print("facts: " + json.dumps(self.facts, ensure_ascii=False))
        print({0: "결과: 모두 PASS", 2: "결과: WARN 있음", 1: "결과: FAIL 있음"}[self.code()])


# ------------------------------------------------------------------ 경로

def signull_dirs() -> tuple[Path | None, Path | None]:
    """(%APPDATA%\\Signull, %LOCALAPPDATA%\\Signull\\sensor-agent). WSL 이면 /mnt/c/Users/* 에서 찾는다."""
    if os.environ.get("APPDATA") and os.name == "nt":
        return Path(os.environ["APPDATA"]) / "Signull", Path(os.environ.get("LOCALAPPDATA", "")) / "Signull" / "sensor-agent"
    cands = sorted(glob.glob("/mnt/c/Users/*/AppData/Roaming/Signull/sensor-agent.json"), key=os.path.getmtime)
    if not cands:
        return None, None
    roaming = Path(cands[-1]).parent
    return roaming, roaming.parent.parent / "Local" / "Signull" / "sensor-agent"


def load_cfg(roaming: Path | None) -> dict:
    try:
        return json.loads((roaming / "sensor-agent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}


def powershell(script: str, timeout: float = 30) -> str | None:
    ps = shutil.which("powershell.exe")
    if not ps:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig") as f:
        f.write(script)
        path = f.name
    try:
        win = subprocess.run(["wslpath", "-w", path], capture_output=True, text=True).stdout.strip() if shutil.which("wslpath") else path
        r = subprocess.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", win],
                           capture_output=True, timeout=timeout)
        return r.stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        os.unlink(path)


HOTSPOT_PS = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$p = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
if (-not $p) { "internet=none"; exit 0 }
$m = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($p)
$c = $m.GetCurrentAccessPointConfiguration()
"hotspot=" + $m.TetheringOperationalState + " band=" + $c.Band + " clients=" + $m.ClientCount + "/" + $m.MaxClientCount
"""

UDP_PS = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Get-NetUDPEndpoint -LocalPort PORT -ErrorAction SilentlyContinue | ForEach-Object {
  $n = (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName
  "udp=" + $_.LocalAddress + ":" + $_.LocalPort + " pid=" + $_.OwningProcess + " proc=" + $n }
"""


# ------------------------------------------------------------------ P: 출발 전·창 켜기 전

def preflight(rep: Report, a) -> None:
    roaming, local = signull_dirs()
    cfg = load_cfg(roaming)
    if roaming is None or not cfg:
        rep.add("P1", FAIL, "노트북 설정 파일", "sensor-agent.json 을 찾지 못함",
                "바탕화면 아이콘으로 한 번 열어 로그인 정보를 저장")
        return
    rep.facts.update(config_dir=str(roaming), room_id=cfg.get("room_id"), nodes=cfg.get("nodes"))
    agent_py = local / "agent.py" if local else None
    if agent_py and agent_py.exists():
        ok = "def file_logger" in agent_py.read_text(encoding="utf-8", errors="replace")
        rep.add("P1", PASS if ok else FAIL, "설치본에 운영 로그 기능 있음", str(agent_py),
                'powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w infra/sensor-forwarder/install.ps1)" 로 다시 설치')
    else:
        rep.add("P1", FAIL, "설치본 존재", f"{agent_py} 없음", "install.ps1 실행")
    svc = str(cfg.get("service", ""))
    problems = []
    if not svc.startswith("https://"):
        problems.append("서버 주소가 https 아님")
    if not cfg.get("room_id"):
        problems.append("고사실 미선택(창에서 고르면 됨)")
    if (cfg.get("mqtt") or {}).get("host"):
        problems.append("관측 전송 수동 모드(mqtt.host 있음) — 실전은 자동 발급")
    if not cfg.get("name") or not cfg.get("code"):
        problems.append("로그인 정보 없음")
    pats = cfg.get("name_patterns", ["x01"])
    if "x01" not in (pats or []):
        problems.append(f"NAMEPAT 이 x01 이 아님({pats})")
    rep.add("P2", WARN if problems else PASS, "설정 값(서버·고사실·자동 발급·로그인·NAMEPAT)",
            "; ".join(problems) or f"서버 {svc} · roomId {cfg.get('room_id')} · 센서 {len(cfg.get('nodes') or {})}대",
            "창에서 로그인 정보 다시 입력 / 설정 파일 mqtt.host 비우기")
    n = len(cfg.get("nodes") or {})
    rep.add("P3", PASS if n >= a.min_nodes else WARN, f"사용 센서 수 ≥ {a.min_nodes}",
            f"{n}대: {', '.join(f'{v}({k})' for k, v in (cfg.get('nodes') or {}).items())}",
            "웹 센서·구역 지정에서 사용 센서 확인(창이 10 s 마다 서버 목록을 받음)")
    # API 응답: /api/v1/health 는 인증이 필요해 401 + AUTH_REQUIRED 면 API 가 살아 있는 것
    server_date = None
    try:
        with urllib.request.urlopen(svc.rstrip("/") + "/api/v1/health", timeout=8) as r:
            server_date = r.headers.get("Date")
        rep.add("P4", PASS, "서비스 API 응답", "200")
    except urllib.error.HTTPError as e:
        server_date = e.headers.get("Date") if e.headers else None
        body = e.read(400).decode("utf-8", "replace")
        ok = e.code == 401 and "AUTH_REQUIRED" in body
        rep.add("P4", PASS if ok else FAIL, "서비스 API 응답", f"HTTP {e.code}" + (" (인증 필요 = API 살아 있음)" if ok else ""),
                "502/504 면 서버 api 컨테이너 확인(팀 서버 담당)")
    except (urllib.error.URLError, OSError, ValueError) as e:
        rep.add("P4", FAIL, "서비스 API 응답", e.__class__.__name__, "노트북 인터넷 연결 확인")
    clock(rep, server_date, time.time())
    host = re.sub(r"^https?://", "", svc).split("/")[0].split(":")[0]
    try:
        socket.create_connection((host, a.broker_port), timeout=6).close()
        rep.add("P5", PASS, f"브로커 포트 {host}:{a.broker_port} TCP 연결", "브로커 주소=서비스 호스트 가정(발급 응답 host 가 다르면 무효)")
    except OSError as e:
        rep.add("P5", FAIL, f"브로커 포트 {host}:{a.broker_port} TCP 연결", e.__class__.__name__ + " (443·8443 은 따로 확인)",
                "서버 방화벽이 8883 을 허용 대역(docs/infra-setup.md signull-mqtt-firewall, 기본 14.50.47.0/24) 밖에서 DROP 함 — "
                "이 망의 공인 IP 를 서버 담당에게 알려 허용 대역에 추가(테더링은 대역 밖이라 막힘, docs/problem/LR-01)")
    hs = powershell(HOTSPOT_PS)
    if hs is None:
        rep.add("P6", SKIP, "모바일 핫스팟 켜짐", "powershell.exe 없음(WSL 아님)")
    else:
        on = "hotspot=On" in hs
        rep.add("P6", PASS if on else FAIL, "모바일 핫스팟 켜짐", hs.replace("\n", " "),
                "make -C Iot hotspot (또는 Windows 설정 → 모바일 핫스팟 켜기, 2.4 GHz)")
    udp = powershell(UDP_PS.replace("PORT", str(int(cfg.get("listen_port", 7777)))))
    if udp is None:
        rep.add("P7", SKIP, "UDP 7777 사용 프로그램", "powershell.exe 없음")
    elif not udp:
        rep.add("P7", PASS, "UDP 7777 비어 있음(창 켜기 전)", "")
    else:
        mine = "pythonw" in udp
        rep.add("P7", INFO if mine else FAIL, "UDP 7777 사용 프로그램", udp.replace("\n", " "),
                "pythonw 가 아니면 win_relay·net-relay·make live 종료")
    free = shutil.disk_usage(str(roaming)).free / 1e9
    st = PASS if free >= a.min_disk_gb else WARN if free >= 3 else FAIL
    rep.add("P8", st, f"기록 디스크 여유 ≥ {a.min_disk_gb} GB", f"{free:.1f} GB (기록은 시간당 약 0.7 GB, 2026-11-16 기록 기준)",
            "오래된 records/*.jsonl 을 외장 디스크로 옮김(삭제 전 백업)")


# ------------------------------------------------------------------ L: 노트북 운영 로그

def parse_log(path: Path) -> list[tuple[float, str, str]]:
    out = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for ln in f:
            m = LINE.match(ln.rstrip("\n"))
            if m:
                t = time.mktime(datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").timetuple()) + int(m.group(2)) / 1000
                out.append((t, m.group(3), m.group(4)))
    return out


def laptop(rep: Report, a, now: float | None = None) -> None:
    now = time.time() if now is None else now
    roaming, _ = signull_dirs()
    path = Path(a.log) if a.log else (roaming / "logs" / "sensor-agent.log" if roaming else None)
    if not path or not path.exists():
        rep.add("L1", FAIL, "운영 로그 파일", f"{path} 없음", "새 설치본으로 창을 켰는지 확인(P1)")
        return
    rows = parse_log(path)
    starts = [i for i, r in enumerate(rows) if r[2].startswith("[시작]")]
    if not starts:
        rep.add("L1", FAIL, "프로그램 시작 기록", "[시작] 줄 없음", "창을 다시 열기")
        return
    run = rows[starts[-1]:]
    t0 = run[0][0]
    ended = any(r[2].startswith("[종료]") for r in run)
    rep.facts.update(log=str(path), run_started=datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
                     run_minutes=round((now - t0) / 60, 1), ended=ended)
    last_t = run[-1][0]
    alive = now - last_t <= a.summary_s * 2 + 5
    rep.add("L1", INFO if ended else PASS if alive else FAIL, "프로그램 실행 중(마지막 로그가 요약 주기 2배 안)",
            "창이 닫힘([종료])" if ended else f"마지막 로그 {now - last_t:.0f}초 전",
            "창이 멈췄거나 꺼짐 — 작업 관리자 pythonw 확인 후 다시 열기")
    msgs = [r[2] for r in run]
    login_ok = any("로그인 성공" in m for m in msgs)
    login_fail = [m for m in msgs if "로그인 실패" in m]
    rep.add("L2", PASS if login_ok and not (login_fail and msgs.index(login_fail[-1]) > max(
        i for i, m in enumerate(msgs) if "로그인 성공" in m)) else FAIL,
        "감독관 로그인", login_fail[-1] if login_fail else ("성공" if login_ok else "로그인 기록 없음"),
        "창의 로그인 정보 다시 입력(웹 로그인과 같은 이름·코드)")
    room = [m for m in msgs if m.startswith("[서버] 고사실:")]
    rep.add("L3", PASS if room else FAIL, "고사실 선택", room[-1][len("[서버] 고사실: "):] if room else "없음",
            "창에서 고사실 선택 / 기관에서 감독관 배정 확인")
    srv = [m for m in msgs if m.startswith("[서버] 서버") or m.startswith("[경고] 서버:")]
    ok = bool(srv) and srv[-1].startswith("[서버] 서버 연결됨")
    rep.add("L4", PASS if ok else FAIL, "서버 상태 보고 연결됨(마지막 상태)", srv[-1] if srv else "보고 상태 기록 없음",
            "README 문제 해결 표 참고(401·403·400·네트워크)")
    sums = [(t, m) for t, _, m in run if m.startswith("[요약") and " 센서 " in m[:12]]
    if not sums:
        rep.add("L5", WARN if now - t0 < a.summary_s + 5 else FAIL, "센서 요약", "아직 요약 없음(시작 후 summary_s 뒤 생김)")
    else:
        sensors = SENSOR.findall(sums[-1][1])
        rep.facts["sensors"] = {uid: {"label": lb, "state": st, "rx_per_s": float(r), "total": int(tot)}
                                for lb, uid, st, _n, r, tot in sensors}
        bad = [f"{lb}({uid}) {st}" for lb, uid, st, *_ in sensors if st != "ONLINE"]
        rep.add("L5", PASS if sensors and not bad else FAIL, "모든 사용 센서 ONLINE(마지막 요약)",
                ", ".join(bad) or f"{len(sensors)}대 ONLINE", "센서 전원·핫스팟 접속 수·거리 확인, 재부팅이면 자동 재설정")
        slow = [f"{lb} {r}/s" for lb, uid, st, _n, r, _t in sensors if float(r) < a.min_rate]
        zero = [f"{lb}" for lb, uid, st, n, *_ in sensors if int(n) == 0]
        rep.add("L6", FAIL if zero else WARN if slow else PASS, f"센서별 수신량 ≥ {a.min_rate}/s(마지막 요약 구간)",
                ("0건: " + ", ".join(zero) + " · ") * bool(zero) + (", ".join(slow) or "모두 기준 이상"),
                "0건이면 그 센서 전원·Wi-Fi 확인. 낮으면 START 유실 가능 — 창을 다시 열어 재설정")
    rsum = [REPORT_SUM.search(m) for t, _, m in run if m.startswith("[요약") and "서버 보고 성공" in m]
    rsum = [x for x in rsum if x]
    if rsum:
        okn, failn = int(rsum[-1].group(1)), int(rsum[-1].group(2))
        rep.add("L7", FAIL if okn == 0 else WARN if failn else PASS, "서버 보고 실패 0(마지막 요약 구간)",
                f"성공 {okn} 실패 {failn}", "실패가 이어지면 L4 의 이유 확인")
    msum = [(t, MQTT_SUM.search(m), m) for t, _, m in run if m.startswith("[요약") and "관측 전송" in m]
    mq = [(t, x) for t, x, _ in msum if x]
    if not mq:
        last = msum[-1][2] if msum else "요약 없음"
        rep.add("L8", FAIL if msum else WARN, "관측 전송(MQTT) 연결·진행", last,
                "403/서버 준비 중이면 서버 발급 API·브로커 상태 확인(팀 서버 담당)")
    else:
        t_last, x = mq[-1]
        gid, conn, seq, plus, rec, sent, backlog, resent, blocked, dropped, derr = x.groups()
        rep.facts.update(gateway_id=gid, seq=int(seq), backlog_lines=int(backlog))
        boots = [m for m in msgs if "관측 전송 시작" in m]
        bm = re.search(r"gw_boot_id=(\S+)", boots[-1]) if boots else None
        if bm:
            rep.facts["gw_boot_id"] = bm.group(1)
        st = PASS if conn == "연결" and int(plus) > 0 else FAIL
        rep.add("L8", st, "관측 전송 연결·seq 증가(마지막 요약 구간)", f"{gid} {conn} seq={seq} 묶음 +{plus}",
                "끊김 이유는 [경고] MQTT 줄. 브로커·발급 API 확인")
        rep.add("L9", FAIL if int(backlog) > a.max_backlog * 5 else WARN if int(backlog) > a.max_backlog else PASS,
                f"밀린 줄 ≤ {a.max_backlog}", f"기록 {rec} 보냄 {sent} 밀림 {backlog} 재전송 {resent}",
                "업로드 대역 부족·브로커 지연. 계속 늘면 서버 담당에 알림")
        bad = {k: int(v) for k, v in (("차단", blocked), ("버림", dropped), ("해석오류", derr)) if int(v)}
        rep.add("L10", WARN if bad else PASS, "차단·버림·해석 오류 0", json.dumps(bad, ensure_ascii=False) if bad else "0",
                "차단=금지 키(펌웨어 문제), 버림=큐 넘침, 해석오류=데이터그램 형식")
    since = now - a.minutes * 60
    flaps: dict[str, int] = {}
    for t, _, m in run:
        tm = TRANS.search(m)
        if tm and t >= since and tm.group(4) != "ONLINE":
            flaps[tm.group(1)] = flaps.get(tm.group(1), 0) + 1
    rep.add("L11", WARN if any(v >= a.max_flaps for v in flaps.values()) else PASS,
            f"최근 {a.minutes}분 센서 끊김 횟수 < {a.max_flaps}", json.dumps(flaps, ensure_ascii=False) if flaps else "끊김 없음",
            "같은 센서가 자주 끊기면 위치·전원·핫스팟 신호 확인")
    errs = [m for t, lv, m in run if lv in ("ERROR", "CRITICAL") or m.startswith("[오류]")]
    rep.add("L12", FAIL if errs else PASS, "오류([오류]) 없음", errs[-1] if errs else "", "오류 줄 원문을 담당자에게 공유")


# ------------------------------------------------------------------ R: 관측 기록

def records(rep: Report, a, now: float | None = None) -> None:
    now = time.time() if now is None else now
    roaming, _ = signull_dirs()
    cfg = load_cfg(roaming)
    folder = Path(cfg.get("record_dir") or (roaming / "records" if roaming else "."))
    files = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    f = Path(a.file) if a.file else (files[-1] if files else None)
    if not f or not f.exists():
        rep.add("R1", FAIL, "관측 기록 파일", f"{folder} 에 없음", "관측 전송이 켜져야 기록이 생김(L8)")
        return
    age = now - f.stat().st_mtime
    rep.facts.update(record_file=f.name, record_mb=round(f.stat().st_size / 1e6, 1))
    rep.add("R1", PASS if age <= 30 else FAIL, "기록 파일이 계속 커짐(30 s 안 갱신)", f"{f.name} {age:.0f}초 전 갱신",
            "관측 전송이 시작되지 않았거나 센서 수신이 멈춤")
    size = f.stat().st_size
    with f.open("rb") as h:
        h.seek(max(0, size - a.tail_mb * 1024 * 1024))
        raw = h.read().split(b"\n")[1:]
    cut = int((now - a.minutes * 60) * 1000)
    obs: dict[str, int] = {}
    pat: dict[str, int] = {}
    tokens: set = set()
    private = 0
    oldest = None
    for ln in raw:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        t = d.get("t_host_ms") or 0
        if t < cut or d.get("src") != "node":
            continue
        oldest = t if oldest is None else min(oldest, t)
        m = d.get("msg") or {}
        if any(str(k).lower() in FORBIDDEN for k in m) or any(isinstance(v, str) and MAC.match(v) for v in m.values()):
            private += 1
        if m.get("type") != "obs":
            continue
        oid = m.get("observer_id", "?")
        obs[oid] = obs.get(oid, 0) + 1
        if m.get("ble_name_pattern"):
            pat[oid] = pat.get(oid, 0) + 1
        if m.get("device_token"):
            tokens.add(m["device_token"])
    span = (now * 1000 - oldest) / 60000 if oldest else 0
    rep.facts.update(window_minutes=round(span, 1), obs_per_sensor=obs, glasses_pattern_hits=pat, distinct_tokens=len(tokens))
    nodes = list((cfg.get("nodes") or {}).keys())
    missing = [n for n in nodes if not obs.get(n)]
    rep.add("R2", FAIL if missing else PASS, f"최근 {span:.1f}분 모든 사용 센서의 관측이 기록됨",
            ("없음: " + ", ".join(missing)) if missing else ", ".join(f"{k}={v}" for k, v in sorted(obs.items())),
            "그 센서가 ONLINE 인데 관측이 없으면 START 유실 — 창 재시작")
    total_pat = sum(pat.values())
    if a.expect_glasses is None:
        rep.add("R3", INFO, "안경 이름 패턴(NAMEPAT x01) 관측 수", json.dumps(pat) if pat else "0 (안경이 꺼져 있거나 폰에 연결됨)")
    elif a.expect_glasses:
        rep.add("R3", PASS if total_pat else FAIL, "안경 광고가 보여야 하는 구간: NAMEPAT 관측 > 0", json.dumps(pat) if pat else "0",
                "안경 전원·폰 연결 끊김(광고 모드) 확인. 센서 NAMEPAT 설정은 창 재시작으로 다시 보냄")
    else:
        rep.add("R3", PASS if not total_pat else WARN, "안경 광고가 없어야 하는 구간: NAMEPAT 관측 0", json.dumps(pat) if pat else "0",
                "주변에 다른 X01 이 켜져 있는지 확인")
    rep.add("R4", FAIL if private else PASS, "개인정보 금지 키·MAC 형태 값 0", f"{private}줄", "펌웨어 문제 — 기록 공유 중지 후 담당자 확인")


# ------------------------------------------------------------------ S: 서버 로그(사람이 받아 붙여 넣음)

def server(rep: Report, a) -> None:
    text = sys.stdin.read() if a.path == "-" else Path(a.path).read_text(encoding="utf-8", errors="replace")
    ev, api = [], []
    for ln in text.splitlines():
        i = ln.find("{")
        if i >= 0:
            try:
                d = json.loads(ln[i:])
                if isinstance(d, dict) and "event" in d:
                    ev.append(d)
                    continue
            except ValueError:
                pass
        if "Sensor heartbeat" in ln or "Gateway credential" in ln:
            api.append(ln)
    gid, boot, seq, nodes = a.gateway, a.boot, a.seq, a.nodes.split(",") if a.nodes else None
    if not (gid and nodes):   # 노트북 로그에서 자동으로
        lap = Report()
        try:
            laptop(lap, a)
        except Exception:  # noqa: BLE001
            pass
        gid = gid or lap.facts.get("gateway_id")
        boot = boot or lap.facts.get("gw_boot_id")
        seq = seq if seq is not None else lap.facts.get("seq")
        nodes = nodes or list((lap.facts.get("sensors") or {}).keys())
    rep.facts.update(gateway_id=gid, gw_boot_id=boot, laptop_seq=seq, nodes=nodes, analyzer_events=len(ev), api_lines=len(api))
    if not ev:
        rep.add("S1", FAIL, "분석기 로그(JSON) 있음", "이벤트 0줄", "서버에서 glasses-analyzer 로그를 받았는지 확인(문서 4절 명령)")
    elif not gid:
        rep.add("S1", FAIL, "게이트웨이 ID", "노트북 로그에서 못 찾음", "--gateway 로 지정")
    else:
        sess = [e for e in ev if e.get("event") == "gateway_session" and e.get("gateway_id") == gid]
        ok = bool(sess) and (not boot or sess[-1].get("gw_boot_id") == boot)
        rep.add("S1", PASS if ok else FAIL, "분석기가 이 노트북 세션의 첫 묶음을 받음(gateway_session)",
                f"{sess[-1].get('gw_boot_id')} (노트북 {boot})" if sess else "없음 — 로그 구간(--since)이 짧거나 수신 안 됨",
                "구간을 늘려 다시 받거나, 노트북 L8 확인")
        sums = [e for e in ev if e.get("event") == "gateway_summary" and e.get("gateway_id") == gid]
        if not sums:
            rep.add("S2", FAIL, "게이트웨이 요약(gateway_summary)", "없음", "GLASSPIPE_STATUS_LOG_S 주기 이상 지난 로그를 받기")
        else:
            s = sums[-1]
            rep.facts["server_summary"] = {k: s.get(k) for k in ("state", "last_seq", "batches", "obs_accepted",
                                                                 "missing_batches", "rejected", "receivers", "last_batch_age_s")}
            rep.add("S2", PASS if s.get("batches") and s.get("obs_accepted") else FAIL, "마지막 구간에 묶음·관측 수신",
                    f"batches={s.get('batches')} obs={s.get('obs_accepted')} age={s.get('last_batch_age_s')}s",
                    "obs=0 이고 rejected 가 있으면 S4 사유 확인")
            miss = [n for n in (nodes or []) if not (s.get("receivers") or {}).get(n)]
            rep.add("S3", FAIL if miss else PASS, "모든 사용 센서의 관측이 분석기에 들어감", ", ".join(miss) or json.dumps(s.get("receivers")),
                    "unknown_receiver 면 서버 세션 문맥(고사실·센서 등록) 확인")
            rj = s.get("rejected") or {}
            serious = {k: v for k, v in rj.items() if k in ("unknown_receiver", "stale_backlog", "bad_time", "forbidden_key",
                                                            "bad_token", "bad_receiver")}
            rep.add("S4", FAIL if serious else WARN if rj else PASS, "거부 사유 없음(unknown_receiver·stale_backlog 등)",
                    json.dumps(rj) if rj else "0",
                    "unknown_receiver=시험 세션/고사실 미시작 또는 센서 미등록, stale_backlog=노트북 밀림")
            rep.add("S5", WARN if s.get("missing_batches") else PASS, "seq 빈칸 없음", f"구간 {s.get('missing_batches')} 누적 {s.get('total_missing')}")
            if seq is not None and s.get("last_seq") is not None:
                d = int(seq) - int(s["last_seq"])
                rep.add("S6", PASS if abs(d) <= a.max_seq_gap else WARN, f"노트북 seq 와 서버 last_seq 차이 ≤ {a.max_seq_gap}",
                        f"노트북 {seq} 서버 {s['last_seq']} (두 로그 받은 시각 차이만큼은 정상)")
        st = [e for e in ev if e.get("event") == "gateway_status" and e.get("gateway_id") == gid]
        rep.add("S7", (PASS if st[-1].get("state") == "online" else FAIL) if st else INFO, "게이트웨이 status online",
                st[-1].get("state") if st else "변화 기록 없음(구간 밖에서 online)", "offline 이면 노트북 MQTT 끊김(L8)")
    stat = [e for e in ev if e.get("event") == "status"]
    if stat:
        comp = stat[-1].get("components") or {}
        bad = [k for k, v in comp.items() if not v]
        rep.add("S8", WARN if bad else PASS, "분석기 구성요소 준비(status.components)", ", ".join(bad) or json.dumps(comp),
                "detector·locator false 면 번들·맵 설정(서버 담당)")
    rooms = [e for e in ev if e.get("event") == "room_started"]
    rep.add("S9", PASS if rooms else WARN, "분석 고사실 시작(room_started)",
            ", ".join(f"{e.get('room_session_id')} fpmap={e.get('fpmap_id')}" for e in rooms[-3:]) or "구간 안에 없음",
            "시험 세션이 시작되어야 분석 대상이 됨(감독관 웹에서 교시 시작)")
    ctx = [e for e in ev if e.get("event") == "context_changed"]
    if ctx:
        n = ctx[-1].get("rooms") or 0
        rep.add("S13", PASS if n else FAIL, "분석기 분석 대상 고사실 ≥ 1(context_changed)",
                f"rooms={n} sessions={ctx[-1].get('room_session_ids')}",
                "서버 .env SIGNULL_DEMO_OPEN=true 후 api 재시작, 또는 교시 시작(docs/problem/LR-02)")
    else:
        rep.add("S13", INFO, "분석기 분석 대상 고사실(context_changed)", "구간 안 변화 없음(분석기 시작 시점 로그부터 받으면 판정)")
    auth = [e for e in ev if e.get("event") in ("sink_auth_failed", "context_poll_failed") and "401" in str(e.get("reason"))]
    dropped = [e for e in ev if e.get("event") == "sink_event_dropped"]
    rep.add("S14", FAIL if auth else WARN if dropped else PASS, "분석기 → API 인증·사건 전달(401·버림 없음)",
            (f"401 {len(auth)}건" if auth else "") + (f" 버림 {len(dropped)}건 {dropped[-1].get('reason')}" if dropped else "") or "0",
            "401=분석기 토큰이 CONTROL_SERVICE_TOKEN 과 다름(.env GLASSES_ANALYZER_API_TOKEN 제거, docs/problem/LR-04)")
    alerts = [e for e in ev if e.get("event") == "alert"]
    rep.facts["alerts"] = [{k: e.get(k) for k in ("ts", "kind", "track_id", "room_session_id")} for e in alerts[-10:]]
    rep.add("S10", INFO, "분석 경보(alert) 수", str(len(alerts)))
    if not api:
        rep.add("S11", SKIP, "API heartbeat 로그", "api 로그가 없음(같이 받으면 판정)")
    else:
        last: dict[str, str] = {}
        unknown = set()
        for ln in api:
            m = re.search(r"nodeUid=(\S+) (\S+)->(\w+)", ln)
            if m:
                last[m.group(1)] = m.group(3)
            m = re.search(r"unknown node .*nodeUid=(\S+)", ln)
            if m:
                unknown.add(m.group(1))
        bad = {k: v for k, v in last.items() if v != "ONLINE" and (not nodes or k in nodes)}
        rep.add("S11", FAIL if bad else PASS if last else INFO, "API 센서 상태 마지막 전이 ONLINE",
                json.dumps(bad) if bad else json.dumps(last) or "구간 안 전이 없음(계속 같은 상태)")
        rep.add("S12", WARN if unknown else PASS, "미등록 센서 보고 없음", ", ".join(sorted(unknown)) or "0",
                "provision-lab-sensors.sql 로 고사실에 센서 등록")


def clock(rep: Report, server_date: str | None, now: float) -> None:
    """P9 노트북·서버 시계 차이(Date 헤더, 1초 단위). +5 s 넘게 빠르면 heartbeat 400, 120 s 넘게 늦으면 분석기가 전부 버림(LR-14)."""
    if not server_date:
        rep.add("P9", SKIP, "노트북·서버 시계 차이", "서버 Date 헤더 없음")
        return
    try:
        srv = email.utils.parsedate_to_datetime(server_date).timestamp()
    except (TypeError, ValueError):
        rep.add("P9", SKIP, "노트북·서버 시계 차이", f"Date 해석 실패 {server_date!r}")
        return
    d = now - srv   # +: 노트북이 빠름
    st = PASS if abs(d) <= 2 else WARN if abs(d) <= 5 else FAIL
    rep.add("P9", st, "노트북·서버 시계 차이 ≤ 2 s", f"노트북이 {d:+.1f} s (Date 헤더는 1 s 단위)",
            "관리자 PowerShell 에서 w32tm /resync (빠르면 heartbeat 400, 120 s 넘게 늦으면 분석기가 관측을 버림)")


# ------------------------------------------------------------------ G: 측정 뒤 결과 검증(구간별)

PREFIX = re.compile(rb'^\{"t_host_ms":(\d+),"src":"(\w+)"')
GLASSES = ("on", "off", "phone")   # on=광고 중(폰 미연결), off=꺼짐·없음, phone=폰 연결(광고 멈춤 기대)


def parse_when(v: str, day: str) -> float:
    v = v.strip()
    for fmt, text in (("%Y-%m-%d %H:%M:%S", v), ("%Y-%m-%d %H:%M", v), ("%Y-%m-%d %H:%M:%S", f"{day} {v}"),
                      ("%Y-%m-%d %H:%M", f"{day} {v}")):
        try:
            return time.mktime(datetime.strptime(text, fmt).timetuple())
        except ValueError:
            continue
    raise ValueError(f"시각 형식 오류: {v!r} (HH:MM[:SS] 또는 YYYY-MM-DD HH:MM[:SS], 노트북 현지 시각)")


def load_segments(path: str, day: str) -> list[dict]:
    """구간표 CSV: id,start,end,glasses(on|off|phone),seat,note. 사람이 당일 채운다(AI가 추측해 채우지 않음)."""
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if not (row.get("id") or "").strip():
                continue
            g = (row.get("glasses") or "").strip().lower()
            if g not in GLASSES:
                raise ValueError(f"구간 {row['id']}: glasses 는 {'/'.join(GLASSES)}")
            t0, t1 = parse_when(row["start"], day), parse_when(row["end"], day)
            if t1 <= t0:
                raise ValueError(f"구간 {row['id']}: end 가 start 보다 늦어야 함")
            out.append({"id": row["id"].strip(), "t0": t0, "t1": t1, "glasses": g,
                        "seat": (row.get("seat") or "").strip(), "note": (row.get("note") or "").strip()})
    if not out:
        raise ValueError("구간표가 비어 있음")
    return out


def scan_record(f: Path, segs: list[dict], nodes: list[str], bin_s: float) -> dict:
    """기록 전체를 한 번 읽어 구간별·센서별 관측 수·최대 공백·안경 패턴 관측을 센다. 값 원문은 남기지 않는다."""
    lo, hi = min(s["t0"] for s in segs) * 1000, max(s["t1"] for s in segs) * 1000
    st = {s["id"]: {"n": {}, "first": {}, "last": {}, "gap": {}, "pat": 0, "pat_bins": set(), "pat_tokens": set(),
                    "private": 0} for s in segs}
    head, rec_lo, rec_hi = None, None, None
    with f.open("rb") as h:
        for ln in h:
            m = PREFIX.match(ln)
            if not m:
                continue
            t = int(m.group(1))
            src = m.group(2)
            if src == b"session" and head is None:
                try:
                    head = {k: v for k, v in json.loads(ln).items() if k in ("gateway_id", "gw_boot_id", "data_kind", "nodes")}
                except ValueError:
                    pass
            rec_lo = t if rec_lo is None else rec_lo
            rec_hi = t
            if src != b"node" or t < lo or t > hi:
                continue
            ids = [s["id"] for s in segs if s["t0"] * 1000 <= t <= s["t1"] * 1000]
            if not ids:
                continue
            try:
                msg = json.loads(ln).get("msg") or {}
            except ValueError:
                continue
            bad = any(str(k).lower() in FORBIDDEN for k in msg) or any(isinstance(v, str) and MAC.match(v) for v in msg.values())
            if msg.get("type") != "obs" and not bad:
                continue
            oid = msg.get("observer_id", "?")
            for sid in ids:
                x = st[sid]
                if bad:
                    x["private"] += 1
                    continue
                x["n"][oid] = x["n"].get(oid, 0) + 1
                prev = x["last"].get(oid)
                if prev is None:
                    x["first"][oid] = t
                else:
                    x["gap"][oid] = max(x["gap"].get(oid, 0), t - prev)
                x["last"][oid] = t
                if msg.get("ble_name_pattern"):
                    x["pat"] += 1
                    x["pat_bins"].add(int(t // (bin_s * 1000)))
                    if msg.get("device_token"):
                        x["pat_tokens"].add(msg["device_token"])
    return {"head": head or {}, "rec_lo": rec_lo, "rec_hi": rec_hi, "seg": st}


def result(rep: Report, a) -> list[dict]:
    roaming, _ = signull_dirs()
    cfg = load_cfg(roaming)
    folder = Path(cfg.get("record_dir") or (roaming / "records" if roaming else "."))
    day = a.date
    segs = load_segments(a.segments, day or datetime.now().strftime("%Y-%m-%d"))
    files = [Path(a.file)] if a.file else sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    # 구간과 겹치는 기록 파일 하나(관측 전송 세션 하나)를 고른다. 여럿이면 가장 많이 겹치는 것
    lo, hi = min(s["t0"] for s in segs), max(s["t1"] for s in segs)
    cand = [p for p in files if p.exists() and p.stat().st_mtime >= lo]
    if not cand:
        rep.add("G0", FAIL, "구간과 겹치는 관측 기록 파일", f"{folder} 에 {datetime.fromtimestamp(lo)} 이후 기록 없음",
                "--file 로 지정하거나 구간표 날짜(--date) 확인")
        return []
    f = cand[0] if len(cand) == 1 else min(cand, key=lambda p: abs(p.stat().st_mtime - hi))
    nodes = a.nodes.split(",") if a.nodes else list((cfg.get("nodes") or {}).keys())
    scan = scan_record(f, segs, nodes, a.bin_s)
    rep.facts.update(record_file=f.name, record_head=scan["head"], nodes=nodes, segments=len(segs))
    head_nodes = scan["head"].get("nodes")
    if head_nodes and set(nodes) - set(head_nodes):
        rep.add("G0", WARN, "기록 시작 때 센서 목록과 사용 센서 일치", f"기록 {head_nodes} / 설정 {nodes}",
                "웹에서 센서를 바꿨으면 --nodes 로 그 구간의 센서를 지정")
    log_rows = []
    lpath = Path(a.log) if a.log else (roaming / "logs" / "sensor-agent.log" if roaming else None)
    if lpath and lpath.exists():
        log_rows = parse_log(lpath)
    events = []
    if a.path:
        for ln in Path(a.path).read_text(encoding="utf-8", errors="replace").splitlines():
            i = ln.find("{")
            if i < 0:
                continue
            try:
                d = json.loads(ln[i:])
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("event") and d.get("ts"):
                try:
                    d["_t"] = calendar.timegm(time.strptime(d["ts"][:19], "%Y-%m-%dT%H:%M:%S"))   # 분석기 ts 는 UTC
                except ValueError:
                    continue
                events.append(d)
    gid = scan["head"].get("gateway_id")
    out = []
    for s in segs:
        x = scan["seg"][s["id"]]
        dur = s["t1"] - s["t0"]
        c: list[tuple[str, str, str, str]] = []   # (id, status, 항목, 근거)
        covered = scan["rec_lo"] is not None and scan["rec_lo"] <= s["t0"] * 1000 and scan["rec_hi"] >= s["t1"] * 1000
        c.append(("G1", PASS if covered else FAIL, "기록이 구간 전체를 덮음",
                  "" if covered else "기록 시작/끝이 구간 안 — 구간 일부만 유효"))
        gaps = {}
        for n in nodes:
            if not x["n"].get(n):
                gaps[n] = dur
                continue
            g = max(x["gap"].get(n, 0) / 1000, (x["first"][n] / 1000 - s["t0"]), (s["t1"] - x["last"][n] / 1000))
            gaps[n] = round(g, 1)
        bad = {k: v for k, v in gaps.items() if v > a.max_gap}
        c.append(("G2", FAIL if bad else PASS, f"모든 사용 센서의 관측 공백 ≤ {a.max_gap:g}초",
                  json.dumps(bad if bad else gaps)))
        rates = {n: round(x["n"].get(n, 0) / dur, 2) for n in nodes}
        low = {k: v for k, v in rates.items() if v < a.min_obs_rate}
        c.append(("G3", WARN if low else PASS, f"센서별 관측 ≥ {a.min_obs_rate:g}/s", json.dumps(rates)))
        cover = round(min(1.0, len(x["pat_bins"]) / max(1, math.ceil(dur / a.bin_s))), 2)
        if s["glasses"] == "on":
            st = PASS if cover >= a.min_glasses_cover else WARN if x["pat"] else FAIL
            c.append(("G4", st, f"안경 켬: NAMEPAT 관측이 {a.bin_s:g}초 칸의 {a.min_glasses_cover:.0%} 이상에 있음",
                      f"관측 {x['pat']}건, 칸 비율 {cover:.0%}, 안경 토큰 {len(x['pat_tokens'])}개"))
        else:
            c.append(("G4", PASS if not x["pat"] else WARN, f"안경 {'폰 연결' if s['glasses'] == 'phone' else '꺼짐'}: NAMEPAT 관측 0",
                      f"관측 {x['pat']}건, 칸 비율 {cover:.0%}"
                      + (" — 폰 연결 직후 광고가 잠깐 남을 수 있음" if x["pat"] and s["glasses"] == "phone" else "")))
        c.append(("G5", FAIL if x["private"] else PASS, "금지 키·MAC 형태 값 0", f"{x['private']}줄"))
        if log_rows:
            inside = [(t, m) for t, _, m in log_rows if s["t0"] <= t <= s["t1"]]
            drop = [m for t, m in inside if TRANS.search(m) and TRANS.search(m).group(4) != "ONLINE"]
            mq = [m for t, m in inside if "[경고] MQTT" in m or "관측 전송 꺼짐" in m]
            err = [m for t, m in inside if m.startswith("[오류]")]
            restart = [m for t, m in inside if m.startswith(("[시작]", "[종료]")) or "재부팅" in m]
            c.append(("G6", FAIL if drop or err or restart else WARN if mq else PASS,
                      "노트북 로그: 구간 안 센서 끊김·재부팅·창 재시작·오류 없음(MQTT 끊김은 WARN, 재전송으로 복구)",
                      "; ".join((drop + restart + err + mq)[:4]) or "없음"))
        else:
            c.append(("G6", SKIP, "노트북 로그 대조", "sensor-agent.log 없음"))
        if events:
            ev = [e for e in events if s["t0"] <= e["_t"] <= s["t1"] + a.server_lag_s]
            gaps_ev = [e for e in ev if e.get("event") == "gateway_seq_gap" and e.get("gateway_id") == gid]
            offl = [e for e in ev if e.get("event") == "gateway_status" and e.get("gateway_id") == gid and e.get("state") == "offline"]
            sums = [e for e in ev if e.get("event") == "gateway_summary" and e.get("gateway_id") == gid]
            rej = {}
            for e in sums:
                for k, v in (e.get("rejected") or {}).items():
                    rej[k] = rej.get(k, 0) + v
            got = sum(e.get("obs_accepted") or 0 for e in sums)
            serious = {k: v for k, v in rej.items() if k in ("unknown_receiver", "stale_backlog", "forbidden_key", "bad_time")}
            st = FAIL if (not sums or not got or serious or offl) else WARN if gaps_ev else PASS
            c.append(("G7", st, "서버 분석기가 구간 관측을 받음(seq 빈칸·offline·주요 거부 없음)",
                      f"요약 {len(sums)}건 obs {got} 거부 {json.dumps(rej)} seq빈칸 {len(gaps_ev)} offline {len(offl)}"))
            alerts = [e for e in ev if e.get("event") == "alert"]
            c.append(("G8", INFO, "구간 안 분석 경보(alert) — 정확도 판정 아님(기준 미정)",
                      f"{len(alerts)}건 " + ", ".join(f"{e.get('kind')}#{e.get('track_id')}" for e in alerts[:5])))
        else:
            c.append(("G7", SKIP, "서버 수신 대조", "서버 로그(--server) 없음 — 4절 명령으로 구간을 덮게 받기"))
        perf = measure(s, events, log_rows, a.server_lag_s)
        for cid, what, val in perf:
            rep.add(f"{s['id']}:{cid}", MEASURE, what, val)
        verdict = "무효" if any(st == FAIL for _, st, _, _ in c) else "확인 필요" if any(
            st in (WARN, SKIP) for _, st, _, _ in c) else "유효"
        for cid, st, what, why in c:
            rep.add(f"{s['id']}:{cid}", st, what, why)
        out.append({**{k: s[k] for k in ("id", "glasses", "seat", "note")},
                    "start": datetime.fromtimestamp(s["t0"]).strftime("%H:%M:%S"),
                    "end": datetime.fromtimestamp(s["t1"]).strftime("%H:%M:%S"),
                    "minutes": round(dur / 60, 1), "verdict": verdict, "checks": c, "perf": perf})
    return out


def _p95(vals):
    v = sorted(x for x in vals if x is not None)
    return None if not v else v[min(len(v) - 1, int(len(v) * 0.95))]


def _seat_hit(e: dict, want: str) -> bool:
    w = want.strip().lower()
    return bool(w) and w in {str(e.get(k) or "").lower() for k in ("seat_fp", "seat_layout", "seat_label")}


def measure(s: dict, events: list[dict], log_rows: list, lag_s: float) -> list[tuple[str, str, str]]:
    """구간 성능 값(판정 없음). 탐지: 첫 경보까지 시간·트랙 수·점수, 위치: 상태 분포·첫 확정·자리 일치, 시스템: 지연·추론 시간.
    안경 상태가 off·phone 인 구간의 경보는 '오경보 후보'로만 센다(주변 다른 안경일 수 있음)."""
    t0, t1 = s["t0"], s["t1"]
    if not events:
        return [("M0", "성능 값", "서버 로그(--server) 없음 — 측정 못 함")]
    inside = [e for e in events if t0 <= e["_t"] <= t1]
    tail = [e for e in events if t0 <= e["_t"] <= t1 + lag_s]
    alerts = [e for e in inside if e.get("event") == "alert"]
    tracks = sorted({e.get("track_id") for e in alerts})
    first = min((e["_t"] for e in alerts), default=None)
    scores = [e.get("max_raw_score") for e in alerts if e.get("max_raw_score") is not None]
    out = []
    label = {"on": "탐지", "off": "오경보 후보(안경 없음)", "phone": "경보(폰 연결 구간)"}[s["glasses"]]
    out.append(("M1", f"{label}: 경보 트랙 수·첫 경보까지",
                f"트랙 {len(tracks)}개 · 첫 경보 " + (f"{first - t0:.0f}초" if first else "없음")
                + (f" · 최대 점수 {max(scores):.3f}" if scores else "")
                + (f" · 경보 처리 지연 p95 {_p95([e.get('lag_ms') for e in alerts])} ms" if alerts else "")))
    sent = [e for e in inside if e.get("event") == "event_sent"]
    states: dict[str, int] = {}
    for e in sent:
        states[e.get("loc_state")] = states.get(e.get("loc_state"), 0) + 1
    conf = [e for e in sent if e.get("loc_state") == "CONFIRMED"]
    fc = min((e["_t"] for e in conf), default=None)
    seat_txt = ""
    if conf:
        last = conf[-1]
        seat_txt = f" · 마지막 확정 자리 {last.get('seat_label') or last.get('seat_fp')}(p={last.get('top_p')})"
        if s["seat"]:
            hit = sum(_seat_hit(e, s["seat"]) for e in conf)
            seat_txt += f" · 구간표 자리 {s['seat']} 일치 {hit}/{len(conf)}"
    out.append(("M2", "위치: 사건 상태 분포·첫 확정까지·자리",
                (json.dumps(states, ensure_ascii=False) if states else "사건 없음")
                + (f" · 첫 확정 {fc - t0:.0f}초" if fc else "") + seat_txt
                + (f" · 결정 지연 p95 {_p95([e.get('decision_lag_ms') for e in sent])} ms" if sent else "")))
    lags = [(e.get("ingest_lag_ms") or {}).get("p95") for e in tail if e.get("event") == "gateway_summary"]
    lmax = [(e.get("ingest_lag_ms") or {}).get("max") for e in tail if e.get("event") == "gateway_summary"]
    inf = [(e.get("inference_ms") or {}).get("p95") for e in tail if e.get("event") == "status"]
    qw = [(e.get("queue_wait_ms") or {}).get("p95") for e in tail if e.get("event") == "status"]
    backlog = []
    for t, _, m in log_rows:
        if t0 <= t <= t1:
            x = MQTT_SUM.search(m)
            if x:
                backlog.append(int(x.group(7)))
    def mx(vals, unit=" ms"):
        v = [x for x in vals if x is not None]
        return f"{max(v)}{unit}" if v else "없음"
    out.append(("M3", "시스템: 수집 지연(노트북→서버, 시계 차 포함)·추론 시간·노트북 밀림",
                f"수집 지연 p95 최댓값 {mx(lags)}(최대 {mx(lmax)}) · 추론 p95 {mx(inf)} · 대기 p95 {mx(qw)} · "
                f"노트북 밀림 최대 {mx(backlog, '줄')}"))
    return out


def result_markdown(rows: list[dict], rep: Report) -> str:
    mark = {PASS: "[x]", INFO: "[x]", WARN: "[~]", FAIL: "[ ]", SKIP: "[-]", MEASURE: "[i]"}
    head = rep.facts.get("record_head", {})
    lines = [f"# 실측 결과 체크리스트 — {rep.facts.get('record_file')}", "",
             f"게이트웨이 `{head.get('gateway_id')}` · gw_boot_id `{head.get('gw_boot_id')}` · 센서 {', '.join(rep.facts.get('nodes', []))}",
             "", "범례: [x] PASS/INFO · [~] WARN(확인 필요) · [ ] FAIL · [-] SKIP(대조 자료 없음, 통과 아님)",
             "판정은 **데이터 유효성**만 본다. 탐지·자리 정확도는 기준 미정이라 판정하지 않는다(G8 은 기록만).", "",
             "| 구간 | 시각 | 분 | 안경 | 자리 | 판정 |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['id']} | {r['start']}–{r['end']} | {r['minutes']} | {r['glasses']} | {r['seat']} | **{r['verdict']}** |")
    for r in rows:
        lines += ["", f"## 구간 {r['id']} — {r['verdict']}" + (f" ({r['note']})" if r["note"] else ""), ""]
        lines += [f"- {mark[st]} {cid} {what} — {why}" for cid, st, what, why in r["checks"]]
        lines += [f"- [i] {cid} {what} — {val}" for cid, what, val in r.get("perf", [])]
    lines += ["", "## 성능 요약 (값만, 판정 없음)", "",
              "성공 기준이 정해지지 않아 합격·불합격을 매기지 않는다. 무효 구간 값은 참고만 한다.", "",
              "| 구간 | 판정 | 안경 | 자리 | 탐지·경보 (M1) | 위치 (M2) | 시스템 (M3) |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        p = {cid: val for cid, _, val in r.get("perf", [])}
        lines.append(f"| {r['id']} | {r['verdict']} | {r['glasses']} | {r['seat']} | {p.get('M1', p.get('M0', ''))} | "
                     f"{p.get('M2', '')} | {p.get('M3', '')} |")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ 진입점

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(s):
        s.add_argument("--log", help="sensor-agent.log 경로(기본 Windows 사용자 폴더)")
        s.add_argument("--summary-s", type=float, default=60.0)
        s.add_argument("--min-rate", type=float, default=1.0, help="센서별 초당 데이터그램 최소(시작값)")
        s.add_argument("--max-backlog", type=int, default=2000)
        s.add_argument("--max-flaps", type=int, default=3)
        s.add_argument("--minutes", type=float, default=10.0, help="최근 구간(분)")

    def rec(s):
        s.add_argument("--file", help="기록 JSONL(기본 가장 최근)")
        s.add_argument("--tail-mb", type=int, default=40)
        g = s.add_mutually_exclusive_group()
        g.add_argument("--expect-glasses", dest="expect_glasses", action="store_const", const=True, default=None)
        g.add_argument("--expect-no-glasses", dest="expect_glasses", action="store_const", const=False)

    def srv(s, positional=True):
        if positional:
            s.add_argument("path", help="docker compose logs 출력 파일, - 면 표준 입력")
        s.add_argument("--gateway")
        s.add_argument("--boot")
        s.add_argument("--seq", type=int)
        s.add_argument("--nodes", help="쉼표로 OBS-B01,OBS-B02 (기본 노트북 로그)")
        s.add_argument("--max-seq-gap", type=int, default=200)

    pf = sub.add_parser("preflight")
    pf.add_argument("--min-nodes", type=int, default=4)
    pf.add_argument("--broker-port", type=int, default=8883)
    pf.add_argument("--min-disk-gb", type=float, default=10.0)
    common(sub.add_parser("laptop"))
    r = sub.add_parser("records"); rec(r); r.add_argument("--minutes", type=float, default=2.0)
    s = sub.add_parser("server"); common(s); srv(s)
    al = sub.add_parser("all"); common(al); rec(al); srv(al, positional=False)
    al.add_argument("--server", dest="path")
    al.add_argument("--record-minutes", type=float, default=2.0)
    rs = sub.add_parser("result", help="측정 뒤 구간표 기준 결과 체크리스트")
    rs.add_argument("segments", help="구간표 CSV(id,start,end,glasses,seat,note)")
    rs.add_argument("--date", help="구간표 시각의 날짜 YYYY-MM-DD(기본 오늘)")
    rs.add_argument("--file", help="관측 기록 JSONL(기본 구간과 겹치는 최근 파일)")
    rs.add_argument("--log", help="sensor-agent.log")
    rs.add_argument("--server", dest="path", help="docker compose logs 출력(구간을 덮게)")
    rs.add_argument("--nodes", help="쉼표로 센서 ID(기본 설정 파일)")
    rs.add_argument("--max-gap", type=float, default=10.0, help="센서 관측 최대 공백 초(offline_s 시작값과 같게)")
    rs.add_argument("--min-obs-rate", type=float, default=1.0)
    rs.add_argument("--bin-s", type=float, default=10.0)
    rs.add_argument("--min-glasses-cover", type=float, default=0.8, help="안경 켬 구간에서 NAMEPAT 이 보인 칸 비율(시작값)")
    rs.add_argument("--server-lag-s", type=float, default=90.0, help="구간 끝 뒤 서버 요약 로그를 이만큼 더 본다")
    rs.add_argument("--out", help="결과 체크리스트 Markdown 경로")
    a = p.parse_args(argv)
    rep = Report()
    if a.cmd == "preflight":
        preflight(rep, a)
    elif a.cmd == "laptop":
        laptop(rep, a)
    elif a.cmd == "records":
        records(rep, a)
    elif a.cmd == "server":
        server(rep, a)
    elif a.cmd == "result":
        try:
            rows = result(rep, a)
        except (OSError, ValueError, KeyError) as e:
            rep.add("G0", FAIL, "구간표 읽기", str(e), "docs/lab-run-segments.example.csv 형식 확인")
            rows = []
        rep.facts["segment_verdicts"] = {r["id"]: r["verdict"] for r in rows}
        if a.out and rows:
            Path(a.out).write_text(result_markdown(rows, rep), encoding="utf-8")
            rep.facts["out"] = a.out
    else:
        laptop(rep, a)
        minutes, a.minutes = a.minutes, a.record_minutes
        records(rep, a)
        a.minutes = minutes
        if a.path:
            server(rep, a)
    rep.print(a.json)
    return rep.code()


if __name__ == "__main__":
    sys.exit(main())
