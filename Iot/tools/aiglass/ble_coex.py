"""C5 Wi-Fi 엿듣기 + BLE 업링크 공존 실험(EXP-017) 수집·분석 — docs/planning/c5_ble_uplink.md 6절.

make ble-coex-run : config `ble_coex` 의 조건·순서·반복대로 센서(node_wifi 0.5.0-ble, USB)와 게이트웨이(node_gw, USB)를
                    조작하며 기록한다 → data/raw/<EXP>/ble_coex/<UTC>__<BLOCK>.jsonl
    - 기준 송신원(config ble_coex.ref_tokens — 연구실 소유 핫스팟)의 관측만 토큰째 기록한다.
    - 그 밖의 송신원은 창마다 개수만 기록한다(제3자 토큰·주소를 저장하지 않음). 토큰은 메모리에서 송신원 수 세기에만 쓴다.
    - 게이트웨이 데이터그램은 머리 정보(seq·boot_id·길이)와 그 안 관측의 시각 목록만 기록한다(내용 없음).
make ble-coex     : 기록 → 창별 지표(windows.csv) + 조건별 요약(summary.csv) + manifest → results/<EXP>/ble_coex/<기록>/
    - 놓침 비율 = 기준 송신원 관리 프레임 일련번호 공백 ÷ (받은 수 + 공백). 일련번호는 0–4095 순환, 같은 번호는 중복으로 뺀다.
      AP 의 일련번호는 같은 송신원의 다른 프레임과 번호를 나눠 쓸 수 있어(규격상 송신원 단위) 공백 = 놓친 비컨만은 아니다
      → 조건 사이 **비교**(OFF 대비 차이)에 쓴다.
    - 엿듣기 멈춘 시간 비율 = 창 안 upburst(paused) dur_ms 합 ÷ 창 길이.
    - 업링크: 데이터그램 seq 유실, 창 안 관측(USB) 대비 BLE 로 온 관측(시각 기준) 비율, 추가 지연(t_gw − t_dev 의 부팅별 최솟값 대비).
표준 라이브러리만 쓴다(직렬은 POSIX termios).
"""

from __future__ import annotations

import base64
import json
import os
import random
import select
import time
from pathlib import Path

from . import anonymize, net_udp
from .common import ROOT, ConfigError, build_manifest, rel, results_dir, utc_now, write_csv, write_json
from .datasets import DataError

SEQ_MOD = 4096


# ---------------------------------------------------------------- 지표 (순수 함수, 테스트 대상)
def seq_gaps(seqs: list[int]) -> dict:
    """도착 순서대로의 일련번호 목록 → 받은 수·공백·중복·역순.
    바로 앞과 같은 번호 = 중복(재전송), 앞으로 2048 이상 = 역순(늦게 온 프레임)으로 보고 공백에 넣지 않는다."""
    rx = missed = dup = back = 0
    prev = None
    for s in seqs:
        if prev is None:
            rx, prev = 1, s
            continue
        d = (s - prev) % SEQ_MOD
        if d == 0:
            dup += 1
            continue
        if d >= SEQ_MOD // 2:
            back += 1
            continue
        missed += d - 1
        rx += 1
        prev = s
    total = rx + missed
    return {"rx": rx, "missed": missed, "dup": dup, "back": back, "miss_ratio": (missed / total) if total else None}


def quantile(vals: list[float], q: float):
    if not vals:
        return None
    v = sorted(vals)
    return v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))]


def windows_from_records(recs: list[dict]) -> list[dict]:
    """기록 줄 → 창 목록(marker start~end). 각 창에 그 사이 기록을 붙인다(게이트웨이 데이터그램은 창 끝 + tail 까지)."""
    wins, cur = [], None
    for r in recs:
        if r.get("src") == "marker" and r.get("phase") == "start":
            cur = {"block": r.get("block"), "cond": r["cond"], "rep": r["rep"], "t0": r["t_host_ms"], "recs": []}
        elif r.get("src") == "marker" and r.get("phase") == "end" and cur:
            cur["t1"] = r["t_host_ms"]
            cur["tail_ms"] = r.get("tail_ms", 0)
            wins.append(cur)
            cur = None
        elif cur is not None:
            cur["recs"].append(r)
    # 끝난 창 뒤 tail 동안 온 데이터그램도 그 창에 넣는다
    by_t = [r for r in recs if r.get("src") == "gwdg"]
    others = [r for r in recs if r.get("src") == "other"]
    envs = [r for r in recs if r.get("src") == "env"]
    for w in wins:
        w["dgs"] = [r for r in by_t if w["t0"] <= r["t_host_ms"] <= w["t1"] + w["tail_ms"]]
        # 창 집계(other)는 창 끝 표시 앞이나 바로 뒤에 올 수 있다 → 같은 조건·회차이고 창 시작 뒤인 첫 줄
        env = [r for r in envs if r.get("cond") == w["cond"] and r.get("rep") == w["rep"] and r.get("t_host_ms", 0) <= w["t0"]]
        w["env_hotspot"] = env[-1]["hotspot"] if env else ""
        if not any(r.get("src") == "other" for r in w["recs"]):
            hit = next((r for r in others if r.get("cond") == w["cond"] and r.get("rep") == w["rep"]
                        and r.get("t_host_ms", 0) >= w["t0"]), None)
            if hit:
                w["recs"].append(hit)
    return wins


def window_metrics(w: dict, lat_base: dict) -> dict:
    dur_s = (w["t1"] - w["t0"]) / 1000
    sensor = [r["msg"] for r in w["recs"] if r.get("src") == "sensor"]
    ref = [m for m in sensor if m.get("type") == "obs" and m.get("wifi_seq") is not None]
    g = seq_gaps([int(m["wifi_seq"]) for m in sorted(ref, key=lambda m: m["t_dev_ms"])])
    bursts = [m for m in sensor if m.get("type") == "upburst"]
    gap_ms = sum(int(m.get("dur_ms", 0)) for m in bursts if m.get("paused"))
    other = [r for r in w["recs"] if r.get("src") == "other"]
    oth = other[-1] if other else {}
    row = {"block": w["block"], "condition_id": w["cond"], "rep": w["rep"], "dur_s": round(dur_s, 2),
           "env_hotspot": w.get("env_hotspot", ""),
           "ref_rx": g["rx"], "ref_missed": g["missed"], "ref_dup": g["dup"], "ref_back": g["back"],
           "miss_ratio": round(g["miss_ratio"], 4) if g["miss_ratio"] is not None else "",
           "gap_frac": round(gap_ms / 1000 / dur_s, 4) if dur_s else "",
           "n_burst": len(bursts),
           "other_obs_per_s": round(oth.get("n_obs", 0) / dur_s, 2) if dur_s else "",
           "other_beacon_per_s": round(oth.get("n_beacon", 0) / dur_s, 2) if dur_s else "",
           "other_src": oth.get("n_src", ""), "usb_obs": oth.get("n_obs_total", "")}
    dgs = w["dgs"]
    if dgs:
        tr = net_udp.SeqTracker()
        lat = []
        t_lo, t_hi = oth.get("t_dev_first"), oth.get("t_dev_last")
        ble_obs = 0
        for d in dgs:
            tr.add(net_udp.Datagram(d["oid"], d["boot_id"], d["seq"], 0, 0, 0, 0))
            if d.get("t_dev_last") is not None and d.get("t_gw_ms") is not None:
                off = d["t_gw_ms"] - d["t_dev_last"]
                lat.append(off - lat_base.get((d["oid"], d["boot_id"]), off))
            if t_lo is not None:
                ble_obs += sum(1 for t in d.get("obs_t", []) if t_lo <= t <= t_hi)
        s = tr.summary()
        row.update(n_dg=s["datagrams_received"], dg_lost=s["datagrams_lost"],
                   ble_obs_in_win=ble_obs if t_lo is not None else "",
                   delivery=round(ble_obs / oth["n_obs_total"], 4) if t_lo is not None and oth.get("n_obs_total") else "",
                   lat_extra_med_ms=quantile(lat, 0.5), lat_extra_p90_ms=quantile(lat, 0.9))
    gwl = [r["msg"] for r in w["recs"] if r.get("src") == "gw" and r["msg"].get("type") == "gwlink"]
    row["disc"] = sum(1 for m in gwl if m.get("event") == "disc")
    gws = [r["msg"] for r in w["recs"] if r.get("src") == "gw" and r["msg"].get("type") == "gw" and r["msg"].get("links")]
    row["link_rssi"] = gws[-1]["links"][0].get("rssi") if gws else ""
    return row


WIN_FIELDS = ["block", "condition_id", "rep", "dur_s", "env_hotspot", "ref_rx", "ref_missed", "ref_dup", "ref_back", "miss_ratio",
              "gap_frac", "n_burst", "other_obs_per_s", "other_beacon_per_s", "other_src", "usb_obs", "n_dg", "dg_lost",
              "ble_obs_in_win", "delivery", "lat_extra_med_ms", "lat_extra_p90_ms", "disc", "link_rssi"]
SUM_FIELDS = ["condition_id", "n", "miss_ratio_med", "miss_ratio_min", "miss_ratio_max", "miss_minus_off_pp",
              "gap_frac_med", "dg_lost_sum", "delivery_min", "lat_extra_p90_max_ms", "disc_sum", "other_obs_per_s_med"]


def summarize(rows: list[dict], baseline: str) -> list[dict]:
    out = []
    conds = []
    for r in rows:
        if r["condition_id"] not in conds:
            conds.append(r["condition_id"])
    base = [r["miss_ratio"] for r in rows if r["condition_id"] == baseline and r["miss_ratio"] != ""]
    base_med = quantile(base, 0.5)
    for c in conds:
        rs = [r for r in rows if r["condition_id"] == c]
        mr = [r["miss_ratio"] for r in rs if r["miss_ratio"] != ""]
        med = quantile(mr, 0.5)
        num = lambda k: [r[k] for r in rs if r.get(k) not in ("", None)]
        out.append({"condition_id": c, "n": len(rs), "miss_ratio_med": med,
                    "miss_ratio_min": min(mr) if mr else "", "miss_ratio_max": max(mr) if mr else "",
                    "miss_minus_off_pp": round((med - base_med) * 100, 2) if med is not None and base_med is not None else "",
                    "gap_frac_med": quantile(num("gap_frac"), 0.5),
                    "dg_lost_sum": sum(num("dg_lost")) if num("dg_lost") else "",
                    "delivery_min": min(num("delivery")) if num("delivery") else "",
                    "lat_extra_p90_max_ms": max(num("lat_extra_p90_ms")) if num("lat_extra_p90_ms") else "",
                    "disc_sum": sum(num("disc")), "other_obs_per_s_med": quantile(num("other_obs_per_s"), 0.5)})
    return out


def analyze(cfg: dict, files: list[str]) -> Path:
    bc = cfg.get("ble_coex")
    if not bc:
        raise ConfigError("config 에 ble_coex 항목이 없습니다 (docs/planning/c5_ble_uplink.md 6절, EXP-017 config 참고)")
    recs, paths = [], []
    for f in files:
        p = Path(f) if Path(f).is_absolute() else ROOT / f
        if not p.exists():
            raise DataError(f"기록 파일이 없습니다: {f} — data/raw/{cfg['experiment_id']}/ble_coex/*.jsonl 를 주세요")
        paths.append(p)
        with open(p, encoding="utf-8") as fh:
            recs += [json.loads(ln) for ln in fh if ln.strip()]
    lat_base: dict = {}
    for r in recs:
        if r.get("src") == "gwdg" and r.get("t_dev_last") is not None and r.get("t_gw_ms") is not None:
            k = (r["oid"], r["boot_id"])
            lat_base[k] = min(lat_base.get(k, 10 ** 15), r["t_gw_ms"] - r["t_dev_last"])
    rows = [window_metrics(w, lat_base) for w in windows_from_records(recs)]
    if not rows:
        raise DataError("기록에 측정 창(marker start/end)이 없습니다")
    summ = summarize(rows, bc.get("baseline", "OFF"))
    now = utc_now()
    out = results_dir(cfg["experiment_id"]) / "ble_coex" / (paths[0].stem if len(paths) == 1 else f"{paths[0].stem}__+{len(paths) - 1}")
    out.mkdir(parents=True, exist_ok=True)
    outs = [write_csv(out / "windows.csv", rows, WIN_FIELDS), write_csv(out / "summary.csv", summ, SUM_FIELDS)]
    write_json(out / "run_manifest.json", build_manifest("ble-coex", cfg, now, {p.name: p for p in paths}, outs))
    print(f"창 {len(rows)}개 → {rel(out)}")
    for s in summ:
        print(f"  {s['condition_id']:10s} n={s['n']} 놓침 중앙값 {s['miss_ratio_med']} (OFF 대비 {s['miss_minus_off_pp']} %p) "
              f"멈춤 {s['gap_frac_med']} 유실 {s['dg_lost_sum']} 전달 최소 {s['delivery_min']} 끊김 {s['disc_sum']}")
    return out


# ---------------------------------------------------------------- 수집
class _Port:
    def __init__(self, path: str):
        import termios
        import tty
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
        except OSError as e:
            raise ConfigError(f"포트 {path} 를 열 수 없습니다: {e} — usbipd 로 WSL 에 붙였는지, 다른 프로그램이 쓰는지 확인") from e
        tty.setraw(self.fd)
        termios.tcflush(self.fd, termios.TCIFLUSH)
        self.buf = b""
        self.path = path

    def write(self, line: str) -> None:
        os.write(self.fd, (line + "\n").encode())

    def close(self) -> None:
        os.close(self.fd)


class _Collector:
    def __init__(self, sensor: _Port, gw: _Port | None, out, ref: set[str]):
        self.s, self.g, self.out, self.ref = sensor, gw, out, ref
        self.win = None  # 창 집계(다른 송신원)
        self.ready_t = None

    def rec(self, obj: dict) -> None:
        obj.setdefault("t_host_ms", int(time.time() * 1000))
        self.out.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def pump(self, sec: float) -> None:
        end = time.time() + sec
        ports = [p for p in (self.s, self.g) if p]
        while time.time() < end:
            r, _, _ = select.select([p.fd for p in ports], [], [], 0.05)
            for p in ports:
                if p.fd not in r:
                    continue
                p.buf += os.read(p.fd, 65536)
                *lines, p.buf = p.buf.split(b"\n")
                for ln in lines:
                    try:
                        m = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(m, dict):
                        self.on_msg(p is self.s, m)

    def on_msg(self, from_sensor: bool, m: dict) -> None:
        t = m.get("type")
        if from_sensor:
            if t == "obs":
                tok = m.get("device_token")
                if self.win is not None:
                    w = self.win
                    w["n_obs_total"] += 1
                    td = int(m.get("t_dev_ms", 0))
                    w["t_dev_first"] = td if w["t_dev_first"] is None else w["t_dev_first"]
                    w["t_dev_last"] = td
                if tok in self.ref:
                    self.rec({"src": "sensor", "msg": m})
                elif self.win is not None:
                    self.win["n_obs"] += 1
                    self.win["srcs"].add(tok)
                    if m.get("wifi_frame_subtype") == "beacon":
                        self.win["n_beacon"] += 1
                return
            self.rec({"src": "sensor", "msg": m})
            return
        if t == "dg":
            try:
                d = net_udp.parse(base64.b64decode(m.get("b64", "")))
            except (ValueError, net_udp.DatagramError):
                self.rec({"src": "gwbad"})
                return
            ts = [int(x["t_dev_ms"]) for x in d.messages if x.get("t_dev_ms") is not None]
            self.rec({"src": "gwdg", "oid": d.observer_id, "boot_id": d.boot_id, "seq": d.seq, "wire_len": d.wire_len,
                      "raw_len": d.raw_len, "t_gw_ms": m.get("t_gw_ms"), "t_dev_last": max(ts) if ts else None,
                      "obs_t": [int(x["t_dev_ms"]) for x in d.messages if x.get("type") == "obs"]})
            return
        if t == "gwlink" and m.get("event") == "ready":
            self.ready_t = time.time()
        self.rec({"src": "gw", "msg": m})

    def cmd(self, port: _Port, line: str, log: bool = True) -> None:
        port.write(line)
        if log:
            self.rec({"src": "host_cmd", "port": port.path, "cmd": line})
        self.pump(0.5)

    def start_window(self) -> None:
        self.win = {"n_obs": 0, "n_beacon": 0, "srcs": set(), "n_obs_total": 0, "t_dev_first": None, "t_dev_last": None}

    def end_window(self, cond: str, rep) -> None:
        w, self.win = self.win, None
        self.rec({"src": "other", "cond": cond, "rep": rep, "n_obs": w["n_obs"], "n_beacon": w["n_beacon"],
                  "n_src": len(w["srcs"]), "n_obs_total": w["n_obs_total"], "t_dev_first": w["t_dev_first"],
                  "t_dev_last": w["t_dev_last"]})
        w["srcs"].clear()


def windows_hotspot_state() -> str:
    """Windows 모바일 핫스팟 상태(On/Off/…) — 기준 신호가 핫스팟일 때 창마다 기록한다(WSL2 의 powershell.exe)."""
    import subprocess
    ps = ("$p=[Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]"
          "::GetInternetConnectionProfile(); $m=[Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,"
          "Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($p); "
          "'' + $m.TetheringOperationalState")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=20)
        return (r.stdout.strip().splitlines() or ["?"])[-1].strip()
    except (OSError, subprocess.TimeoutExpired):
        return "?"


def collect(cfg: dict, sensor_port: str, gw_port: str | None, block: str) -> Path:
    bc = cfg.get("ble_coex")
    if not bc:
        raise ConfigError("config 에 ble_coex 항목이 없습니다")
    blocks = bc.get("blocks", {})
    if block not in blocks:
        raise ConfigError(f"BLOCK={block} 이 config ble_coex.blocks 에 없습니다. 있는 것: {', '.join(blocks)}")
    bk = blocks[block]
    conds = {c["id"]: c for c in bc["conditions"]}
    order_ids = bk["conditions"]
    for cid in order_ids:
        if cid not in conds:
            raise ConfigError(f"블록 {block} 의 조건 {cid} 가 ble_coex.conditions 에 없습니다")
    ref = {t.lower() for t in bc.get("ref_tokens", [])}
    if not ref:
        raise ConfigError("ble_coex.ref_tokens(기준 송신원 토큰)가 비었습니다 — 사전 점검으로 핫스팟 토큰을 넣으세요")
    reps, dur, settle, tail = int(bk["reps"]), float(bc["duration_s"]), float(bc["settle_s"]), float(bc["tail_s"])
    rnd = random.Random(int(bc.get("seed", 0)) + sum(map(ord, block)))
    key, _ = anonymize.load_or_create_key(cfg["experiment_id"])
    now = utc_now()
    out_dir = ROOT / "data" / "raw" / cfg["experiment_id"] / "ble_coex"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{now.strftime('%Y%m%dT%H%M%SZ')}__{block}.jsonl"
    S = _Port(sensor_port)
    G = _Port(gw_port) if gw_port else None
    with open(path, "w", encoding="utf-8") as fh:
        c = _Collector(S, G, fh, ref)
        schedule = []
        for r in range(1, reps + 1):
            ids = list(order_ids)
            if bk.get("shuffle", True):
                rnd.shuffle(ids)
            schedule += [(cid, r) for cid in ids]
        c.rec({"src": "header", "experiment_id": cfg["experiment_id"], "data_status": cfg.get("data_status"),
               "block": block, "started_utc": now.isoformat(), "sensor_port": sensor_port, "gw_port": gw_port,
               "channel": bc["channel"], "duration_s": dur, "settle_s": settle, "tail_s": tail,
               "ref_tokens": sorted(ref), "schedule": schedule,
               "note": "기준 송신원 외 관측은 창별 개수만(토큰 저장 안 함)"})
        c.pump(0.5)
        for line in ("STOP", "CH %d" % bc["channel"], "FILTER ALL", "DSUM OFF", "TRAFFIC OFF",
                     f"UPBATCH {bc.get('batch_ms', 1000)}", f"UPZ {bc.get('upz', 'ON')}"):
            c.cmd(S, line)
        c.cmd(S, "KEY " + key.hex(), log=False)  # 키는 기록하지 않음
        c.cmd(S, "START")
        if G:
            c.cmd(G, "STOP")
        print(f"[{block}] {len(schedule)} 창 × {dur:.0f} s → {rel(path)}", flush=True)
        for cid, rep in schedule:
            cd = conds[cid]
            up, mode, itvl = cd.get("up"), cd.get("mode", "AUTO"), cd.get("itvl_ms")
            if up:
                c.cmd(S, f"UP {up}")
                c.cmd(S, f"UPMODE {mode}")
            if G:
                c.cmd(G, "STOP")
                if up in ("IDLE", "ON") and itvl:
                    c.pump(1.0)
                    c.cmd(G, f"GWITVL {int(itvl)}")
                    c.ready_t = None
                    c.cmd(G, "START")
                    t = time.time()
                    while c.ready_t is None and time.time() - t < 15:
                        c.pump(0.5)
                    if c.ready_t is None:
                        print(f"  ⚠ {cid} #{rep}: 게이트웨이 연결 준비가 15 s 안에 안 됨", flush=True)
            c.pump(settle)
            if bc.get("check_windows_hotspot"):
                st = windows_hotspot_state()
                c.rec({"src": "env", "hotspot": st, "cond": cid, "rep": rep})
                if st != "On":
                    print(f"  ⚠ {cid} #{rep}: 핫스팟 상태 {st} (이 창은 분석에서 표시됨)", flush=True)
            c.start_window()
            c.rec({"src": "marker", "phase": "start", "block": block, "cond": cid, "rep": rep})
            c.pump(dur)
            c.end_window(cid, rep)  # 창 집계를 창 끝 표시 앞에 쓴다
            c.rec({"src": "marker", "phase": "end", "block": block, "cond": cid, "rep": rep, "tail_ms": int(tail * 1000)})
            c.pump(tail)
            print(f"  {cid:10s} #{rep} 끝", flush=True)
        if G:
            c.cmd(G, "STOP")
        c.cmd(S, "STOP")
    S.close()
    if G:
        G.close()
    print(f"기록 → {rel(path)}")
    return path
