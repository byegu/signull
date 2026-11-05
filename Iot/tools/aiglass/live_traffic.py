"""실시간 기록(data/raw/<EXP>/live/*.jsonl)의 node_wifi `traffic` 줄 → 상태 구간별 채널 트래픽 집계.

node_wifi 0.2.0 의 `TRAFFIC ON` 은 데이터·제어·MISC 프레임을 **주소·내용 없이** 세기만 해서 5 s 마다 누적값을
`{"type":"traffic", ...}` 줄로 보낸다. 이 도구는 연속한 두 줄의 차이로 구간(interval)을 만들고 상태별로 묶는다.
송신원을 구분하지 않으므로 "그 채널에 그 시간 데이터 통신이 얼마나 있었나"만 말할 수 있다(귀속 불가).

정의:
- 구간 = 같은 observer·같은 채널의 연속 traffic 줄 쌍. dt_s = t_dev_ms 차 / 1000.
  어떤 카운터라도 줄어들면(보드 재부팅) 또는 채널이 바뀌면 그 쌍은 버리고 n_reset/n_channel_change 로 센다.
- 구간 상태 = 구간 [시작, 끝] (호스트 수신 시각 t_host_ms) 이 한 상태 구간 안에 완전히 들어가면 그 상태.
  상태 표시(marker)에 걸친 구간은 상태 집계에서 빼고 `straddle` 로 표시한다.
- *_hz = 카운터 차 / dt_s (프레임/초). data_kBps = data_bytes 차 / dt_s / 1000 (MPDU 길이 합, FCS 제외).
- 상태 요약: 상태별 구간 *_hz 의 중앙값·최댓값과, 전체 합/전체 시간으로 구한 평균(mean_*).
- rssi 구간: rssi_b0 >= -40, b1 [-55,-40), b2 [-70,-55), b3 < -70 dBm (펌웨어 고정 구간, 미보정 RSSI).
- fmt: rx_ctrl.cur_bb_format (0 11b, 1 11g, 2 HT, 3 VHT, 4 HE_SU, 5 HE_MU, 6 HE_ERSU, 7 HE_TB) 별 데이터 프레임/초.
- base_ratio_data = 상태 mean_data_hz / 기준 상태 mean_data_hz (config live.traffic.baseline_state, 기본 off).
한계: 20 MHz 단일 스트림 수신기라 40/80 MHz·다중 스트림 데이터 프레임은 세어지지 않을 수 있다
(knowledge/wifi_traffic_observability.md). 다른 기기의 통신도 같이 세어진다 → 대조 상태(off 등)와 비교해야 한다.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .common import ROOT, SYNTHETIC_BANNER, build_manifest, rel, resolve, results_dir, utc_now, write_csv, write_json
from .datasets import DataError
from .live_summary import median, segments
from .svg import grouped_bar_chart

SCALARS = ["n_data", "n_qos", "n_nullfn", "n_ctrl", "n_misc", "data_bytes"]
ARRAYS = {"n_dir": 4, "n_data_rssi": 4, "n_misc_rssi": 4, "n_fmt": 8}
FMT_NAMES = ["11b", "11g", "ht", "vht", "he_su", "he_mu", "he_ersu", "he_tb"]
RATE_KEYS = (["data_hz", "qos_hz", "nullfn_hz", "ctrl_hz", "misc_hz", "data_kBps"]
             + [f"dir{i}_hz" for i in range(4)] + [f"rssi_b{i}_hz" for i in range(4)]
             + [f"misc_rssi_b{i}_hz" for i in range(4)] + [f"fmt_{n}_hz" for n in FMT_NAMES])
INTERVAL_FIELDS = ["observer_id", "channel", "start_s", "end_s", "dt_s", "listen_ratio", "state", *RATE_KEYS]
STATE_FIELDS = (["state", "observer_id", "channel", "n_intervals", "duration_s"]
                + [f"{p}_{k}" for k in ["data_hz", "qos_hz", "ctrl_hz", "misc_hz", "data_kBps"]
                   for p in ("mean", "median", "max")]
                + [f"mean_{k}" for k in RATE_KEYS if k not in ("data_hz", "qos_hz", "ctrl_hz", "misc_hz", "data_kBps")]
                + ["base_ratio_data"])
RSSI_LABELS = [">= -40", "-55~-40", "-70~-55", "< -70"]


def load_traffic(path: Path) -> tuple[dict, list[dict], list[dict]]:
    header, recs, markers = {}, [], []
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
            elif src == "node" and rec.get("msg", {}).get("type") == "traffic":
                recs.append({**rec["msg"], "t_host_ms": rec["t_host_ms"]})
    if not header:
        raise DataError(f"{rel(path)}: 세션 머리줄(src=session)이 없습니다. make live 로 만든 기록인지 확인하세요")
    return header, recs, markers


def _vec(rec: dict) -> list[float] | None:
    try:
        v = [float(rec[k]) for k in SCALARS]
        for k, n in ARRAYS.items():
            arr = rec[k]
            if len(arr) != n:
                return None
            v += [float(x) for x in arr]
        return v
    except (KeyError, TypeError, ValueError):
        return None


def intervals(recs: list[dict], segs: list[dict], t0: int) -> tuple[list[dict], dict]:
    """연속 traffic 줄 → 구간 행. segs 는 live_summary.segments 결과(호스트 ms)."""
    stats = {"n_lines": len(recs), "n_reset": 0, "n_channel_change": 0, "n_bad": 0, "n_straddle": 0}
    by_obs: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        by_obs[r.get("observer_id", "")].append(r)
    rows = []
    for oid, lst in by_obs.items():
        lst.sort(key=lambda r: r["t_dev_ms"])
        for a, b in zip(lst, lst[1:]):
            va, vb = _vec(a), _vec(b)
            dt = (b["t_dev_ms"] - a["t_dev_ms"]) / 1000
            if va is None or vb is None or dt <= 0:
                stats["n_bad"] += 1
                continue
            if a.get("channel") != b.get("channel"):
                stats["n_channel_change"] += 1
                continue
            d = [y - x for x, y in zip(va, vb)]
            if any(x < 0 for x in d):
                stats["n_reset"] += 1
                continue
            rates = [x / dt for x in d]
            sc = dict(zip(SCALARS, rates[: len(SCALARS)]))
            rest = rates[len(SCALARS):]
            row = {"observer_id": oid, "channel": b.get("channel"), "start_s": (a["t_host_ms"] - t0) / 1000,
                   "end_s": (b["t_host_ms"] - t0) / 1000, "dt_s": dt,
                   # node_combo(시분할): 이 구간에서 Wi-Fi 를 실제로 들은 시간 비율. 초당 값(*_hz)은 벽시계 초 기준이라
                   # 비율이 다른 기록끼리 비교하려면 *_hz / listen_ratio 로 나눠야 한다. node_wifi 기록은 빈칸(=항상 수신)
                   "listen_ratio": ((b["wifi_listen_ms"] - a["wifi_listen_ms"]) / 1000 / dt)
                   if "wifi_listen_ms" in a and "wifi_listen_ms" in b else None,
                   "data_hz": sc["n_data"], "qos_hz": sc["n_qos"], "nullfn_hz": sc["n_nullfn"],
                   "ctrl_hz": sc["n_ctrl"], "misc_hz": sc["n_misc"], "data_kBps": sc["data_bytes"] / 1000}
            for i in range(4):
                row[f"dir{i}_hz"] = rest[i]
                row[f"rssi_b{i}_hz"] = rest[4 + i]
                row[f"misc_rssi_b{i}_hz"] = rest[8 + i]
            for i, n in enumerate(FMT_NAMES):
                row[f"fmt_{n}_hz"] = rest[12 + i]
            state = "straddle"
            for s in segs:
                if s["start"] <= a["t_host_ms"] and b["t_host_ms"] <= s["end"]:
                    state = s["state"]
                    break
            if state == "straddle":
                stats["n_straddle"] += 1
            row["state"] = state
            rows.append(row)
    rows.sort(key=lambda r: (r["observer_id"], r["start_s"]))
    return rows, stats


def by_state(rows: list[dict], baseline_state: str) -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        if r["state"] != "straddle":
            groups[(r["state"], r["observer_id"], r["channel"])].append(r)
    out = []
    for (state, oid, ch), lst in groups.items():
        dur = sum(r["dt_s"] for r in lst)
        row = {"state": state, "observer_id": oid, "channel": ch, "n_intervals": len(lst), "duration_s": dur}
        for k in RATE_KEYS:
            row[f"mean_{k}"] = sum(r[k] * r["dt_s"] for r in lst) / dur  # 전체 합 / 전체 시간
        for k in ["data_hz", "qos_hz", "ctrl_hz", "misc_hz", "data_kBps"]:
            vals = [r[k] for r in lst]
            row[f"median_{k}"] = median(vals)
            row[f"max_{k}"] = max(vals)
        out.append(row)
    base = {(r["observer_id"], r["channel"]): r["mean_data_hz"] for r in out if r["state"] == baseline_state}
    for r in out:
        b = base.get((r["observer_id"], r["channel"]))
        r["base_ratio_data"] = (r["mean_data_hz"] / b) if b else None
    out.sort(key=lambda r: (r["observer_id"], str(r["channel"]), r["state"]))
    return [{k: r.get(k) for k in STATE_FIELDS} for r in out]


def run(cfg: dict, session_file: str) -> Path:
    path = resolve(session_file)
    if not path.exists():
        found = sorted((ROOT / "data" / "raw" / cfg["experiment_id"] / "live").glob("*.jsonl"))
        hint = "\n  ".join(rel(p) for p in found) or "(없음)"
        raise DataError(f"기록 파일이 없습니다: {session_file}\n사용 가능한 기록:\n  {hint}")
    header, recs, markers = load_traffic(path)
    if len(recs) < 2:
        raise DataError(f"{rel(path)}: traffic 줄이 {len(recs)}개입니다. node_wifi 0.2.0 이상에서 "
                        "make live … TRAFFIC=1 로 기록했는지 확인하세요 (2줄 이상 필요, 5 s 간격)")
    baseline = cfg.get("live", {}).get("traffic", {}).get("baseline_state", "off")
    t0 = header["t_host_ms"]
    t_end = max([r["t_host_ms"] for r in recs] + [m["t_host_ms"] for m in markers])
    segs = segments(markers, t0, t_end)
    rows, stats = intervals(recs, segs, t0)
    state_rows = by_state(rows, baseline)
    now = utc_now()
    synthetic = cfg.get("data_status") != "real"
    out = results_dir(cfg["experiment_id"]) / "live" / "traffic" / path.stem
    outputs = [write_csv(out / "traffic_intervals.csv", rows, INTERVAL_FIELDS),
               write_csv(out / "traffic_by_state.csv", state_rows, STATE_FIELDS)]
    if state_rows:
        cats = [f"{r['state']} ch{r['channel']}" for r in state_rows]
        outputs.append(write_csv(out / "plots" / "data_hz_by_rssi.csv",
                                 [{"category": c, **{f"rssi_b{i}_hz": r[f"mean_rssi_b{i}_hz"] for i in range(4)},
                                   "n_intervals": r["n_intervals"], "duration_s": r["duration_s"]}
                                  for c, r in zip(cats, state_rows)],
                                 ["category", *[f"rssi_b{i}_hz" for i in range(4)], "n_intervals", "duration_s"]))
        outputs.append(grouped_bar_chart(
            out / "plots" / "data_hz_by_rssi.svg",
            f"{cfg['experiment_id']} 상태별 데이터 프레임 수신률 (RSSI 구간별, 송신원 구분 없음)",
            cats, [f"RSSI {x} dBm" for x in RSSI_LABELS],
            [[r[f"mean_rssi_b{i}_hz"] for r in state_rows] for i in range(4)],
            unit="frames/s", synthetic=synthetic,
            subtitle=f"기록 {path.stem} · 구간 {len(rows)}개(걸침 {stats['n_straddle']} 제외)",
            footer="node_wifi TRAFFIC 집계, 20 MHz 1x1 수신 — 40/80 MHz·다중 스트림 프레임은 빠질 수 있음",
            counts=[[r["n_intervals"] for r in state_rows] for _ in range(4)]))
    manifest = build_manifest("live-traffic", cfg, now, {"session": path}, outputs)
    manifest["definitions"] = __doc__
    manifest["stats"] = stats
    manifest["baseline_state"] = baseline
    outputs.append(write_json(out / "run_manifest.json", manifest))
    if synthetic:
        print(SYNTHETIC_BANNER)
    print(f"traffic 줄 {stats['n_lines']}개 → 구간 {len(rows)}개 (상태 걸침 {stats['n_straddle']}, "
          f"재부팅 {stats['n_reset']}, 채널 변경 {stats['n_channel_change']}, 형식 오류 {stats['n_bad']}) → {rel(out)}/")
    for r in state_rows:
        ratio = f"{r['base_ratio_data']:.2f}x" if r["base_ratio_data"] is not None else "-"
        print(f"  {r['state']:<16} ch{r['channel']:<4} {r['duration_s']:7.1f}s  data {r['mean_data_hz']:8.1f}/s "
              f"(중앙 {r['median_data_hz']:.1f})  {r['mean_data_kBps']:8.1f} kB/s  misc {r['mean_misc_hz']:6.1f}/s  "
              f"강신호(>=-55) {r['mean_rssi_b0_hz'] + r['mean_rssi_b1_hz']:7.1f}/s  기준 대비 {ratio}")
    return out
