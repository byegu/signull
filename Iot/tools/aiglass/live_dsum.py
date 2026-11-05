"""실시간 기록의 node_wifi `dsum` 줄(데이터 프레임 송신원별 창 집계) → 상태 × 송신원 요약.

node_wifi 0.3.0 `DSUM ON` 은 데이터 프레임의 송신 주소(Address 2)를 HMAC 토큰으로 바꿔, DWIN ms 창마다
수·바이트·RSSI(평균·최대·최소)·ToDS/FromDS 수·PHY 형식 비트만 낸다. 프레임 내용은 읽지 않는다.
거르지 않으므로 모든 송신원이 나온다. 안경은 config `live.watch.wifi_tokens` 와 대조해 `watch=token` 으로 **구분 표시**만 한다
(운영 조건: 실험실·대상 교실에 연구자 기기 외 기기 없음, 계획서 §8).

정의 (상태 구간은 live_summary.segments 와 같음, 창 끝 시각 t_host_ms 로 상태를 정함):
- frames_hz = 창 n 합 / 상태 구간 길이 합(초). 창이 없던 시간도 분모에 들어간다(송신 안 함 = 0).
- active_ratio = 프레임이 있던 창 수 × 창 길이 / 상태 구간 길이 합 (0–1, 겹침 없는 창 가정).
- kBps = bytes 합 / 상태 구간 길이 합 / 1000 (MPDU 길이 합, FCS 제외).
- rssi_mean = 창 평균들을 프레임 수로 가중한 평균 (dBm, 미보정).  rssi_max = 창 최댓값들의 최댓값.
  rssi_win_median = 창 평균의 중앙값(창 단위).
- tods_ratio / fromds_ratio = n_tods 합 / n 합, n_fromds 합 / n 합.  null_ratio = n_null 합 / n 합.
- fmt = 창 fmt_mask 합집합을 이름으로 (11b, 11g, ht, vht, he_su, he_mu, he_ersu, he_tb).
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .common import ROOT, SYNTHETIC_BANNER, build_manifest, rel, resolve, results_dir, utc_now, write_csv, write_json
from .datasets import DataError
from .live import live_settings, watch_match
from .live_summary import median, segments

FMT_NAMES = ["11b", "11g", "ht", "vht", "he_su", "he_mu", "he_ersu", "he_tb"]
FIELDS = ["state", "observer_id", "channel", "device_token", "watch", "state_duration_s", "n_windows", "frames",
          "frames_hz", "active_ratio", "kBps", "rssi_mean", "rssi_win_median", "rssi_max", "rssi_min", "null_ratio",
          "tods_ratio", "fromds_ratio", "fmt", "wifi_oui", "wifi_mac_randomized", "first_s", "last_s"]


def load_dsum(path: Path) -> tuple[dict, list[dict], list[dict]]:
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
            elif src == "node" and rec.get("msg", {}).get("type") == "dsum":
                recs.append({**rec["msg"], "t_host_ms": rec["t_host_ms"]})
    if not header:
        raise DataError(f"{rel(path)}: 세션 머리줄(src=session)이 없습니다. make live 로 만든 기록인지 확인하세요")
    return header, recs, markers


def fmt_names(mask: int) -> str:
    return "|".join(n for i, n in enumerate(FMT_NAMES) if mask & (1 << i))


def summarize(header: dict, recs: list[dict], markers: list[dict], watch: dict) -> list[dict]:
    t0 = header["t_host_ms"]
    t_end = max([r["t_host_ms"] for r in recs] + [m["t_host_ms"] for m in markers] + [t0])
    segs = segments(markers, t0, t_end)
    dur: dict[str, float] = defaultdict(float)
    for s in segs:
        dur[s["state"]] += (s["end"] - s["start"]) / 1000

    def state_of(t: int) -> str:
        for s in segs:
            if s["start"] <= t < s["end"] or (t == t_end and s["end"] == t_end):
                return s["state"]
        return segs[0]["state"] if segs else "unlabeled"

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in recs:
        groups[(state_of(r["t_host_ms"]), r.get("observer_id", ""), r.get("channel"), r.get("device_token", ""))].append(r)
    rows = []
    for (state, oid, ch, tok), lst in groups.items():
        d = dur[state] or None
        n = sum(int(r.get("n", 0)) for r in lst)
        mask = 0
        for r in lst:
            mask |= int(r.get("fmt_mask", 0))
        win_s = sum(int(r.get("win_ms", 0)) for r in lst if int(r.get("n", 0)) > 0) / 1000
        means = sorted(float(r["rssi_mean"]) for r in lst if r.get("rssi_mean") is not None)
        rows.append({
            "state": state, "observer_id": oid, "channel": ch, "device_token": tok,
            "watch": watch_match({"modality": "wifi", "device_token": tok}, watch),
            "state_duration_s": dur[state], "n_windows": len(lst), "frames": n,
            "frames_hz": n / d if d else None, "active_ratio": min(1.0, win_s / d) if d else None,
            "kBps": sum(int(r.get("bytes", 0)) for r in lst) / d / 1000 if d else None,
            "rssi_mean": sum(float(r["rssi_mean"]) * int(r.get("n", 0)) for r in lst) / n if n else None,
            "rssi_win_median": median(means), "rssi_max": max(int(r["rssi_max"]) for r in lst),
            "rssi_min": min(int(r["rssi_min"]) for r in lst),
            "null_ratio": sum(int(r.get("n_null", 0)) for r in lst) / n if n else None,
            "tods_ratio": sum(int(r.get("n_tods", 0)) for r in lst) / n if n else None,
            "fromds_ratio": sum(int(r.get("n_fromds", 0)) for r in lst) / n if n else None,
            "fmt": fmt_names(mask), "wifi_oui": lst[0].get("wifi_oui", ""),
            "wifi_mac_randomized": lst[0].get("wifi_mac_randomized", ""),
            "first_s": (min(r["t_host_ms"] for r in lst) - t0) / 1000,
            "last_s": (max(r["t_host_ms"] for r in lst) - t0) / 1000,
        })
    rows.sort(key=lambda r: (r["state"], r["watch"] == "", -(r["frames_hz"] or 0)))
    return rows


def run(cfg: dict, session_file: str) -> Path:
    path = resolve(session_file)
    if not path.exists():
        found = sorted((ROOT / "data" / "raw" / cfg["experiment_id"] / "live").glob("*.jsonl"))
        hint = "\n  ".join(rel(p) for p in found) or "(없음)"
        raise DataError(f"기록 파일이 없습니다: {session_file}\n사용 가능한 기록:\n  {hint}")
    header, recs, markers = load_dsum(path)
    if not recs:
        raise DataError(f"{rel(path)}: dsum 줄이 없습니다. node_wifi 0.3.0 이상에서 make live … DSUM=1 로 기록했는지 확인하세요")
    watch = live_settings(cfg)["watch"]
    rows = summarize(header, recs, markers, watch)
    now = utc_now()
    out = results_dir(cfg["experiment_id"]) / "live" / "dsum" / path.stem
    outputs = [write_csv(out / "dsum_by_state_token.csv", rows, FIELDS)]
    manifest = build_manifest("live-dsum", cfg, now, {"session": path}, outputs)
    manifest["definitions"] = __doc__
    manifest["watch_wifi_tokens"] = len(watch["wifi_tokens"])
    outputs.append(write_json(out / "run_manifest.json", manifest))
    if cfg.get("data_status") != "real":
        print(SYNTHETIC_BANNER)
    n_tok = len({r["device_token"] for r in rows})
    print(f"dsum 창 {len(recs)}개, 송신원 {n_tok}개 (watch 등록 {len(watch['wifi_tokens'])}개) → {rel(out)}/")
    by_state: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_state[r["state"]].append(r)
    for st, lst in by_state.items():
        w = [r for r in lst if r["watch"]]
        print(f"  {st:<20} 송신원 {len(lst):>3}  watch {len(w)}" + "".join(
            f"  [{r['device_token'][:6]}… {r['frames_hz']:.1f} fr/s, {r['kBps']:.1f} kB/s, RSSI {r['rssi_mean']:.1f}]" for r in w))
    return out
