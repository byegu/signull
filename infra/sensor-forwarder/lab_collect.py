"""분석 경로와 나란히 실측 수집 — 수집 화면 복사 켜기·녹화 대조·광고 시작 → 경보·확정 시간 (S15P31B104-238).

구성: 센서 C3 ─UDP 7777→ Signull 센서 연결(Windows) ─┬→ 기록·MQTT → 분석기(glasspipe)
                                                    └→ 복사 127.0.0.1:17777 → 수집 화면(WSL make live PORT=udp:17777, 라벨)

    python3 infra/sensor-forwarder/lab_collect.py mirror on [--to 127.0.0.1:17777]   # 설정 mirror_to (프로그램 다시 켜야 반영)
    python3 infra/sensor-forwarder/lab_collect.py mirror off | status
    python3 infra/sensor-forwarder/lab_collect.py compare --collect <수집 녹화.jsonl> --agent <센서 프로그램 기록.jsonl> [...]
    python3 infra/sensor-forwarder/lab_collect.py latency --collect <수집 녹화.jsonl> --agent <기록.jsonl> --server <분석기 로그>

시각 기준(모두 게이트웨이 = Windows 노트북 시계로 옮겨 비교한다)
- 수집 녹화 t_host_ms 는 WSL 시계, 센서 프로그램 기록 t_host_ms 는 Windows 시계다. 같은 데이터그램(observer_id·boot_id·seq)이
  두 파일에 모두 있으므로 그 차이의 중앙값(= 시계 차 + 복사 전달 지연, 보통 1 ms 안)을 빼서 수집 쪽 마커를 Windows 시계로 옮긴다.
- 분석기 로그 ts 는 서버 시계(UTC)다. --server-offset-ms(서버 − 노트북, 기본 0)를 빼서 옮긴다. 이 값은 이 도구가 재지 못한다
  (lab_check P9 는 1 s 단위). 그래서 경보는 두 값을 함께 낸다:
    data_s  = 경보 창 끝(window_end_ms, 게이트웨이 시계 정렬 관측 시각) − 시행 시작   ← 한 시계 안 값
    wall_s  = 경보 로그 ts(서버 시계) − 시행 시작                                   ← 실제 화면 쪽 시간, 시계 차 오차 포함
- 확정(event_sent loc_state CONFIRMED)은 ts 만 있으므로 wall 값만 낸다.

표준 라이브러리만 쓴다. 토큰·관측 내용은 출력하지 않는다(센서 ID·시각·자리만).
"""
from __future__ import annotations

import argparse
import calendar
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab_check  # noqa: E402  (signull_dirs)

DEFAULT_MIRROR = "127.0.0.1:17777"
ALERT_KINDS = ("CREATED", "ALERT_ACTIVE")


# ------------------------------------------------------------------ 설정 (sensor-agent.json)

def config_file(arg: str | None) -> Path:
    if arg:
        return Path(arg)
    roaming, _ = lab_check.signull_dirs()
    if not roaming:
        raise SystemExit("sensor-agent.json 을 못 찾음 — 센서 프로그램을 한 번 켜거나 --config 로 지정")
    return roaming / "sensor-agent.json"


def mirror_cmd(a) -> int:
    path = config_file(a.config)
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"{path} 를 읽지 못함: {e.__class__.__name__}")
    if a.action == "status":
        print(f"{path}: mirror_to={cfg.get('mirror_to') or '(끔)'}")
        return 0
    want = "" if a.action == "off" else a.to
    if want:
        from agent import mirror_target   # 같은 검사(루프백만)
        try:
            mirror_target(want)
        except ValueError as e:
            raise SystemExit(str(e))
    cfg["mirror_to"] = want       # 이 키만 바꾼다(접속 코드 등 다른 값은 읽은 그대로 다시 쓴다)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    print(f"{path}: mirror_to={want or '(끔)'} — 센서 프로그램 창을 닫고 다시 켜야 반영됩니다")
    return 0


# ------------------------------------------------------------------ 녹화 읽기

def read_jsonl(paths) -> list[dict]:
    out = []
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln.startswith("{"):
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    out.append(d)
    return out


def dgram_times(rows: list[dict]) -> tuple[dict, int]:
    """(observer_id, boot_id, seq) → 첫 수신 t_host_ms, 중복 수."""
    got, dup = {}, 0
    for r in rows:
        if r.get("src") != "dgram":
            continue
        k = (r.get("observer_id"), r.get("boot_id"), r.get("seq"))
        if k in got:
            dup += 1
            continue
        got[k] = r.get("t_host_ms")
    return got, dup


def _pct(vals: list[float], q: float):
    v = sorted(vals)
    return None if not v else v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


def compare(collect: list[dict], agent: list[dict], edge_ms: int = 2000) -> dict:
    """같은 데이터그램이 두 경로에 다 왔는지와 시계 차(수집 − 게이트웨이)."""
    c, cdup = dgram_times(collect)
    a, adup = dgram_times(agent)
    both = [k for k in c if k in a]
    off = [c[k] - a[k] for k in both]
    res = {"collect_dgrams": len(c), "agent_dgrams": len(a), "matched": len(both), "collect_dups": cdup,
           "agent_dups": adup, "only_collect": len([k for k in c if k not in a])}
    if not off:
        res.update(offset_ms=None, only_agent_in_span=None,
                   note="겹치는 데이터그램 없음 — 같은 시간대 파일인지, 복사(mirror_to)가 켜졌는지 확인")
        return res
    med = statistics.median(off)
    lo, hi = min(c.values()) - med + edge_ms, max(c.values()) - med - edge_ms   # 수집 녹화 구간(게이트웨이 시계)
    missing = [k for k, t in a.items() if lo <= t <= hi and k not in c]
    span = [k for k, t in a.items() if lo <= t <= hi]
    res.update(offset_ms=round(med, 1), offset_p05_ms=_pct(off, 0.05), offset_p95_ms=_pct(off, 0.95),
               only_agent_in_span=len(missing), agent_in_span=len(span),
               mirror_delivery=round(1 - len(missing) / len(span), 6) if span else None,
               collect_sync_lines=sum(1 for r in collect if r.get("src") == "node"
                                      and (r.get("msg") or {}).get("type") == "sync"),
               agent_sync_lines=sum(1 for r in agent if r.get("src") == "node"
                                    and (r.get("msg") or {}).get("type") == "sync"))
    return res


# ------------------------------------------------------------------ 시행·분석기 사건

def trials(collect: list[dict], marker_states: set[str], device_states: set[str] | None) -> list[dict]:
    """수집 녹화의 시행 시작. 지문 수집 패널 trial start(자리·안경 상태) 와, --marker 로 고른 상태 표시(marker)를 쓴다.
    끝 = 같은 시행의 end/abort, 없으면 다음 시작."""
    out, open_ = [], {}
    for r in sorted((r for r in collect if r.get("src") in ("trial", "marker")), key=lambda r: r.get("t_host_ms", 0)):
        t = r.get("t_host_ms")
        if r["src"] == "trial":
            key = (r.get("trial_id"), r.get("attempt"))
            if r.get("action") == "start":
                if device_states and r.get("device_state") not in device_states:
                    continue
                tr = {"t0": t, "t1": None, "kind": "trial", "trial_id": r.get("trial_id"), "seat": r.get("label") or r.get("seat_id"),
                      "seat_id": r.get("seat_id"), "device_state": r.get("device_state")}
                out.append(tr)
                open_[key] = tr
            elif key in open_:
                tr = open_.pop(key)
                tr["t1"], tr["aborted"] = t, r.get("action") == "abort"
        elif r.get("state") in marker_states and not r.get("carried"):
            out.append({"t0": t, "t1": None, "kind": "marker", "state": r.get("state"), "seat": None})
    out.sort(key=lambda x: x["t0"])
    for i, tr in enumerate(out):
        nxt = out[i + 1]["t0"] if i + 1 < len(out) else None
        if tr["t1"] is None or (nxt is not None and tr["t1"] > nxt):
            tr["t1"] = nxt
    return out


def server_events(text: str) -> list[dict]:
    ev = []
    for ln in text.splitlines():
        i = ln.find("{")
        if i < 0:
            continue
        try:
            d = json.loads(ln[i:])
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("event") not in ("alert", "event_sent") or not d.get("ts"):
            continue
        ts = str(d["ts"])
        try:
            sec = calendar.timegm(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            continue
        ms = int(ts[20:23]) if len(ts) >= 23 and ts[19] == "." and ts[20:23].isdigit() else 0
        d["_t_ms"] = sec * 1000 + ms
        ev.append(d)
    ev.sort(key=lambda e: e["_t_ms"])
    return ev


def _seat_ok(e: dict, tr: dict):
    want = {str(x).lower() for x in (tr.get("seat"), tr.get("seat_id")) if x}
    if not want:
        return None
    return bool(want & {str(e.get(k) or "").lower() for k in ("seat_label", "seat_layout", "seat_fp")})


def latency(collect: list[dict], agent: list[dict] | None, events: list[dict], *, server_offset_ms: float = 0,
            marker_states=(), device_states=None, grace_s: float = 30.0, room_session: str | None = None) -> dict:
    cmp_ = compare(collect, agent) if agent else None
    off = (cmp_ or {}).get("offset_ms")
    notes = []
    if off is None:
        off = 0.0
        notes.append("수집↔게이트웨이 시계 차를 못 잼(--agent 없음 또는 겹침 없음) — 0 으로 가정")
    if not server_offset_ms:
        notes.append("서버↔노트북 시계 차 0 가정(wall_s 에 그 오차가 그대로 들어감, data_s 는 영향 없음)")
    ev = [e for e in events if not room_session or e.get("room_session_id") == room_session]
    for e in ev:
        e["_gw"] = e["_t_ms"] - server_offset_ms
    alerts = [e for e in ev if e["event"] == "alert" and e.get("kind") in ALERT_KINDS]
    conf = [e for e in ev if e["event"] == "event_sent" and e.get("loc_state") == "CONFIRMED"]
    trs = trials(collect, set(marker_states), set(device_states) if device_states else None)
    aborted = sum(1 for t in trs if t.get("aborted"))
    trs = [t for t in trs if not t.get("aborted")]
    if aborted:
        notes.append(f"취소한 시행 {aborted}개는 뺐음")
    rows, used = [], set()
    for tr in trs:
        t0 = tr["t0"] - off
        t1 = (tr["t1"] - off + grace_s * 1000) if tr["t1"] is not None else t0 + grace_s * 1000
        nxt = [x["t0"] - off for x in trs if x["t0"] > tr["t0"]]
        if nxt:
            t1 = min(t1, nxt[0])
        a = [e for e in alerts if t0 <= e["_gw"] < t1]
        c = [e for e in conf if t0 <= e["_gw"] < t1]
        used.update(id(e) for e in a)
        fa = a[0] if a else None
        fc = c[0] if c else None
        rows.append({"kind": tr["kind"], "trial_id": tr.get("trial_id"), "seat": tr.get("seat") or tr.get("state"),
                     "device_state": tr.get("device_state"),
                     "alert_wall_s": round((fa["_gw"] - t0) / 1000, 2) if fa else None,
                     "alert_data_s": round((fa["window_end_ms"] - t0) / 1000, 2) if fa and fa.get("window_end_ms") else None,
                     "alert_lag_ms": fa.get("lag_ms") if fa else None,
                     "confirm_wall_s": round((fc["_gw"] - t0) / 1000, 2) if fc else None,
                     "confirm_seat": (fc.get("seat_label") or fc.get("seat_layout")) if fc else None,
                     "confirm_ok": _seat_ok(fc, tr) if fc else None})
    # 시행 밖 경보(녹화 구간 안): 대조 세션이면 오경보 후보
    ts = [r["t_host_ms"] for r in collect if isinstance(r.get("t_host_ms"), (int, float))]
    span = (min(ts) - off, max(ts) - off) if ts else None
    outside = [e for e in alerts if id(e) not in used and span and span[0] <= e["_gw"] <= span[1]]
    hours = (span[1] - span[0]) / 3.6e6 if span else 0
    aw = [r["alert_wall_s"] for r in rows if r["alert_wall_s"] is not None]
    ad = [r["alert_data_s"] for r in rows if r["alert_data_s"] is not None]
    cw = [r["confirm_wall_s"] for r in rows if r["confirm_wall_s"] is not None]
    n = len(rows)
    summ = {"trials": n, "alerted": len(aw), "alert_wall_p50": _pct(aw, .5), "alert_wall_p90": _pct(aw, .9),
            "alert_wall_max": max(aw) if aw else None, "alert_data_p50": _pct(ad, .5),
            "alert_within_5s": round(sum(x <= 5 for x in aw) / n, 3) if n else None,
            "confirmed": len(cw), "confirm_wall_p50": _pct(cw, .5), "confirm_wall_p90": _pct(cw, .9),
            "confirm_ok_within_15s": round(sum(1 for r in rows if r["confirm_ok"] and r["confirm_wall_s"] <= 15) / n, 3)
            if n else None,
            "outside_alerts": len(outside), "outside_tracks": len({e.get("track_id") for e in outside}),
            "recording_hours": round(hours, 3),
            "outside_alerts_per_hour": round(len(outside) / hours, 2) if hours else None}
    return {"clock": {"collect_minus_gateway_ms": off, "server_offset_ms": server_offset_ms, "compare": cmp_},
            "summary": summ, "trials": rows, "notes": notes}


def _fmt(v):
    return "-" if v is None else v


def print_latency(res: dict) -> None:
    c = res["clock"]
    print(f"시계: 수집−게이트웨이 {c['collect_minus_gateway_ms']} ms · 서버−노트북 가정 {c['server_offset_ms']} ms")
    for n in res["notes"]:
        print(f"  주의: {n}")
    print("시행 | 자리/상태 | 경보 wall s | 경보 data s | lag ms | 확정 wall s | 확정 자리 | 맞음")
    for r in res["trials"]:
        print(" | ".join(str(_fmt(r[k])) for k in ("trial_id", "seat", "alert_wall_s", "alert_data_s", "alert_lag_ms",
                                                    "confirm_wall_s", "confirm_seat", "confirm_ok")))
    print("요약 " + json.dumps(res["summary"], ensure_ascii=False))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mirror", help="센서 프로그램 설정 mirror_to 켜기·끄기·보기")
    m.add_argument("action", choices=("on", "off", "status"))
    m.add_argument("--to", default=DEFAULT_MIRROR)
    m.add_argument("--config", help="sensor-agent.json (기본: %%APPDATA%%\\Signull, WSL 이면 /mnt/c/Users/*)")
    c = sub.add_parser("compare", help="수집 녹화와 센서 프로그램 기록이 같은 데이터그램을 받았는지·시계 차")
    c.add_argument("--collect", required=True)
    c.add_argument("--agent", required=True, nargs="+")
    lt = sub.add_parser("latency", help="시행 시작 → 분석기 첫 경보·첫 자리 확정 시간")
    lt.add_argument("--collect", required=True)
    lt.add_argument("--agent", nargs="+", help="같은 시간대 센서 프로그램 기록(시계 차 계산)")
    lt.add_argument("--server", required=True, help="glasses-analyzer 로그 파일(docker compose logs 출력 그대로) 또는 -")
    lt.add_argument("--server-offset-ms", type=float, default=0.0, help="서버 시계 − 노트북 시계(ms), 모르면 0")
    lt.add_argument("--marker", nargs="*", default=[], help="시행 시작으로 볼 상태 표시(marker) 이름들")
    lt.add_argument("--device-state", nargs="*", help="이 안경 상태의 trial 만")
    lt.add_argument("--grace-s", type=float, default=30.0, help="시행 끝 뒤 몇 초까지 그 시행의 경보로 볼지(다음 시행 전까지)")
    lt.add_argument("--room-session", help="이 room_session_id 사건만")
    lt.add_argument("--json", help="결과 JSON 저장 경로")
    a = ap.parse_args(argv)
    if a.cmd == "mirror":
        return mirror_cmd(a)
    collect = read_jsonl([a.collect])
    if a.cmd == "compare":
        print(json.dumps(compare(collect, read_jsonl(a.agent)), ensure_ascii=False, indent=1))
        return 0
    text = sys.stdin.read() if a.server == "-" else Path(a.server).read_text(encoding="utf-8", errors="replace")
    res = latency(collect, read_jsonl(a.agent) if a.agent else None, server_events(text),
                  server_offset_ms=a.server_offset_ms, marker_states=a.marker, device_states=a.device_state,
                  grace_s=a.grace_s, room_session=a.room_session)
    print_latency(res)
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
