"""실시간 기록 → 상태 표시에 맞춰 새로 나타나는 송신원(안경 귀속 후보) 찾기.

대상 상태(STATE)의 구간마다, 표시 시각 S·다음 표시 시각 E, 창 길이 W(config live.onset.window_s) 로:
- pre_n  = [S−W, S) 관측 수.  in_n = [S, E) 관측 수.  post_n = [E, E+W) 관측 수.
- 후보 = pre_n == 0 이고 in_n ≥ min_obs (config live.onset.min_obs) 인 송신원. "상태 표시 뒤에 새로 나타남".
- onset_s = 첫 관측 − S,  stop_s = 마지막 관측 − E (음수 = 구간이 끝나기 전에 멈춤, 양수 = 넘겨서 계속).
- pre_cover_s / post_cover_s = 실제로 기록이 있던 창 길이. 기록 시작·끝에 걸려 W 보다 짧으면 "없음" 근거가 약하다.
- repeat.csv: 송신원별로 대상 구간 N개 중 후보였던 구간 수 k (§7.3 반복 기준 k/N).
- dsum(node_wifi DSUM=1) 기록은 창 1개를 관측 1건으로 센다(kinds 에 data_sum). watch = config live.watch 일치(token 등).
후보는 시각 근거일 뿐 귀속 확정이 아니다. 근접(RSSI)·전원 끄기 대조와 함께 판단한다(계획서 §7.3).
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .common import ROOT, SYNTHETIC_BANNER, build_manifest, rel, resolve, results_dir, run_id, utc_now, write_csv, write_json
from .datasets import DataError
from .live import live_settings, watch_match
from .live_summary import load_session, median, segments

ONSET_FIELDS = ["file", "segment", "state", "start_s", "duration_s", "device_token", "modality", "pre_n", "in_n",
                "post_n", "pre_cover_s", "post_cover_s", "onset_s", "stop_s", "rssi_median", "rssi_max",
                "kinds", "channel", "wifi_mac_randomized", "watch"]
REPEAT_FIELDS = ["device_token", "modality", "k", "n_segments", "onset_s_list", "rssi_median_list", "kinds"]


def onset_rows(name: str, header: dict, obs: list[dict], markers: list[dict], state: str,
               window_s: float, min_obs: int, watch: dict | None = None) -> tuple[list[dict], int]:
    t0 = header["t_host_ms"]
    t_end = max([o["t_host_ms"] for o in obs] + [m["t_host_ms"] for m in markers] + [t0])
    w = int(window_s * 1000)
    by_tok: dict[str, list[dict]] = defaultdict(list)
    for o in obs:
        by_tok[o.get("device_token", "")].append(o)
    rows, n_seg = [], 0
    for i, s in enumerate(segments(markers, t0, t_end), 1):
        if s["state"] != state:
            continue
        n_seg += 1
        S, E = s["start"], s["end"]
        for tok, items in by_tok.items():
            inn = [o for o in items if S <= o["t_host_ms"] < E]
            if len(inn) < min_obs or any(S - w <= o["t_host_ms"] < S for o in items):
                continue
            rssi = sorted(float(o["rssi_dbm"]) for o in inn if o.get("rssi_dbm") not in (None, ""))
            ts = [o["t_host_ms"] for o in inn]
            rows.append({
                "file": name, "segment": i, "state": state, "start_s": (S - t0) / 1000, "duration_s": (E - S) / 1000,
                "device_token": tok, "modality": inn[0].get("modality", ""), "pre_n": 0, "in_n": len(inn),
                "post_n": sum(E <= o["t_host_ms"] < E + w for o in items),
                "pre_cover_s": (S - max(S - w, t0)) / 1000, "post_cover_s": (min(E + w, t_end) - E) / 1000,
                "onset_s": (min(ts) - S) / 1000, "stop_s": (max(ts) - E) / 1000,
                "rssi_median": median(rssi), "rssi_max": rssi[-1] if rssi else None,
                "kinds": "|".join(sorted({str(o.get("wifi_frame_subtype") or o.get("ble_pdu_type") or "") for o in inn} - {""})),
                "channel": "|".join(sorted({str(o["channel"]) for o in inn if o.get("channel") not in (None, "")})),
                "wifi_mac_randomized": "|".join(sorted({str(o["wifi_mac_randomized"]) for o in inn
                                                        if o.get("wifi_mac_randomized") not in (None, "")})),
                "watch": "|".join(sorted({watch_match(o, watch) for o in inn} - {""})) if watch else "",
            })
    return rows, n_seg


def repeat_rows(rows: list[dict], n_segments: int) -> list[dict]:
    by_tok: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_tok[r["device_token"]].append(r)
    out = [{"device_token": tok, "modality": rs[0]["modality"], "k": len(rs), "n_segments": n_segments,
            "onset_s_list": ";".join(f"{r['onset_s']:.1f}" for r in rs),
            "rssi_median_list": ";".join("" if r["rssi_median"] is None else f"{r['rssi_median']:.0f}" for r in rs),
            "kinds": "|".join(sorted({k for r in rs for k in r["kinds"].split("|") if k}))}
           for tok, rs in by_tok.items()]
    out.sort(key=lambda r: (-r["k"], min(float(x) for x in r["onset_s_list"].split(";"))))
    return out


def run(cfg: dict, files: list[str], state: str | None = None) -> Path:
    settings = live_settings(cfg)["onset"]
    state = state or settings["state"]
    if state not in live_settings(cfg)["states"]:
        raise DataError(f"STATE={state} 는 config live.states 에 없습니다: {', '.join(live_settings(cfg)['states'])}")
    paths = [resolve(f) for f in files]
    missing = [rel(p) for p in paths if not p.exists()]
    if missing:
        found = sorted((ROOT / "data" / "raw" / cfg["experiment_id"] / "live").glob("*.jsonl"))
        raise DataError("기록 파일이 없습니다: " + ", ".join(missing) + "\n사용 가능한 기록:\n  "
                        + ("\n  ".join(rel(p) for p in found) or "(없음)"))
    rows, n_seg = [], 0
    for p in paths:
        header, obs, markers = load_session(p, include_dsum=True)
        r, n = onset_rows(p.name, header, obs, markers, state, settings["window_s"], settings["min_obs"],
                          live_settings(cfg)["watch"])
        rows += r
        n_seg += n
    if n_seg == 0:
        raise DataError(f"기록에 '{state}' 상태 표시가 없습니다. make live 화면에서 상태 버튼을 눌러 기록했는지 확인하세요")
    now = utc_now()
    out = results_dir(cfg["experiment_id"]) / "live" / "onset" / f"{state}__{run_id(now)}"
    rep = repeat_rows(rows, n_seg)
    outputs = [write_csv(out / "onset.csv", rows, ONSET_FIELDS), write_csv(out / "repeat.csv", rep, REPEAT_FIELDS)]
    manifest = build_manifest("live-onset", cfg, now, {p.name: p for p in paths}, outputs)
    manifest["definitions"] = __doc__
    manifest["parameters"] = {"state": state, **settings}
    outputs.append(write_json(out / "run_manifest.json", manifest))
    if cfg.get("data_status") != "real":
        print(SYNTHETIC_BANNER)
    print(f"'{state}' 구간 {n_seg}개 (기록 {len(paths)}개), 창 {settings['window_s']} s, 최소 {settings['min_obs']}건 → {rel(out)}/")
    print(f"  후보 송신원 {len(rep)}개, 그중 모든 구간({n_seg}/{n_seg})에서 후보: {sum(r['k'] == n_seg for r in rep)}개")
    return out
