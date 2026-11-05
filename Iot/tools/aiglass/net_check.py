"""여러 Wi-Fi 센서 동시 수신 검증 지표: `make live` 기록(JSONL)만으로 센서별·전체 지표를 계산한다.

입력 줄: src "session"(머리줄), "node"(노드 메시지, 선택 필드 port·boot_id), "dgram"(UDP 머리말: observer_id,
boot_id, seq, wire_len), "udp_stats"(5 s 누적, q_delay_ms_*·_bad), "health"·"pin"·"marker".
지표 정의는 knowledge/metrics.md "다중 센서 수신 검증" 절과 같다. 요약:

- 관측 전달률 = 받은 obs 수 ÷ 같은 hb 구간의 hb n_out 증가분. 구간은 (observer, 부팅)마다 첫 hb ~ 끝 hb.
  끝 hb = 그 부팅에서 받은 obs 의 최대 기기 시각 − 여유(= hb net_batch_ms + config net_check.end_margin_extra_s)
  이하인 마지막 hb (묶음이 아직 안 온 마지막 구간을 빼기 위함). obs 는 기기 시각 t_dev_ms 가 (시작 hb, 끝 hb] 인 것.
  큐에서 hb 경계를 넘는 obs 가 있어 1 을 조금 넘을 수 있다(양 끝 효과가 대체로 상쇄).
- 부팅 구분: 기록 줄 boot_id(UDP) 가 있으면 그것, 없으면 기기 시각이 이전 최대보다 REBOOT_JUMP_MS 넘게 되감기면 새 부팅.
- 데이터그램 유실률 = seq 공백 ÷ (받은 수 + 공백), (observer, boot_id) 마다 세고 합친다. 중복·순서 바뀜 따로.
  늦게 온 번호는 공백에서 뺀다(net_udp.SeqTracker 와 같은 규칙). dgram 줄이 없으면 빈칸.
- 가용률 = online 시간 ÷ 시행 시간. 시행 = 머리줄 시각 ~ 파일 마지막 줄 시각. 수신 시각 사이 간격 g 마다
  online = min(g, stale_s), stale = g 중 stale_s~offline_s, offline = max(0, g − offline_s). 시작 시각을 가상 수신으로 둔다.
  오프라인 횟수 = offline_s 를 넘는 간격 수, 최장 오프라인 = max(g − offline_s).
- 재부팅 = 부팅 수 − 1. 끊김 = 오프라인 횟수(online/stale → offline 전이).
- 도착 지연 = 수신 시각 − 정렬된 기기 시각. 정렬 오프셋 = (observer, 부팅)마다 (수신 − 기기 시각)의 최솟값(ClockAligner 와 같음)
  → 가장 빨리 온 관측 대비 추가 지연(≥ 0). 중앙값·p90·최대(s), p90 ÷ 묶음 주기. 시계 표류는 보정하지 않는다.
- 처리량 = 수 ÷ 시행 시간: obs/s, dgram/s, B/s(dgram wire_len 합, UDP 만), 보드가 센 송신 B/s(hb b_tx 증가분 ÷ 기기 시간).
- 보드 안 손실 = hb n_drop·n_net_drop·n_usb_drop·n_retry·n_early 증가분(부팅마다 첫→끝 hb, 합), heap_min = net 줄 최솟값.
- 동시 관측률: 기준 송신원(config net_check.reference: company_ids·tokens) obs 를 정렬 시각으로 coobs_window_s 칸에 넣고
  칸마다 본 센서 수의 분포, "모든 센서가 본 칸 비율" = 센서 수 N 개 모두 본 칸 ÷ 전체 칸(시행 안 완전한 칸).
- 수신기 부하: udp_stats 의 q_delay_ms_max 최댓값·q_delay_ms_med 중앙값, _bad(해석 실패 데이터그램) 마지막 값, dgram bad_lines 합.

값이 없으면(분모 0, 해당 줄 없음) 빈칸. 원본 주소·내용은 다루지 않는다(토큰·카운터만).
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .common import (SYNTHETIC_BANNER, ConfigError, build_manifest, is_synthetic, rel, resolve, results_dir,
                     utc_now, write_csv, write_json)
from .datasets import DataError
from .live import REBOOT_JUMP_MS
from .live_health import health_settings
from .metrics import quantile
from .svg import grouped_bar_chart

HB_COUNTERS = ("n_drop", "n_net_drop", "n_usb_drop", "n_retry", "n_early")
SENSOR_FIELDS = (["observer_id", "conn", "fw", "net_proto", "duration_s", "n_obs", "n_boots", "reboots",
                  "obs_received_in_hb", "n_out_delta", "obs_delivery",
                  "dgram_received", "dgram_lost", "dgram_duplicate", "dgram_reordered", "dgram_loss",
                  "online_s", "stale_s", "offline_s", "availability", "offline_count", "longest_offline_s", "max_gap_s",
                  "delay_median_s", "delay_p90_s", "delay_max_s", "batch_s", "delay_p90_over_batch",
                  "obs_per_s", "dgram_per_s", "bytes_per_s", "board_b_tx_per_s"]
                 + [f"d_{k}" for k in HB_COUNTERS]
                 + ["heap_min", "ref_obs", "ref_per_s", "ref_window_hit_ratio",
                    "q_delay_ms_med", "q_delay_ms_max", "recovery_s"])
BOOT_FIELDS = ["observer_id", "boot", "boot_id", "hb_start_t_dev_ms", "hb_end_t_dev_ms", "obs_received", "n_out_delta",
               "obs_delivery", "n_hb", "margin_ms"]
OFFLINE_FIELDS = ["observer_id", "start_s", "end_s", "offline_s"]
COOBS_FIELDS = ["n_sensors_seen", "n_windows", "ratio"]
COMPARE_FIELDS = ["file", "n_sensors", "obs_delivery", "dgram_loss", "availability", "delay_p90_s",
                  "coobs_all_ratio", "obs_per_s", "bytes_per_s", "receiver_bad", "q_delay_ms_max"]


def check_settings(cfg: dict) -> dict:
    """config live.health(상태 기준) + net_check(기준 송신원, 끝 여유). 없으면 고칠 방법을 담은 ConfigError."""
    h = health_settings(cfg.get("live", {}))
    if h is None:
        raise ConfigError("config live.health 가 없습니다. 예: \"live\": {\"health\": {\"stale_s\": 3, \"offline_s\": 10, "
                          "\"window_s\": 10, \"coobs_window_s\": 1}} — 실측 전 시작값(G-17)")
    nc = cfg.get("net_check")
    if not isinstance(nc, dict) or "reference" not in nc or "end_margin_extra_s" not in nc:
        raise ConfigError("config net_check 가 필요합니다. 예: \"net_check\": {\"reference\": {\"company_ids\": [\"0xFFFF\"], "
                          "\"tokens\": []}, \"end_margin_extra_s\": 0.5, \"batch_ms_default\": 1000}")
    ref = nc["reference"]
    return {**h, "ref_cids": [c.upper().replace("0X", "0x") for c in ref.get("company_ids", [])],
            "ref_tokens": [t.lower() for t in ref.get("tokens", [])],
            "end_margin_extra_ms": float(nc["end_margin_extra_s"]) * 1000,
            "batch_ms_default": float(nc["batch_ms_default"]) if nc.get("batch_ms_default") is not None else None,
            "restore_state": nc.get("restore_state")}


def load_record(path: Path) -> dict:
    out = {"header": None, "node": [], "dgram": [], "udp_stats": [], "health": [], "pin": [], "marker": [],
           "t_end": None}
    with path.open(encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except json.JSONDecodeError as e:
                raise DataError(f"{rel(path)}:{i} JSON 오류 ({e})") from e
            src = rec.get("src")
            t = rec.get("t_host_ms")
            if isinstance(t, (int, float)):
                out["t_end"] = t if out["t_end"] is None else max(out["t_end"], t)
            if src == "session":
                out["header"] = rec
            elif src in out and isinstance(out[src], list):
                out[src].append(rec)
    if not out["header"]:
        raise DataError(f"{rel(path)}: 세션 머리줄(src=session)이 없습니다. make live 로 녹화한 기록인지 확인하세요")
    return out


def is_ref(msg: dict, s: dict) -> bool:
    cid = str(msg.get("ble_company_id") or "").upper().replace("0X", "0x")
    return (bool(cid) and cid in s["ref_cids"]) or str(msg.get("device_token") or "").lower() in s["ref_tokens"]


def split_boots(msgs: list[dict]) -> list[list[dict]]:
    """한 observer 의 node 줄(기록 순서) → 부팅별 목록. boot_id 가 있으면 그것, 없으면 기기 시각 되감김."""
    boots: list[list[dict]] = []
    cur_id, max_t = object(), None
    for r in msgs:
        bid = r.get("boot_id")
        t = r["msg"].get("t_dev_ms")
        new = False
        if bid is not None:
            new = bid != cur_id
        elif isinstance(t, (int, float)) and max_t is not None and t < max_t - REBOOT_JUMP_MS:
            new = True
        if new or not boots:
            boots.append([])
            cur_id, max_t = bid, None
        boots[-1].append(r)
        if isinstance(t, (int, float)):
            max_t = t if max_t is None else max(max_t, t)
    return boots


def gaps_availability(times: list[float], t0: float, t1: float, stale_s: float, offline_s: float) -> dict:
    """수신 시각(ms) → online/stale/offline 시간(s)과 오프라인 구간. 시작 t0 를 가상 수신으로 둔다."""
    pts = [t0] + sorted(t for t in times if t0 <= t <= t1) + [t1]
    on = st = off = 0.0
    episodes, max_gap = [], 0.0
    for a, b in zip(pts, pts[1:]):
        g = (b - a) / 1000
        max_gap = max(max_gap, g)
        on += min(g, stale_s)
        st += min(max(g - stale_s, 0.0), offline_s - stale_s)
        if g > offline_s:
            off += g - offline_s
            episodes.append({"start_s": (a - t0) / 1000 + offline_s, "end_s": (b - t0) / 1000, "offline_s": g - offline_s})
    T = (t1 - t0) / 1000
    return {"online_s": on, "stale_s": st, "offline_s": off, "availability": on / T if T > 0 else None,
            "offline_count": len(episodes), "longest_offline_s": max((e["offline_s"] for e in episodes), default=0.0),
            "max_gap_s": max_gap, "episodes": episodes}


def seq_stats(dgrams: list[dict]) -> dict:
    """dgram 줄(기록 순서) → 받은 수·유실·중복·순서 바뀜 ((observer, boot_id) 별 net_udp.SeqTracker 규칙)."""
    st = {"received": 0, "lost": 0, "duplicate": 0, "reordered": 0}
    nxt: dict = {}
    seen: dict = defaultdict(set)
    for d in dgrams:
        key, seq = (d["observer_id"], d["boot_id"]), d["seq"]
        if seq in seen[key]:
            st["duplicate"] += 1
            continue
        seen[key].add(seq)
        st["received"] += 1
        n = nxt.get(key)
        if n is None or seq == n:
            nxt[key] = seq + 1
        elif seq > n:
            st["lost"] += seq - n
            nxt[key] = seq + 1
        else:
            st["reordered"] += 1
            st["lost"] -= 1
    tot = st["received"] + st["lost"]
    st["loss"] = st["lost"] / tot if tot else None
    return st


def boot_delivery(boot: list[dict], s: dict) -> dict:
    """부팅 하나의 관측 전달률 (정의는 모듈 설명)."""
    hbs = sorted((r["msg"] for r in boot if r["msg"].get("type") == "hb"
                  and isinstance(r["msg"].get("n_out"), (int, float)) and isinstance(r["msg"].get("t_dev_ms"), (int, float))),
                 key=lambda m: m["t_dev_ms"])
    obs_t = [r["msg"]["t_dev_ms"] for r in boot if r["msg"].get("type") == "obs"
             and isinstance(r["msg"].get("t_dev_ms"), (int, float))]
    batch = next((m.get("net_batch_ms") for m in reversed(hbs) if m.get("net_batch_ms")), None) or s["batch_ms_default"] or 0
    margin = batch + s["end_margin_extra_ms"]
    out = {"n_hb": len(hbs), "margin_ms": margin, "batch_ms": batch or None, "hb_start_t_dev_ms": None,
           "hb_end_t_dev_ms": None, "obs_received": None, "n_out_delta": None, "obs_delivery": None}
    if len(hbs) < 2 or not obs_t:
        return out
    t_last = max(obs_t)
    ends = [m for m in hbs[1:] if m["t_dev_ms"] <= t_last - margin]
    if not ends:
        return out
    a, b = hbs[0], ends[-1]
    got = sum(1 for t in obs_t if a["t_dev_ms"] < t <= b["t_dev_ms"])
    exp = b["n_out"] - a["n_out"]
    out.update(hb_start_t_dev_ms=a["t_dev_ms"], hb_end_t_dev_ms=b["t_dev_ms"], obs_received=got, n_out_delta=exp,
               obs_delivery=got / exp if exp > 0 else None)
    return out


def counter_deltas(boot: list[dict]) -> dict:
    hbs = sorted((r["msg"] for r in boot if r["msg"].get("type") == "hb" and isinstance(r["msg"].get("t_dev_ms"), (int, float))),
                 key=lambda m: m["t_dev_ms"])
    out = {}
    for k in HB_COUNTERS + ("b_tx",):
        vals = [m[k] for m in hbs if isinstance(m.get(k), (int, float))]
        out[k] = (vals[-1] - vals[0]) if len(vals) >= 2 else None
    tv = [m["t_dev_ms"] for m in hbs if isinstance(m.get("b_tx"), (int, float))]
    out["b_tx_dt_s"] = (tv[-1] - tv[0]) / 1000 if len(tv) >= 2 else None
    return out


def _sum(vals):
    v = [x for x in vals if x is not None]
    return sum(v) if v else None


def analyze(rec: dict, s: dict) -> dict:
    """기록 하나 → 센서별 행, 부팅 행, 오프라인 구간, 동시 관측 분포, 전체 행."""
    t0, t1 = rec["header"]["t_host_ms"], rec["t_end"]
    T = (t1 - t0) / 1000
    by_obs: dict[str, list[dict]] = defaultdict(list)
    for r in rec["node"]:
        oid = str(r.get("msg", {}).get("observer_id") or "")
        if oid:
            by_obs[oid].append(r)
    dg_by: dict[str, list[dict]] = defaultdict(list)
    for d in rec["dgram"]:
        dg_by[d["observer_id"]].append(d)
    stats_by: dict[str, list[dict]] = defaultdict(list)
    bad_last = None
    for u in rec["udp_stats"]:
        for oid, v in u.get("udp", {}).items():
            if oid == "_bad":
                bad_last = v
            elif isinstance(v, dict):
                stats_by[oid].append(v)
    sensors = sorted(set(by_obs) | set(dg_by))
    rows, boot_rows, offline_rows = [], [], []
    ref_bins: dict[str, set] = {}
    w_ms = s["coobs_window_s"] * 1000
    n_win = int((t1 - t0) // w_ms) if w_ms > 0 else 0
    for oid in sensors:
        msgs = by_obs.get(oid, [])
        boots = split_boots(msgs) if msgs else []
        row = {"observer_id": oid, "duration_s": T, "n_boots": len(boots) or None,
               "reboots": max(len(boots) - 1, 0) if boots else None}
        ports = [r.get("port") for r in msgs if r.get("port")]
        if ports:
            p = ports[-1]
            row["conn"] = "udp" if p.startswith("udp:") else "tcp" if p.startswith("tcp:") else "usb"
        elif dg_by.get(oid):
            row["conn"] = "udp"
        row["fw"] = next((r["msg"].get("fw") for r in reversed(msgs) if r["msg"].get("type") == "hello"), None)
        row["net_proto"] = next((r["msg"].get("net_proto") for r in reversed(msgs)
                                 if r["msg"].get("type") == "hb" and r["msg"].get("net_proto")), None)
        if dg_by.get(oid):  # UDP: dgram 의 boot_id 수가 더 정확(관측 없이 hb 만 온 부팅 포함)
            ids = list(dict.fromkeys(d["boot_id"] for d in dg_by[oid]))
            row["n_boots"], row["reboots"] = len(ids), len(ids) - 1
        # 전달률·지연·카운터 (부팅별)
        got = exp = 0
        delays, deltas, batches, btx, btx_dt = [], defaultdict(list), [], [], []
        for bi, boot in enumerate(boots):
            bd = boot_delivery(boot, s)
            boot_rows.append({"observer_id": oid, "boot": bi, "boot_id": boot[0].get("boot_id"), **bd})
            if bd["obs_delivery"] is not None or (bd["n_out_delta"] == 0 and bd["obs_received"] is not None):
                got += bd["obs_received"]
                exp += bd["n_out_delta"]
            if bd["batch_ms"]:
                batches.append(bd["batch_ms"])
            obs = [r for r in boot if r["msg"].get("type") == "obs" and isinstance(r["msg"].get("t_dev_ms"), (int, float))]
            if obs:
                off = min(r["t_host_ms"] - r["msg"]["t_dev_ms"] for r in obs)
                delays += [(r["t_host_ms"] - r["msg"]["t_dev_ms"] - off) / 1000 for r in obs]
                for r in obs:  # 동시 관측 칸 (정렬 시각)
                    if is_ref(r["msg"], s):
                        k = int((r["msg"]["t_dev_ms"] + off - t0) // w_ms)
                        if 0 <= k < n_win:
                            ref_bins.setdefault(oid, set()).add(k)
            cd = counter_deltas(boot)
            for k in HB_COUNTERS:
                deltas[k].append(cd[k])
            btx.append(cd["b_tx"])
            btx_dt.append(cd["b_tx_dt_s"])
        row["obs_received_in_hb"] = got if exp or got else None
        row["n_out_delta"] = exp if exp or got else None
        row["obs_delivery"] = got / exp if exp > 0 else None
        for k in HB_COUNTERS:
            row[f"d_{k}"] = _sum(deltas[k])
        bsum, dtsum = _sum(btx), _sum(btx_dt)
        row["board_b_tx_per_s"] = bsum / dtsum if bsum is not None and dtsum else None
        dl = sorted(delays)
        row["delay_median_s"], row["delay_p90_s"] = quantile(dl, 0.5), quantile(dl, 0.9)
        row["delay_max_s"] = dl[-1] if dl else None
        row["batch_s"] = (max(batches) / 1000) if batches else (s["batch_ms_default"] / 1000 if s["batch_ms_default"] else None)
        row["delay_p90_over_batch"] = row["delay_p90_s"] / row["batch_s"] if dl and row["batch_s"] else None
        # 데이터그램
        if dg_by.get(oid):
            st = seq_stats(dg_by[oid])
            row.update(dgram_received=st["received"], dgram_lost=st["lost"], dgram_duplicate=st["duplicate"],
                       dgram_reordered=st["reordered"], dgram_loss=st["loss"])
            row["dgram_per_s"] = st["received"] / T if T > 0 else None
            row["bytes_per_s"] = sum(d.get("wire_len", 0) for d in dg_by[oid]) / T if T > 0 else None
        # 가용률 (node 줄 + dgram 수신 시각)
        times = [r["t_host_ms"] for r in msgs] + [d["t_host_ms"] for d in dg_by.get(oid, [])]
        av = gaps_availability(times, t0, t1, s["stale_s"], s["offline_s"])
        offline_rows += [{"observer_id": oid, **e} for e in av.pop("episodes")]
        row.update(av)
        n_obs = sum(1 for r in msgs if r["msg"].get("type") == "obs")
        row["n_obs"] = n_obs
        row["obs_per_s"] = n_obs / T if T > 0 else None
        heaps = [r["msg"]["heap_min"] for r in msgs if r["msg"].get("type") == "net"
                 and isinstance(r["msg"].get("heap_min"), (int, float))]
        row["heap_min"] = min(heaps) if heaps else None
        n_ref = sum(1 for r in msgs if r["msg"].get("type") == "obs" and is_ref(r["msg"], s))
        row["ref_obs"] = n_ref
        row["ref_per_s"] = n_ref / T if T > 0 else None
        row["ref_window_hit_ratio"] = len(ref_bins.get(oid, ())) / n_win if n_win else None
        qmed = sorted(v["q_delay_ms_med"] for v in stats_by.get(oid, []) if v.get("q_delay_ms_med") is not None)
        qmax = [v["q_delay_ms_max"] for v in stats_by.get(oid, []) if v.get("q_delay_ms_max") is not None]
        row["q_delay_ms_med"] = quantile(qmed, 0.5)
        row["q_delay_ms_max"] = max(qmax) if qmax else None
        # 링크 복구: restore_state 표시 뒤 그 센서에서 처음 받은 시각까지(s), 표시가 여러 번이면 최댓값. 못 받으면 빈칸
        rec_s = []
        for m in rec["marker"]:
            if s["restore_state"] and m.get("state") == s["restore_state"]:
                after = [t for t in times if t >= m["t_host_ms"]]
                rec_s.append((min(after) - m["t_host_ms"]) / 1000 if after else None)
        row["recovery_s"] = None if not rec_s or None in rec_s else max(rec_s)
        rows.append(row)
    # 동시 관측 분포
    N = len(sensors)
    dist = [0] * (N + 1)
    for k in range(n_win):
        dist[sum(1 for oid in sensors if k in ref_bins.get(oid, ()))] += 1
    coobs = [{"n_sensors_seen": c, "n_windows": dist[c], "ratio": dist[c] / n_win if n_win else None} for c in range(N + 1)]
    # 전체 행
    tot = {"observer_id": "ALL", "duration_s": T, "conn": "", "n_obs": sum(r["n_obs"] for r in rows)}
    g, e = _sum(r.get("obs_received_in_hb") for r in rows), _sum(r.get("n_out_delta") for r in rows)
    tot.update(obs_received_in_hb=g, n_out_delta=e, obs_delivery=g / e if e else None)
    dr, dlst = _sum(r.get("dgram_received") for r in rows), _sum(r.get("dgram_lost") for r in rows)
    tot.update(dgram_received=dr, dgram_lost=dlst, dgram_duplicate=_sum(r.get("dgram_duplicate") for r in rows),
               dgram_reordered=_sum(r.get("dgram_reordered") for r in rows),
               dgram_loss=dlst / (dr + dlst) if dr is not None and (dr + dlst) else None)
    for k in ("online_s", "stale_s", "offline_s", "offline_count", "reboots", "n_obs") + tuple(f"d_{c}" for c in HB_COUNTERS):
        tot[k] = _sum(r.get(k) for r in rows)
    tot["availability"] = tot["online_s"] / (T * N) if N and T > 0 else None
    tot["longest_offline_s"] = max((r["longest_offline_s"] for r in rows), default=None)
    for k in ("obs_per_s", "dgram_per_s", "bytes_per_s", "board_b_tx_per_s", "ref_per_s"):
        tot[k] = _sum(r.get(k) for r in rows)
    tot["delay_p90_s"] = max((r["delay_p90_s"] for r in rows if r.get("delay_p90_s") is not None), default=None)
    tot["delay_max_s"] = max((r["delay_max_s"] for r in rows if r.get("delay_max_s") is not None), default=None)
    tot["q_delay_ms_max"] = max((r["q_delay_ms_max"] for r in rows if r.get("q_delay_ms_max") is not None), default=None)
    tot["heap_min"] = min((r["heap_min"] for r in rows if r.get("heap_min") is not None), default=None)
    summary = {"n_sensors": N, "duration_s": T, "coobs_window_s": s["coobs_window_s"], "n_windows": n_win,
               "coobs_all_ratio": coobs[N]["ratio"] if N else None,
               "receiver_bad": bad_last, "dgram_bad_lines": sum(d.get("bad_lines", 0) for d in rec["dgram"]),
               "n_health_changes": len(rec["health"]), "n_pin_changes": len(rec["pin"]),
               "has_dgram_lines": bool(rec["dgram"]), "has_port_field": any("port" in r for r in rec["node"]),
               "markers": [{"t_s": (m["t_host_ms"] - t0) / 1000, "state": m.get("state")} for m in rec["marker"]]}
    return {"sensors": rows, "total": tot, "boots": boot_rows, "offline": offline_rows, "coobs": coobs,
            "summary": summary}


def _bar(path: Path, title: str, cats: list[str], series: dict[str, list], unit: str, synthetic: bool,
         footer: str, csv_key: str) -> list[Path]:
    """같은 값의 CSV 를 함께 쓰는 막대그래프."""
    names = list(series)
    svg = grouped_bar_chart(path.with_suffix(".svg"), title, cats, names, [series[n] for n in names], unit=unit,
                            synthetic=synthetic, footer=footer)
    rows = [{csv_key: c, **{n: series[n][i] for n in names}} for i, c in enumerate(cats)]
    return [svg, write_csv(path.with_suffix(".csv"), rows, [csv_key, *names])]


def run(cfg: dict, files: list[str]) -> list[Path]:
    s = check_settings(cfg)
    exp = cfg["experiment_id"]
    syn = is_synthetic(cfg)
    now = utc_now()
    base = results_dir(exp) / "net"
    compare, outs_all = [], []
    for fname in files:
        path = resolve(fname)
        if not path.exists():
            raise DataError(f"기록 파일이 없습니다: {fname} (data/raw/{exp}/live/*.jsonl)")
        res = analyze(load_record(path), s)
        if not res["sensors"]:
            raise DataError(f"{rel(path)}: observer_id 가 있는 노드 줄이 없습니다")
        out = base / path.stem
        outs = [write_csv(out / "sensors.csv", res["sensors"] + [res["total"]], SENSOR_FIELDS),
                write_csv(out / "boots.csv", res["boots"], BOOT_FIELDS),
                write_csv(out / "offline.csv", res["offline"], OFFLINE_FIELDS),
                write_csv(out / "coobs.csv", res["coobs"], COOBS_FIELDS),
                write_json(out / "summary.json", {"experiment_id": exp, "data_status": cfg.get("data_status"),
                                                  **({"banner": SYNTHETIC_BANNER} if syn else {}),
                                                  "settings": {k: v for k, v in s.items()}, **res["summary"],
                                                  "total": res["total"]})]
        ids = [r["observer_id"] for r in res["sensors"]]
        foot = f"{path.stem} · 시행 {res['summary']['duration_s']:.0f} s · 정의 knowledge/metrics.md"
        outs += _bar(out / "plots" / "ratios__by_sensor", "센서별 관측 전달률·데이터그램 전달률·가용률", ids,
                     {"관측 전달률": [r.get("obs_delivery") for r in res["sensors"]],
                      "데이터그램 전달률": [None if r.get("dgram_loss") is None else 1 - r["dgram_loss"] for r in res["sensors"]],
                      "가용률": [r.get("availability") for r in res["sensors"]]}, "ratio", syn, foot, "observer_id")
        outs += _bar(out / "plots" / "coobs__by_n_sensors", f"기준 송신원을 본 센서 수 분포 ({s['coobs_window_s']:g} s 칸)",
                     [str(c["n_sensors_seen"]) for c in res["coobs"]], {"칸 비율": [c["ratio"] for c in res["coobs"]]},
                     "ratio", syn, foot, "n_sensors_seen")
        outs.append(write_json(out / "run_manifest.json",
                               build_manifest("net-check", cfg, now, {"record": path}, outs)))
        outs_all += outs
        t = res["total"]
        compare.append({"file": path.stem, "n_sensors": res["summary"]["n_sensors"], "obs_delivery": t["obs_delivery"],
                        "dgram_loss": t["dgram_loss"], "availability": t["availability"], "delay_p90_s": t["delay_p90_s"],
                        "coobs_all_ratio": res["summary"]["coobs_all_ratio"], "obs_per_s": t["obs_per_s"],
                        "bytes_per_s": t["bytes_per_s"], "receiver_bad": res["summary"]["receiver_bad"],
                        "q_delay_ms_max": t["q_delay_ms_max"]})
        print_summary(path, res, syn)
        print(f"  결과: {rel(out)}/")
    if len(files) > 1:
        outs_all += write_compare(cfg, s, compare, base / "compare", files, now, syn)
    return outs_all


def write_compare(cfg: dict, s: dict, rows: list[dict], out: Path, files: list[str], now, syn: bool) -> list[Path]:
    """센서 수(기록에 나온 센서 수)별 비교: 기록마다 전체 값 → 같은 센서 수끼리 중앙값."""
    groups: dict[int, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["n_sensors"]].append(r)
    ns = sorted(groups)

    def med(n, k):
        v = sorted(x[k] for x in groups[n] if x[k] is not None)
        return quantile(v, 0.5)

    outs = [write_csv(out / "by_file.csv", rows, COMPARE_FIELDS)]
    cats = [f"{n}대 (기록 {len(groups[n])})" for n in ns]
    foot = "값 = 같은 센서 수 기록들의 중앙값 · 기록별 값은 by_file.csv"
    outs += _bar(out / "plots" / "ratios__by_n_sensors", "센서 수별 전달률·가용률·모든 센서 동시 관측 칸 비율", cats,
                 {"관측 전달률": [med(n, "obs_delivery") for n in ns], "가용률": [med(n, "availability") for n in ns],
                  "모든 센서 동시 관측": [med(n, "coobs_all_ratio") for n in ns]}, "ratio", syn, foot, "n_sensors")
    outs += _bar(out / "plots" / "delay_p90__by_n_sensors", "센서 수별 도착 지연 p90 (가장 느린 센서, s)", cats,
                 {"지연 p90 (s)": [med(n, "delay_p90_s") for n in ns]}, "s", syn, foot, "n_sensors")
    outs += _bar(out / "plots" / "throughput__by_n_sensors", "센서 수별 전체 처리량 (obs/s)", cats,
                 {"obs/s": [med(n, "obs_per_s") for n in ns]}, "obs/s", syn, foot, "n_sensors")
    outs.append(write_json(out / "run_manifest.json",
                           build_manifest("net-check-compare", cfg, now, {f"record_{i}": resolve(f) for i, f in enumerate(files)},
                                          outs)))
    print(f"비교(센서 수별): {rel(out)}/")
    return outs


def print_summary(path: Path, res: dict, syn: bool) -> None:
    if syn:
        print(SYNTHETIC_BANNER)
    f = lambda v, d=3: "-" if v is None else f"{v:.{d}f}"  # noqa: E731
    print(f"{rel(path)}: 센서 {res['summary']['n_sensors']}대, {res['summary']['duration_s']:.1f} s")
    for r in res["sensors"] + [res["total"]]:
        print(f"  {r['observer_id']:<16} 전달 {f(r.get('obs_delivery'))}  dgram유실 {f(r.get('dgram_loss'))}  "
              f"가용 {f(r.get('availability'))}  재부팅 {r.get('reboots') if r.get('reboots') is not None else '-'}  "
              f"지연p90 {f(r.get('delay_p90_s'), 2)} s  obs/s {f(r.get('obs_per_s'), 1)}")
    print(f"  모든 센서가 기준 송신원을 본 칸 비율: {f(res['summary']['coobs_all_ratio'])} "
          f"({res['summary']['n_windows']}칸 × {res['summary']['coobs_window_s']:g} s)")
