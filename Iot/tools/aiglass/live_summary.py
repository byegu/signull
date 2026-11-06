"""실시간 세션 기록(data/raw/<EXP>/live/*.jsonl) → 상태 구간별·송신원별 신호 요약.

상태 구간 = 한 marker 부터 다음 marker(또는 기록 끝)까지. 첫 marker 이전은 'unlabeled'.
지표 정의:
- rate_hz = 구간 안 관측 수 / 같은 상태 구간 길이 합(초). 스캐너가 놓친 광고는 빠지므로 송신 빈도의 하한이다.
- itvl_median_ms = 같은 구간 안 연속 관측의 노드 시각 차(t_dev_ms) 중앙값. 놓친 광고가 있으면 실제 광고 간격보다 길다.
- rssi_* = rssi_dbm 의 중앙값·10/90 분위(최근접 순위)·최솟값·최댓값 (dBm).
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .common import ROOT, SYNTHETIC_BANNER, build_manifest, rel, resolve, results_dir, utc_now, write_csv, write_json
from .datasets import DataError
from .live import live_settings, watch_match

SET_FIELDS = ["ble_pdu_type", "ble_company_id", "ble_service_uuids", "ble_name_pattern", "ble_tx_power_dbm",
              "ble_addr_kind", "ble_primary_phy", "ble_secondary_phy", "ble_ad_types", "ble_flags",
              "ble_data_len", "wifi_frame_subtype", "channel"]
SUMMARY_FIELDS = ["state", "modality", "observer_id", "device_token", "watch", "n", "state_duration_s", "rate_hz",
                  "rssi_median", "rssi_p10", "rssi_p90", "rssi_min", "rssi_max", "itvl_median_ms",
                  "first_s", "last_s", *SET_FIELDS]
SEGMENT_FIELDS = ["segment", "state", "start_s", "end_s", "duration_s", "n_obs", "n_tokens", "n_watch_obs",
                  "n_watch_tokens"]


def quantile(sorted_vals: list[float], q: float):
    """최근접 순위 분위수 (표본이 적어도 실제 관측값 중 하나를 돌려준다)."""
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
    return sorted_vals[i]


def median(vals: list[float]):
    if not vals:
        return None
    s = sorted(vals)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def dsum_as_obs(msg: dict, t_host_ms: int) -> dict:
    """dsum 창 1개 → 관측 1건 형태 (onset 용). rssi_dbm = 창 평균, n = 창 안 프레임 수."""
    return {**msg, "type": "obs", "t_host_ms": t_host_ms, "modality": "wifi", "rssi_dbm": msg.get("rssi_mean"),
            "wifi_frame_subtype": "data_sum"}


def load_session(path: Path, include_dsum: bool = False) -> tuple[dict, list[dict], list[dict]]:
    """include_dsum=True 면 dsum 줄도 창마다 관측 1건으로 넣는다(live-onset). live-summary 는 넣지 않는다."""
    header, obs, markers = {}, [], []
    with path.open(encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            try:
                rec = json.loads(ln)
            except json.JSONDecodeError as e:
                raise DataError(f"{rel(path)}:{i} JSON 오류 ({e})") from e
            src = rec.get("src")
            if src == "session":
                header = rec
            elif src == "marker":
                markers.append(rec)
            elif src == "node" and rec.get("msg", {}).get("type") == "obs":
                obs.append({**rec["msg"], "t_host_ms": rec["t_host_ms"]})
            elif include_dsum and src == "node" and rec.get("msg", {}).get("type") == "dsum":
                obs.append(dsum_as_obs(rec["msg"], rec["t_host_ms"]))
    if not header:
        raise DataError(f"{rel(path)}: 세션 머리줄(src=session)이 없습니다. make live 로 만든 기록인지 확인하세요")
    return header, obs, markers


def segments(markers: list[dict], t_start: int, t_end: int) -> list[dict]:
    segs, cur_state, cur_t = [], "unlabeled", t_start
    for m in sorted(markers, key=lambda m: m["t_host_ms"]):
        if m["t_host_ms"] > cur_t:
            segs.append({"state": cur_state, "start": cur_t, "end": m["t_host_ms"]})
        cur_state, cur_t = m["state"], max(cur_t, m["t_host_ms"])
    if t_end > cur_t:
        segs.append({"state": cur_state, "start": cur_t, "end": t_end})
    return segs


def summarize(header: dict, obs: list[dict], markers: list[dict], watch: dict) -> tuple[list[dict], list[dict]]:
    times = [o["t_host_ms"] for o in obs] + [m["t_host_ms"] for m in markers]
    t0 = header["t_host_ms"]
    t_end = max(times) if times else t0
    segs = segments(markers, t0, t_end)
    dur_by_state: dict[str, float] = defaultdict(float)
    for s in segs:
        dur_by_state[s["state"]] += (s["end"] - s["start"]) / 1000

    def seg_index(t: int) -> int:
        for i, s in enumerate(segs):
            if s["start"] <= t < s["end"] or (i == len(segs) - 1 and t == s["end"]):
                return i
        return -1

    groups: dict[tuple, list[dict]] = defaultdict(list)
    seg_rows = [{"segment": i + 1, "state": s["state"], "start_s": (s["start"] - t0) / 1000,
                 "end_s": (s["end"] - t0) / 1000, "duration_s": (s["end"] - s["start"]) / 1000,
                 "n_obs": 0, "_tok": set(), "n_watch_obs": 0, "_wtok": set()} for i, s in enumerate(segs)]
    for o in obs:
        i = seg_index(o["t_host_ms"])
        if i < 0:
            continue
        o["_seg"] = i
        o["_watch"] = watch_match(o, watch)
        sr = seg_rows[i]
        sr["n_obs"] += 1
        sr["_tok"].add(o.get("device_token"))
        if o["_watch"]:
            sr["n_watch_obs"] += 1
            sr["_wtok"].add(o.get("device_token"))
        groups[(segs[i]["state"], o.get("modality", ""), o.get("observer_id", ""), o.get("device_token", ""))].append(o)
    for sr in seg_rows:
        sr["n_tokens"], sr["n_watch_tokens"] = len(sr.pop("_tok")), len(sr.pop("_wtok"))

    rows = []
    for (state, modality, observer, tok), items in groups.items():
        rssi = sorted(float(o["rssi_dbm"]) for o in items if o.get("rssi_dbm") not in (None, ""))
        gaps = []
        by_seg: dict[int, list[int]] = defaultdict(list)
        for o in items:
            by_seg[o["_seg"]].append(int(o.get("t_dev_ms", 0)))
        for ts in by_seg.values():
            ts.sort()
            gaps += [b - a for a, b in zip(ts, ts[1:]) if b > a]
        row = {"state": state, "modality": modality, "observer_id": observer, "device_token": tok,
               "watch": ";".join(sorted({o["_watch"] for o in items if o["_watch"]})), "n": len(items),
               "state_duration_s": dur_by_state[state],
               "rate_hz": len(items) / dur_by_state[state] if dur_by_state[state] else None,
               "rssi_median": median(rssi), "rssi_p10": quantile(rssi, 0.1), "rssi_p90": quantile(rssi, 0.9),
               "rssi_min": rssi[0] if rssi else None, "rssi_max": rssi[-1] if rssi else None,
               "itvl_median_ms": median(gaps),
               "first_s": (min(o["t_host_ms"] for o in items) - t0) / 1000,
               "last_s": (max(o["t_host_ms"] for o in items) - t0) / 1000}
        for fld in SET_FIELDS:
            vals = sorted({str(o[fld]) for o in items if o.get(fld) not in (None, "")})
            row[fld] = "|".join(vals)
        rows.append(row)
    rows.sort(key=lambda r: (r["state"], r["watch"] == "", -r["n"]))
    return rows, seg_rows


def run(cfg: dict, session_file: str) -> Path:
    path = resolve(session_file)
    if not path.exists():
        found = sorted((ROOT / "data" / "raw" / cfg["experiment_id"] / "live").glob("*.jsonl"))
        hint = "\n  ".join(rel(p) for p in found) or "(없음)"
        raise DataError(f"기록 파일이 없습니다: {session_file}\n사용 가능한 기록:\n  {hint}")
    header, obs, markers = load_session(path)
    watch = header.get("watch") or live_settings(cfg)["watch"]
    rows, seg_rows = summarize(header, obs, markers, watch)
    now = utc_now()
    out = results_dir(cfg["experiment_id"]) / "live" / path.stem
    outputs = [write_csv(out / "summary_by_state.csv", rows, SUMMARY_FIELDS),
               write_csv(out / "segments.csv", seg_rows, SEGMENT_FIELDS)]
    manifest = build_manifest("live-summary", cfg, now, {"session": path}, outputs)
    manifest["definitions"] = __doc__
    outputs.append(write_json(out / "run_manifest.json", manifest))
    if cfg.get("data_status") != "real":
        print(SYNTHETIC_BANNER)
    print(f"관측 {len(obs)}건, 상태 표시 {len(markers)}개, 구간 {len(seg_rows)}개 → {rel(out)}/")
    for sr in seg_rows:
        print(f"  [{sr['segment']:>2}] {sr['state']:<16} {sr['duration_s']:7.1f}s  관측 {sr['n_obs']:>6}  "
              f"송신원 {sr['n_tokens']:>4}  watch 관측 {sr['n_watch_obs']:>5} (송신원 {sr['n_watch_tokens']})")
    return out
