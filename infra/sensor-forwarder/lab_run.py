"""실측 당일 진행 파이프라인 — AI가 단계 순서대로 점검·구간 기록·결과 정리를 처리한다 (S15P31B104-213).

계획: docs/lab-run-plan.md · 점검 항목: docs/lab-run-checklist.md · 판정 엔진: lab_check.py

    python3 infra/sensor-forwarder/lab_run.py init [--plan docs/lab-run-plan.csv]   # 측정 폴더·상태 만들기
    python3 infra/sensor-forwarder/lab_run.py next      # 지금 할 일(JSON): AI 가 돌릴 명령 / 사람에게 요청할 것
    python3 infra/sensor-forwarder/lab_run.py check [--accept L8,S1 --reason "…"]   # 현재 단계 점검 → 기록 → 통과면 다음 단계
    python3 infra/sensor-forwarder/lab_run.py server <파일|->  |  server --ssh <호스트> [--since 15m]
    python3 infra/sensor-forwarder/lab_run.py seg start|end|abort [--id 3 --reason "…"]
    python3 infra/sensor-forwarder/lab_run.py watch [--every 600]   # 측정 중 주기 점검(한 줄씩 출력)
    python3 infra/sensor-forwarder/lab_run.py skip <단계> --reason "…"   # 사람이 결정한 건너뛰기(통과 아님)
    python3 infra/sensor-forwarder/lab_run.py finish    # 구간표·결과 체크리스트·하루 보고서

단계: preflight → sensors → server → measure → close → result → done.
- 상태·점검 기록·서버 로그·결과는 측정 폴더(기본 %APPDATA%\\Signull\\lab\\<YYYYMMDD>, LAB_RUN_DIR 로 바꿈)에 둔다. git 밖이다.
- 구간 시각은 사람이 적지 않는다. `seg start/end` 를 부른 시각(노트북 현지 시각)을 그대로 쓴다.
- FAIL 이 있으면 단계가 넘어가지 않는다. 넘기려면 사람이 결정해 `--accept`(그 ID 만) 또는 `skip` 으로 이유를 남긴다.
- 비밀값·토큰 원문은 lab_check 가 내지 않으며 여기서도 쓰지 않는다. 표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import shutil
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab_check  # noqa: E402

STAGES = ["preflight", "sensors", "server", "measure", "close", "result", "done"]
REPO = Path(__file__).resolve().parents[2]
DEFAULT_PLAN = REPO / "docs" / "lab-run-plan.csv"
ME = "python3 infra/sensor-forwarder/lab_run.py"
SERVER_DIR = os.environ.get("LAB_SERVER_DIR", "/srv/signull/dev")
LOG_CMD = "cd {dir} && docker compose logs --no-color --since {since} glasses-analyzer api"
STATE = "state.json"
JOURNAL = "journal.jsonl"


# ------------------------------------------------------------------ 상태

def session_dir(arg: str | None, day: str | None = None) -> Path:
    if arg or os.environ.get("LAB_RUN_DIR"):
        return Path(arg or os.environ["LAB_RUN_DIR"])
    roaming, _ = lab_check.signull_dirs()
    if not roaming:
        raise SystemExit("측정 폴더를 정할 수 없음 — --dir 또는 LAB_RUN_DIR 지정")
    return roaming / "lab" / (day or datetime.now().strftime("%Y%m%d"))


def load(d: Path) -> dict:
    p = d / STATE
    if not p.exists():
        raise SystemExit(f"{p} 없음 — 먼저 `{ME} init`")
    return json.loads(p.read_text(encoding="utf-8"))


def save(d: Path, st: dict) -> None:
    tmp = d / (STATE + ".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / STATE)


def stamp(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t).strftime("%Y-%m-%d %H:%M:%S")


def journal(d: Path, stage: str, action: str, res: dict | None = None, **extra) -> dict:
    """점검 기록 한 줄(체크리스트 7절 형식의 기계용). FAIL·WARN 은 ID·내용·조치를, facts 는 맞춰 보기용 키만 남긴다."""
    row = {"t": stamp(), "stage": stage, "action": action, **extra}
    if res is not None:
        checks = res.get("checks", [])
        row["exit"] = res.get("exit")
        for k, s in (("fail", "FAIL"), ("warn", "WARN"), ("skip", "SKIP")):
            row[k] = [{"id": c["id"], "detail": c["detail"], "fix": c["fix"]} for c in checks if c["status"] == s]
        f = res.get("facts", {})
        row["facts"] = {k: f[k] for k in ("gateway_id", "gw_boot_id", "seq", "sensors", "record_file", "segment_verdicts", "out")
                        if k in f}
    with (d / JOURNAL).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def read_journal(d: Path) -> list[dict]:
    p = d / JOURNAL
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def load_plan(path: Path) -> list[dict]:
    """계획 CSV: id,minutes,glasses(on|off|phone),seat,note — 사람이 확정한 구간 순서."""
    out = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if not (row.get("id") or "").strip() or row["id"].strip().startswith("#"):
                continue
            g = (row.get("glasses") or "").strip().lower()
            if g not in lab_check.GLASSES:
                raise SystemExit(f"계획 {row['id']}: glasses 는 {'/'.join(lab_check.GLASSES)}")
            out.append({"id": row["id"].strip(), "minutes": float(row.get("minutes") or 10), "glasses": g,
                        "seat": (row.get("seat") or "").strip(), "note": (row.get("note") or "").strip()})
    if not out:
        raise SystemExit(f"{path}: 구간이 없음")
    return out


# ------------------------------------------------------------------ 판정 엔진 호출

def run_check(argv: list[str]) -> dict:
    """lab_check 를 같은 프로세스에서 --json 으로 돌린다. 예외도 FAIL 한 줄로 바꿔 기록이 끊기지 않게 한다."""
    buf, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(buf), redirect_stderr(err):
            lab_check.main(["--json", *argv])
        return json.loads(buf.getvalue())
    except SystemExit as e:   # argparse 오류
        return {"exit": 1, "facts": {}, "checks": [{"id": "X0", "status": "FAIL", "check": "lab_check 인자",
                                                   "detail": f"{argv} → {err.getvalue().strip()[-300:] or e}", "fix": ""}]}
    except Exception as e:   # noqa: BLE001 — 점검 실패를 기록으로 남긴다
        return {"exit": 1, "facts": {}, "checks": [{"id": "X0", "status": "FAIL", "check": "lab_check 실행",
                                                   "detail": f"{type(e).__name__}: {e}", "fix": "lab_check 단독 실행으로 재현"}]}


def blocking(res: dict, accept: set[str]) -> list[dict]:
    return [c for c in res.get("checks", []) if c["status"] == "FAIL" and c["id"] not in accept]


def latest_server_log(d: Path) -> Path | None:
    logs = sorted(d.glob("server-*.log"), key=lambda p: p.stat().st_mtime)
    return logs[-1] if logs else None


def expect_flag(glasses: str) -> list[str]:
    return ["--expect-glasses"] if glasses == "on" else ["--expect-no-glasses"]


# ------------------------------------------------------------------ 다음 할 일

def since_minutes(st: dict, now: float) -> str:
    starts = [s["t0"] for s in st["segments"]] + ([st["current"]["t0"]] if st.get("current") else [])
    if not starts:
        return "15m"
    return f"{math.ceil((now - min(starts)) / 60) + 10}m"


def server_request(st: dict, now: float, why: str) -> dict:
    since = since_minutes(st, now) if why == "full" else "15m"
    cmd = LOG_CMD.format(dir=SERVER_DIR, since=since)
    if os.environ.get("LAB_SSH"):
        return {"run": f"{ME} server --ssh \"$LAB_SSH\" --since {since}"}
    return {"human": f"서버 담당에게 요청: `{cmd} > ~/lab-$(date +%H%M).log` 결과 파일 내용을 붙여 넣어 주세요"
                     + (" (측정 전체를 덮는 로그)" if why == "full" else ""),
            "then": f"붙여 넣은 내용을 파일로 저장 → {ME} server <그 파일>"}


def next_action(st: dict, d: Path, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    stage = st["stage"]
    out = {"stage": stage, "dir": str(d)}
    if stage == "preflight":
        out.update(run=f"{ME} check", before="`make -C Iot hotspot` 로 핫스팟을 켠 뒤 점검(P6)",
                   human="노트북 전원 연결·절전(화면·무선 어댑터) 끄기, 센서 배치 확인")
    elif stage == "sensors":
        out.update(human="바탕화면 'Signull 센서 연결' 실행(고사실 선택) → 센서 전원 켜기 → 1분 뒤 알려 주세요",
                   run=f"{ME} check", expect="L1–L10·R1·R2·R4 PASS")
    elif stage == "server":
        out.update(human_first="웹에서 시험 세션(교시) 시작, 시험 준비 → 03 센서 연결에서 센서 연결됨 확인",
                   **server_request(st, now, "check"), expect="S1–S9 PASS")
    elif stage == "measure":
        cur = st.get("current")
        if cur:
            el = (now - cur["t0"]) / 60
            out.update(segment=cur, elapsed_min=round(el, 1),
                       run=f"{ME} seg end" if el >= cur["minutes"] else f"{ME} watch",
                       note="계획 시간이 지남 — 사람에게 확인 후 seg end" if el >= cur["minutes"]
                       else f"남은 시간 약 {cur['minutes'] - el:.0f}분 · 10분마다 watch, 이상하면 사람에게 알리고 seg abort 여부를 묻기")
        else:
            todo = pending(st)
            if todo:
                p = todo[0]
                seat = f" 자리 {p['seat']}" if p["seat"] else ""
                words = {"on": "안경 켬(폰 연결 끊어 광고 중)", "off": "안경 끔·치움", "phone": "안경을 폰에 연결"}[p["glasses"]]
                out.update(segment=p, human=f"구간 {p['id']}: {words}{seat} — {p['note']} · 준비되면 알려 주세요",
                           run=f"{ME} seg start", remaining=[x["id"] for x in todo])
            else:
                out.update(run=f"{ME} check", note="계획 구간을 모두 마침")
    elif stage == "close":
        out.update(human="창 닫기(센서 STOP·서버 OFFLINE) · 기록 파일을 외장 저장소로 복사(원본 유지, git 금지)",
                   run=f"{ME} check", then_server=server_request(st, now, "full"),
                   after="`make -C Iot hotspot OFF=1`")
    elif stage == "result":
        out.update(run=f"{ME} finish")
    else:
        out.update(report=str(d / "report.md"), result=str(d / "result.md"),
                   note="보고서의 무효 구간·미확인 항목을 사람에게 알리고 재측정 여부를 묻기")
    return out


def pending(st: dict) -> list[dict]:
    done = {s["id"] for s in st["segments"]}
    return [p for p in st["plan"] if p["id"] not in done]


def advance(st: dict, to: str | None = None) -> None:
    st["stage"] = to or STAGES[STAGES.index(st["stage"]) + 1]


# ------------------------------------------------------------------ 명령

def cmd_init(a, d: Path) -> dict:
    if (d / STATE).exists() and not a.force:
        raise SystemExit(f"{d / STATE} 이미 있음 — 이어서 하려면 `{ME} next`, 새로 하려면 --force")
    d.mkdir(parents=True, exist_ok=True)
    plan_path = Path(a.plan) if a.plan else DEFAULT_PLAN
    plan = load_plan(plan_path)
    shutil.copyfile(plan_path, d / "plan.csv")
    st = {"date": datetime.now().strftime("%Y-%m-%d"), "stage": "preflight", "plan": plan, "segments": [],
          "aborted": [], "current": None, "accepted": [], "skipped": {}, "flags": {}}
    save(d, st)
    journal(d, "init", f"plan {plan_path.name} 구간 {len(plan)}개")
    return {"init": str(d), "plan": [p["id"] for p in plan], "next": next_action(st, d)}


def stage_check(st: dict, d: Path) -> tuple[dict, str]:
    stage = st["stage"]
    if stage == "preflight":
        return run_check(["preflight"]), "preflight"
    if stage == "sensors":
        return run_check(["all"]), "all"
    if stage == "server":
        log = latest_server_log(d)
        if not log:
            return {"exit": 1, "facts": {}, "checks": [{"id": "S0", "status": "FAIL", "check": "서버 로그",
                                                       "detail": "측정 폴더에 server-*.log 없음", "fix": "next 의 서버 로그 요청"}]}, "server"
        return run_check(["server", str(log)]), f"server {log.name}"
    if stage == "measure":
        if st.get("current") or pending(st):
            return {"exit": 1, "facts": {}, "checks": [{"id": "M0", "status": "FAIL", "check": "계획 구간 완료",
                                                       "detail": f"남은 구간 {[p['id'] for p in pending(st)]}",
                                                       "fix": "seg start/end 또는 사람이 skip measure"}]}, "plan"
        return {"exit": 0, "facts": {}, "checks": []}, "plan"
    if stage == "close":
        res = run_check(["laptop"])
        for c in res.get("checks", []):   # 닫힘이 정상: L1 INFO("창이 닫힘")가 아니면 FAIL
            if c["id"] == "L1":
                c["status"] = "PASS" if c["status"] == "INFO" else "FAIL"
                c["check"] = "창이 닫힘([종료] 기록)"
            elif c["status"] == "FAIL" and c["id"] in ("L4", "L5", "L8"):   # 닫은 뒤 꺼짐은 정상
                c["status"] = "INFO"
        res["exit"] = 1 if any(c["status"] == "FAIL" for c in res["checks"]) else 0
        return res, "laptop(close)"
    raise SystemExit(f"{stage} 단계에는 check 가 없음 — `{ME} next` 확인")


def cmd_check(a, d: Path) -> dict:
    st = load(d)
    stage = st["stage"]
    if stage in ("result", "done"):
        return {"stage": stage, "next": next_action(st, d)}
    res, what = stage_check(st, d)
    accept = set(filter(None, (a.accept or "").split(",")))
    if accept and not a.reason:
        raise SystemExit("--accept 에는 사람이 정한 --reason 이 필요")
    block = blocking(res, accept)
    row = journal(d, stage, f"check {what}", res, accepted=sorted(accept & {c["id"] for c in res.get("checks", [])}),
                  reason=a.reason or "")
    if accept:
        st["accepted"].append({"stage": stage, "ids": sorted(accept), "reason": a.reason, "t": stamp()})
    if not block:
        advance(st)
    save(d, st)
    return {"stage": stage, "exit": res.get("exit"), "advanced": not block, "fail": row.get("fail", []),
            "warn": row.get("warn", []), "facts": row.get("facts", {}), "next": next_action(st, d)}


def cmd_server(a, d: Path) -> dict:
    st = load(d)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"server-{datetime.now().strftime('%H%M%S')}.log"
    if a.ssh:
        cmd = LOG_CMD.format(dir=SERVER_DIR, since=a.since or since_minutes(st, time.time()))
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", a.ssh, cmd],
                           capture_output=True, timeout=180)
        if r.returncode:
            raise SystemExit(f"ssh 실패({r.returncode}): {r.stderr.decode(errors='replace')[-300:]}")
        dst.write_bytes(r.stdout)
    elif a.path == "-":
        dst.write_text(sys.stdin.read(), encoding="utf-8")
    elif a.path:
        shutil.copyfile(a.path, dst)
    else:
        raise SystemExit("파일 경로, - 또는 --ssh <호스트>")
    res = run_check(["server", str(dst)])
    row = journal(d, st["stage"], f"server {dst.name}", res)
    out = {"saved": str(dst), "exit": res.get("exit"), "fail": row.get("fail", []), "warn": row.get("warn", [])}
    if st["stage"] == "server":
        if not blocking(res, set()):
            advance(st)
            save(d, st)
        out["advanced"] = st["stage"] != "server"
    out["next"] = next_action(st, d)
    return out


def cmd_seg(a, d: Path) -> dict:
    st = load(d)
    if st["stage"] != "measure":
        raise SystemExit(f"지금은 {st['stage']} 단계 — 구간은 measure 단계에서만(`{ME} next`)")
    now = time.time()
    cur = st.get("current")
    if a.op == "start":
        if cur:
            raise SystemExit(f"구간 {cur['id']} 진행 중 — 먼저 seg end 또는 seg abort")
        todo = pending(st)
        pick = next((p for p in todo if p["id"] == a.id), None) if a.id else (todo[0] if todo else None)
        if not pick:
            raise SystemExit(f"시작할 계획 구간 없음(남은 구간 {[p['id'] for p in todo]})")
        st["current"] = {**pick, "t0": now, "start": stamp(now)}
        save(d, st)
        journal(d, "measure", f"seg start {pick['id']}", segment=pick["id"], glasses=pick["glasses"], seat=pick["seat"])
        return {"started": st["current"], "next": next_action(st, d, now)}
    if not cur:
        raise SystemExit("진행 중인 구간 없음")
    st["current"] = None
    seg = {**cur, "t1": now, "end": stamp(now)}
    if a.op == "abort":
        if not a.reason:
            raise SystemExit("seg abort 에는 --reason 필요(사람이 정한 이유)")
        st["aborted"].append({**seg, "reason": a.reason})
        save(d, st)
        journal(d, "measure", f"seg abort {seg['id']}", segment=seg["id"], reason=a.reason)
        return {"aborted": seg["id"], "next": next_action(st, d, now)}
    minutes = max(1.0, (seg["t1"] - seg["t0"]) / 60)
    rec = run_check(["records", "--minutes", f"{min(minutes, 10):.1f}", *expect_flag(seg["glasses"])])
    lap = run_check(["laptop", "--minutes", f"{minutes:.1f}"])
    merged = {"exit": max(rec.get("exit", 1), lap.get("exit", 1), key=lambda x: {0: 0, 2: 1, 1: 2}[x]),
              "facts": {**lap.get("facts", {}), **rec.get("facts", {})}, "checks": lap.get("checks", []) + rec.get("checks", [])}
    row = journal(d, "measure", f"seg end {seg['id']}", merged, segment=seg["id"])
    if row["fail"]:
        st["flags"].setdefault(seg["id"], []).extend(f"{f['id']} {f['detail']}" for f in row["fail"])
    st["segments"].append(seg)
    if not pending(st):
        advance(st)
    save(d, st)
    return {"ended": seg["id"], "minutes": round(minutes, 1), "exit": merged["exit"], "fail": row["fail"], "warn": row["warn"],
            "invalid_candidate": bool(row["fail"]), "next": next_action(st, d, now)}


def watch_once(d: Path) -> dict:
    st = load(d)
    cur = st.get("current")
    argv = ["all"] + (expect_flag(cur["glasses"]) if cur else [])
    res = run_check(argv)
    row = journal(d, st["stage"], "watch", res, segment=cur["id"] if cur else None)
    if cur and row["fail"]:
        st["flags"].setdefault(cur["id"], []).extend(f"{f['id']} {f['detail']}" for f in row["fail"])
        save(d, st)
    return row


def cmd_watch(a, d: Path) -> dict | None:
    while True:
        row = watch_once(d)
        seg = f" 구간 {row['segment']}" if row.get("segment") else ""
        bad = " ".join(f"{f['id']}" for f in row["fail"]) or "-"
        warn = " ".join(f"{w['id']}" for w in row["warn"]) or "-"
        line = f"[{row['t'][11:16]}] watch{seg} exit={row['exit']} FAIL={bad} WARN={warn}"
        if not a.every:
            return {"line": line, **row}
        print(line, flush=True)
        st = load(d)
        if st["stage"] not in ("sensors", "server", "measure"):
            print(f"[{stamp()[11:16]}] watch 끝 — 단계 {st['stage']}", flush=True)
            return None
        time.sleep(a.every)


def cmd_skip(a, d: Path) -> dict:
    st = load(d)
    if a.stage != st["stage"]:
        raise SystemExit(f"지금 단계는 {st['stage']} — 현재 단계만 건너뜀")
    if a.stage in ("result", "done"):
        raise SystemExit("결과 단계는 건너뛰지 않음")
    if a.stage == "measure" and st.get("current"):
        raise SystemExit("진행 중인 구간을 먼저 seg end/abort")
    st["skipped"][a.stage] = a.reason
    journal(d, a.stage, "skip", reason=a.reason)
    advance(st)
    save(d, st)
    return {"skipped": a.stage, "reason": a.reason, "next": next_action(st, d)}


def write_segments(st: dict, path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "start", "end", "glasses", "seat", "note"])
        for s in st["segments"]:
            w.writerow([s["id"], s["start"], s["end"], s["glasses"], s["seat"], s["note"]])


def cmd_finish(a, d: Path) -> dict:
    st = load(d)
    if st["stage"] not in ("result", "done") and not a.force:
        raise SystemExit(f"지금은 {st['stage']} 단계 — 끝까지 진행하거나 --force(중간 정리)")
    if not st["segments"]:
        raise SystemExit("끝난 구간이 없음 — 결과를 만들 수 없음")
    seg_csv = d / "segments.csv"
    write_segments(st, seg_csv)
    roaming, _ = lab_check.signull_dirs()
    agent_log = roaming / "logs" / "sensor-agent.log" if roaming else None
    if agent_log and agent_log.exists():
        shutil.copyfile(agent_log, d / "sensor-agent.log")
    argv = ["result", str(seg_csv), "--out", str(d / "result.md")]
    if (d / "sensor-agent.log").exists():
        argv += ["--log", str(d / "sensor-agent.log")]
    log = latest_server_log(d)
    if log:
        argv += ["--server", str(log)]
    res = run_check(argv)
    journal(d, "result", "finish", res)
    if st["stage"] == "result":
        advance(st)
    save(d, st)
    report = report_markdown(st, read_journal(d), res, log)
    (d / "report.md").write_text(report, encoding="utf-8")
    return {"report": str(d / "report.md"), "result": str(d / "result.md"), "exit": res.get("exit"),
            "verdicts": res.get("facts", {}).get("segment_verdicts", {}), "server_log": log.name if log else None}


def report_markdown(st: dict, rows: list[dict], res: dict, server_log: Path | None) -> str:
    """하루 보고서: 계획 대비 실제, 단계별 점검, 사람 결정(수용·건너뜀·중단), 결과 판정, 미확인 항목."""
    v = res.get("facts", {}).get("segment_verdicts", {})
    out = [f"# 실측 진행 보고 {st['date']}", "",
           "자동 생성(lab_run.py finish). 구간 시각은 seg start/end 를 부른 노트북 현지 시각입니다. "
           "탐지·자리 정확도의 합격 판정은 하지 않습니다(성공 기준 미정) — result.md 의 성능 값 참고.", "",
           "## 구간: 계획 대비 실제", "", "| 구간 | 안경 | 자리 | 계획(분) | 실제 시작–끝 | 진행 중 FAIL | 결과 판정 |", "|---|---|---|---|---|---|---|"]
    done = {s["id"]: s for s in st["segments"]}
    for p in st["plan"]:
        s = done.get(p["id"])
        span = f"{s['start'][11:]}–{s['end'][11:]} ({(s['t1'] - s['t0']) / 60:.1f}분)" if s else "측정 안 함"
        flags = "; ".join(st["flags"].get(p["id"], [])) or "-"
        out.append(f"| {p['id']} | {p['glasses']} | {p['seat'] or '-'} | {p['minutes']:g} | {span} | {flags} | {v.get(p['id'], '-')} |")
    if st["aborted"]:
        out += ["", "중단한 시도:"] + [f"- 구간 {x['id']} {x['start'][11:]}–{x['end'][11:]}: {x['reason']}" for x in st["aborted"]]
    out += ["", "## 단계별 점검", "", "| 시각 | 단계 | 동작 | exit | FAIL | WARN |", "|---|---|---|---|---|---|"]
    for r in rows:
        if "exit" not in r:
            continue
        out.append(f"| {r['t'][11:16]} | {r['stage']} | {r['action']} | {r['exit']} | "
                   f"{' '.join(f['id'] for f in r.get('fail', [])) or '-'} | {' '.join(w['id'] for w in r.get('warn', [])) or '-'} |")
    out += ["", "## 사람이 결정한 것", ""]
    decisions = [f"- 수용({a['stage']}): {','.join(a['ids'])} — {a['reason']}" for a in st["accepted"]]
    decisions += [f"- 건너뜀({k}): {r}" for k, r in st["skipped"].items()]
    out += decisions or ["- 없음"]
    unseen = sorted({f"{s['id']}" for r in rows for s in r.get("skip", [])})
    out += ["", "## 확인하지 못한 것", "",
            f"- 서버 로그: {server_log.name if server_log else '없음 — G7·G8·M1–M3 SKIP'}",
            f"- SKIP 된 점검 ID: {', '.join(unseen) or '없음'} (SKIP 은 통과 아님)",
            "- 웹 화면·센서 배치·안경 실제 상태는 사람이 확인한 내용만 기록됨", "",
            "## 다음 결정(사람)", "",
            "- 무효·확인 필요 구간 재측정 여부", "- 성능 값(result.md 성능 요약)으로 정확도 결론을 낼지, 기준(G-28 등)을 먼저 정할지", ""]
    return "\n".join(out)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--dir", help="측정 폴더(기본 %%APPDATA%%\\Signull\\lab\\<오늘>, LAB_RUN_DIR)")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--plan"); i.add_argument("--force", action="store_true")
    sub.add_parser("next")
    c = sub.add_parser("check"); c.add_argument("--accept", help="쉼표로 FAIL ID(사람이 수용)"); c.add_argument("--reason")
    s = sub.add_parser("server"); s.add_argument("path", nargs="?"); s.add_argument("--ssh"); s.add_argument("--since")
    g = sub.add_parser("seg"); g.add_argument("op", choices=["start", "end", "abort"]); g.add_argument("--id"); g.add_argument("--reason")
    w = sub.add_parser("watch"); w.add_argument("--every", type=float, default=0, help="초. 0 이면 한 번")
    k = sub.add_parser("skip"); k.add_argument("stage", choices=STAGES); k.add_argument("--reason", required=True)
    f = sub.add_parser("finish"); f.add_argument("--force", action="store_true")
    a = p.parse_args(argv)
    d = session_dir(a.dir)
    if a.cmd == "next":
        out = next_action(load(d), d)
    else:
        out = {"init": cmd_init, "check": cmd_check, "server": cmd_server, "seg": cmd_seg, "watch": cmd_watch,
               "skip": cmd_skip, "finish": cmd_finish}[a.cmd](a, d)
    if out is not None:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return 1 if isinstance(out, dict) and out.get("exit") == 1 else 0


if __name__ == "__main__":
    sys.exit(main())
