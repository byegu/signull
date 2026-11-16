"""원본 make live JSONL → 정규 관측 파케이 + 정답 표(labels/) 변환기.

- 줄 단위 스트리밍으로 읽는다(8.8 GB 를 한 번에 올리지 않음). 파일마다 프로세스 하나.
- 1차: 줄 파싱·SHA-256·관측 행을 임시 파케이에 chunk 단위로 기록, 시계 표본(sync)·하트비트·마커·시행 수집.
- 2차: 임시 파케이를 row group 단위로 다시 읽어 시계 오프셋으로 t_aligned_ms 를 채운 최종 파케이를 쓴다.
- 정답(src_labels, intervals, sessions)은 관측 파케이와 분리된 labels/ 표로만 쓴다.

시간 정렬 방법(docs/CONTRACT.md §2):
  수신기 시계 t_rx_dev_ms 와 호스트 시계의 오프셋 off(t) 를 (수신기, 부팅) 마다 추정한다.
  * sync 표본(펌웨어 SYNC 응답)이 3개 이상이면 d = t_dev − t_ref 의 60 s 구간별 최솟값(하향 전달 지연이 가장 짧은 표본)을
    구간 중심에서 선형 보간 → clock_source="sync".
  * 없으면 관측 줄의 d = t_dev − t_host 의 60 s 구간별 최댓값(상향 지연이 가장 짧은 표본) → "obs_envelope".
  * t_rx_dev_ms 가 없으면 호스트 도착 시각을 쓴다 → "host", clock_offset_ms/uplink_delay_ms = null.
  t_aligned_ms = round(t_rx_dev_ms − off) − t0, t0 = 세션 머리(session) 줄의 t_host_ms. uplink_delay_ms = t_host_ms − (t_rx_dev_ms − off).
  드리프트는 구간 보간으로만 다루며, 오프셋 오차(전달 지연 흔들림)는 수십 ms 수준으로 남는다.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .schema import (ADAPTER_VERSION, DEVICE_STATES, GLASSES, OBS_COLUMNS, OBS_SCHEMA, OTHER,
                     UNLABELED)

SYNC_MIN_SAMPLES = 3
CLOCK_BIN_MS = 60_000
SEG_BACKJUMP_MS = 60_000  # boot_id 가 없을 때 t_dev 가 이만큼 뒤로 가면 재부팅으로 보고 구간을 나눈다


# ---------------------------------------------------------------- 메타데이터

def receiver_hw_map(collectors_dir: str | Path) -> dict[str, str]:
    """devices/collectors/<id>.md 에서 칩 계열(ESP32-C3/C5 …)을 뽑는다. 못 찾으면 키 없음(null)."""
    out: dict[str, str] = {}
    d = Path(collectors_dir)
    if not d.is_dir():
        return out
    for p in d.glob("*.md"):
        txt = p.read_text(encoding="utf-8", errors="replace")
        line = next((ln for ln in txt.splitlines() if "칩셋" in ln), "")
        m = re.search(r"(?i)esp32-?c(\d)", line)
        if m:
            hw = f"ESP32-C{m.group(1)}"
            out[p.stem] = hw
    return out


def scan_settings(experiments_dir: str | Path, experiment_id: str) -> dict[str, tuple[str | None, str | None]]:
    """실험 config.json 의 observers[].settings 에서 (scan_mode, scan_cfg json) 을 수신기별로 만든다."""
    p = Path(experiments_dir) / experiment_id / "config.json"
    out: dict[str, tuple[str | None, str | None]] = {}
    if not p.exists():
        return out
    try:
        cfg = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return out
    for o in cfg.get("observers", []):
        if o.get("modality") != "ble":
            continue
        s = o.get("settings", {}) or {}
        mode = s.get("scan_mode")
        if mode is None and isinstance(s.get("scan"), str):
            mode = "passive" if "passive" in s["scan"] else ("active" if "active" in s["scan"] else None)
        keep = {k: s[k] for k in ("scan_mode", "scan", "duplicates", "scan_itvl_ms", "window_ms", "detail") if k in s}
        out[o["id"]] = (mode, json.dumps(keep, ensure_ascii=False, sort_keys=True) if keep else None)
    return out


# ---------------------------------------------------------------- 줄 파서(오프라인·라이브 공용)

def _s(v):
    if v is None:
        return None
    v = str(v)
    return v if v != "" else None


def _i(v):
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None


def resolve_name_pattern(v, patterns: list[str]) -> str | None:
    """"P<k>" (1부터) → 세션 watch.name_patterns[k-1]. 여러 개면 ';' 로 잇는다. 원문 이름은 없다."""
    v = _s(v)
    if v is None:
        return None
    out = []
    for part in v.split(";"):
        m = re.fullmatch(r"P(\d+)", part.strip())
        if m and 1 <= int(m.group(1)) <= len(patterns):
            out.append(str(patterns[int(m.group(1)) - 1]))
        elif part.strip():
            out.append(f"?{part.strip()}")
    return ";".join(out) if out else None


class SessionContext:
    """세션 머리 줄과 외부 메타데이터(수신기 하드웨어, 스캔 설정)로 관측 줄을 정규 행으로 바꾼다."""

    def __init__(self, session_id: str, header: dict | None, hw: dict | None = None,
                 scan: dict | None = None):
        header = header or {}
        self.session_id = session_id
        self.experiment_id = header.get("experiment_id") or session_id.split("/")[0]
        self.patterns = list((header.get("watch") or {}).get("name_patterns") or [])
        self.data_status = header.get("data_status", "unknown")
        self.t0 = header.get("t_host_ms")
        self.hw = hw or {}
        self.scan = scan or {}

    def obs_row(self, rec: dict) -> dict | None:
        """node/obs(ble) 줄이면 정규 행 dict(정렬 컬럼 제외), 아니면 None."""
        m = rec.get("msg")
        if rec.get("src") != "node" or not isinstance(m, dict) or m.get("type") != "obs":
            return None
        if m.get("modality", "ble") != "ble":
            return None
        rx = m.get("observer_id") or rec.get("observer_id")
        mode, scfg = self.scan.get(rx, (None, None))
        boot = rec.get("boot_id")
        return {
            "session_id": self.session_id, "experiment_id": self.experiment_id,
            "receiver_id": rx, "receiver_hw": self.hw.get(rx),
            "t_rx_dev_ms": _i(m.get("t_dev_ms")), "t_host_ms": _i(rec.get("t_host_ms")),
            "boot_id": str(boot) if boot is not None else None,
            "src_key": _s(m.get("device_token")),
            "addr_kind": _s(m.get("ble_addr_kind")), "rssi_dbm": _i(m.get("rssi_dbm")),
            "pdu_type": _s(m.get("ble_pdu_type")), "adv_props": _s(m.get("ble_adv_props")),
            "adv_raw_hex": None, "adv_len": _i(m.get("ble_data_len")), "ad_types": _s(m.get("ble_ad_types")),
            "flags": _s(m.get("ble_flags")), "company_id": _s(m.get("ble_company_id")),
            "mfg_len": _i(m.get("ble_mfg_len")), "mfg_data_hex": None,
            "service_uuids": _s(m.get("ble_service_uuids")), "service_data_hex": None,
            "name_pattern_id": resolve_name_pattern(m.get("ble_name_pattern"), self.patterns),
            "local_name": None, "tx_power_dbm": _i(m.get("ble_tx_power_dbm")),
            "primary_phy": _s(m.get("ble_primary_phy")), "secondary_phy": _s(m.get("ble_secondary_phy")),
            "scan_mode": mode, "scan_cfg": scfg, "channel": _i(m.get("channel")),
            "detail": "ble_data_len" in m,
        }


CONTENT_KEYS = ("pdu_type", "addr_kind", "adv_props", "adv_len", "ad_types", "flags", "company_id",
                "mfg_len", "service_uuids", "name_pattern_id", "tx_power_dbm", "primary_phy", "secondary_phy")


def _content(row: dict) -> tuple:
    return tuple(row[k] for k in CONTENT_KEYS)


# ---------------------------------------------------------------- 시계 오프셋

class ClockModel:
    """(수신기, 부팅/구간) 별 오프셋 off(t_dev) 를 구간 표본으로 추정·보간한다."""

    def __init__(self):
        self.sync: dict[tuple, dict[int, float]] = defaultdict(dict)   # key → bin → min(d)
        self.sync_n: dict[tuple, int] = defaultdict(int)
        self.env: dict[tuple, dict[int, float]] = defaultdict(dict)    # key → bin → max(d)

    def add_sync(self, key, t_dev, t_ref):
        d = t_dev - t_ref
        b = t_dev // CLOCK_BIN_MS
        cur = self.sync[key].get(b)
        self.sync[key][b] = d if cur is None else min(cur, d)
        self.sync_n[key] += 1

    def add_obs(self, key, t_dev, t_host):
        d = t_dev - t_host
        b = t_dev // CLOCK_BIN_MS
        cur = self.env[key].get(b)
        self.env[key][b] = d if cur is None else max(cur, d)

    def table(self) -> dict[tuple, tuple[str, float, float, int, float]]:
        """key → (source, slope, intercept, n_bins, span_ms). off(t_dev) = slope·t_dev + intercept.

        구간(60 s) 극값들에 직선을 맞춘 뒤, sync 는 최소 잔차가 0 이 되도록(하한 포락선),
        obs_envelope 는 최대 잔차가 0 이 되도록(상한 포락선) 평행 이동한다. 구간 극값이 3개 미만이거나
        표본 구간이 10분보다 짧으면 드리프트를 추정하지 않고 상수(전체 극값)를 쓴다.
        """
        out = {}
        for key in set(self.sync) | set(self.env):
            if self.sync_n.get(key, 0) >= SYNC_MIN_SAMPLES:
                src, bins, lower = "sync", self.sync[key], True
            elif self.env.get(key):
                src, bins, lower = "obs_envelope", self.env[key], False
            else:
                continue
            bs = np.array(sorted(bins), dtype=np.int64)
            xs = (bs * CLOCK_BIN_MS + CLOCK_BIN_MS // 2).astype(np.float64)
            ys = np.array([bins[b] for b in bs], dtype=np.float64)
            span = float(xs[-1] - xs[0]) if len(xs) > 1 else 0.0
            if len(xs) >= 3 and span >= 10 * CLOCK_BIN_MS:
                slope, icpt = np.polyfit(xs - xs[0], ys, 1)
                icpt = icpt - slope * xs[0]
                res = ys - (slope * xs + icpt)
                icpt += res.min() if lower else res.max()
            else:
                slope, icpt = 0.0, float(ys.min() if lower else ys.max())
            out[key] = (src, float(slope), float(icpt), len(xs), span)
        return out


def _seg_key(state: dict, rx: str, boot, t_dev) -> tuple:
    """boot_id 가 있으면 (rx, boot), 없으면 t_dev 역행으로 나눈 (rx, 'seg<n>')."""
    if boot is not None:
        return (rx, str(boot))
    if t_dev is None:
        return (rx, "seg0")
    seg, last = state.get(rx, (0, None))
    if last is not None and t_dev < last - SEG_BACKJUMP_MS:
        seg += 1
    state[rx] = (seg, t_dev)
    return (rx, f"seg{seg}")


# ---------------------------------------------------------------- 파일 1개 변환

def _raw_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 22), b""):
            h.update(blk)
    return h.hexdigest()


def ingest_file(path: str, out_path: str, session_id: str, glasses_pattern: str, chunk_rows: int,
                hw: dict, scan_by_exp: dict, sub_interval_ms: int) -> dict:
    """원본 1개를 변환해 최종 파케이를 쓰고, 통계·정답 행을 dict 로 돌려준다(작업자 프로세스에서 실행)."""
    t_start = time.time()
    path, out_path = Path(path), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".tmp.parquet")
    sha = hashlib.sha256()
    header, ctx = None, None
    cols: dict[str, list] = {c: [] for c in OBS_COLUMNS}
    writer = None
    n_lines = n_bad = n_obs = n_nonble = 0
    last_t_host = None
    first_t_host = None
    markers, trials, fp_sessions, src_counts = [], [], [], defaultdict(int)
    clock = ClockModel()
    seg_state: dict = {}
    rowseg: list = []          # 행별 clock key (2차에서 사용) → 정수 id 로 저장
    seg_ids: dict[tuple, int] = {}
    seg_col: list[int] = []
    hb_first: dict[tuple, dict] = {}
    hb_last: dict[tuple, dict] = {}
    udp_last: dict[str, dict] = {}
    # 중복·반복 보고 통계
    dup_last: dict[str, tuple] = {}         # rx → (t_dev, set(content+rssi))
    n_exact_dup = 0
    rep_last: dict[tuple, tuple] = {}       # (rx, token) → (t_dev, content)
    rep_hist = {"same_ms": 0, "lt5ms": 0, f"lt{sub_interval_ms}ms": 0, "ge_sub": 0}
    tok: dict[str, list] = {}               # token → [n_obs, n_pattern, rx set]

    def flush():
        nonlocal writer, cols, seg_col
        if not cols["session_id"]:
            return
        cols["_seg"] = seg_col
        arrays = {c: cols[c] for c in OBS_COLUMNS}
        tbl = pa.Table.from_pydict(arrays, schema=OBS_SCHEMA).append_column("_seg", pa.array(seg_col, pa.int32()))
        if writer is None:
            writer = pq.ParquetWriter(tmp_path, tbl.schema, compression="zstd")
        writer.write_table(tbl)
        cols = {c: [] for c in OBS_COLUMNS}
        seg_col = []

    with open(path, "rb") as fh:
        for raw in fh:
            sha.update(raw)
            n_lines += 1
            if not raw.strip():
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                n_bad += 1
                continue
            src = rec.get("src")
            src_counts[src] += 1
            th = rec.get("t_host_ms")
            if isinstance(th, (int, float)):
                last_t_host = th if last_t_host is None else max(last_t_host, th)
                first_t_host = th if first_t_host is None else min(first_t_host, th)
            if src == "session" and header is None:
                header = rec
                scan = scan_by_exp.get(rec.get("experiment_id"), {})
                ctx = SessionContext(session_id, header, hw, scan)
                continue
            if src == "node":
                m = rec.get("msg")
                if not isinstance(m, dict):
                    continue
                typ = m.get("type")
                if typ == "obs":
                    if ctx is None:
                        ctx = SessionContext(session_id, None, hw, {})
                    row = ctx.obs_row(rec)
                    if row is None:
                        n_nonble += 1
                        continue
                    rx, td = row["receiver_id"], row["t_rx_dev_ms"]
                    key = _seg_key(seg_state, rx, row["boot_id"], td)
                    if td is not None and row["t_host_ms"] is not None:
                        clock.add_obs(key, td, row["t_host_ms"])
                    content = _content(row)
                    # 정확한 반복 보고: 같은 수신기·같은 t_dev·같은 토큰·같은 내용·같은 RSSI
                    full = (row["src_key"], row["rssi_dbm"]) + content
                    lt = dup_last.get(rx)
                    if lt is not None and lt[0] == td:
                        is_dup = full in lt[1]
                        lt[1].add(full)
                    else:
                        is_dup = False
                        dup_last[rx] = (td, {full})
                    n_exact_dup += is_dup
                    # 같은 수신기·토큰·내용(RSSI 무관)의 반복 간격 분포
                    rk = (rx, row["src_key"])
                    prev = rep_last.get(rk)
                    if prev is not None and prev[1] == content and td is not None and prev[0] is not None and not is_dup:
                        dt = td - prev[0]
                        if dt == 0:
                            rep_hist["same_ms"] += 1
                        elif 0 < dt < 5:
                            rep_hist["lt5ms"] += 1
                        elif 0 < dt < sub_interval_ms:
                            rep_hist[f"lt{sub_interval_ms}ms"] += 1
                        elif dt >= sub_interval_ms:
                            rep_hist["ge_sub"] += 1
                    rep_last[rk] = (td, content)
                    row["is_exact_dup"] = is_dup
                    row["t_aligned_ms"] = row["clock_offset_ms"] = row["uplink_delay_ms"] = None
                    row["clock_source"] = None
                    for c in OBS_COLUMNS:
                        cols[c].append(row[c])
                    sid = seg_ids.setdefault(key, len(seg_ids))
                    seg_col.append(sid)
                    n_obs += 1
                    t = tok.get(row["src_key"])
                    if t is None:
                        t = tok[row["src_key"]] = [0, 0, set()]
                    t[0] += 1
                    if row["name_pattern_id"] and glasses_pattern in row["name_pattern_id"].split(";"):
                        t[1] += 1
                    t[2].add(rx)
                    if len(cols["session_id"]) >= chunk_rows:
                        flush()
                elif typ == "sync":
                    if m.get("src", "host") != "host":
                        continue
                    td, tr = _i(m.get("t_dev_ms")), _i(m.get("t_ref_ms"))
                    if td is None or tr is None:
                        continue
                    key = _seg_key(seg_state, m.get("observer_id"), rec.get("boot_id"), td)
                    clock.add_sync(key, td, tr)
                elif typ == "hb" and "n_rx" in m:
                    k = (m.get("observer_id"), str(rec.get("boot_id")))
                    hb_first.setdefault(k, m)
                    hb_last[k] = m
            elif src == "udp_stats":
                for rx, v in (rec.get("udp") or {}).items():
                    if isinstance(v, dict):
                        udp_last[f"{rx}|{v.get('boot_id')}"] = v
            elif src == "marker":
                markers.append(rec)
            elif src == "trial":
                trials.append(rec)
            elif src == "fp_session":
                fp_sessions.append(rec)
    flush()
    if writer is not None:
        writer.close()
    t0 = header.get("t_host_ms") if header else first_t_host

    # ---- 2차: 정렬 컬럼 채우기
    ctab = clock.table()
    seg_inv = {v: k for k, v in seg_ids.items()}
    n_by_source = defaultdict(int)
    if tmp_path.exists():
        pf = pq.ParquetFile(tmp_path)
        out_writer = pq.ParquetWriter(out_path, OBS_SCHEMA, compression="zstd")
        for batch in pf.iter_batches(batch_size=chunk_rows):
            tbl = pa.Table.from_batches([batch])
            seg = tbl.column("_seg").to_numpy()
            tdev = tbl.column("t_rx_dev_ms").to_pandas().to_numpy(dtype="float64", na_value=np.nan)
            thost = tbl.column("t_host_ms").to_numpy().astype("float64")
            off = np.full(len(seg), np.nan)
            srcs = np.full(len(seg), "host", dtype=object)
            for sid in np.unique(seg):
                key = seg_inv[int(sid)]
                if key not in ctab:
                    continue
                s, slope, icpt = ctab[key][:3]
                idx = (seg == sid) & ~np.isnan(tdev)
                off[idx] = slope * tdev[idx] + icpt
                srcs[idx] = s
            rx_host = tdev - off
            has = ~np.isnan(rx_host)
            t_al = np.where(has, np.round(rx_host), thost) - t0
            delay = np.where(has, thost - rx_host, np.nan)
            for s in ("sync", "obs_envelope", "host"):
                n_by_source[s] += int((srcs == s).sum())
            tbl = tbl.drop(["_seg", "t_aligned_ms", "clock_offset_ms", "uplink_delay_ms", "clock_source"])
            tbl = tbl.append_column("t_aligned_ms", pa.array(t_al.astype(np.int64)))
            tbl = tbl.append_column("clock_offset_ms", pa.array(off, mask=np.isnan(off)))
            tbl = tbl.append_column("uplink_delay_ms", pa.array(delay, mask=np.isnan(delay)))
            tbl = tbl.append_column("clock_source", pa.array(list(srcs), pa.string()))
            out_writer.write_table(tbl.select(OBS_COLUMNS).cast(OBS_SCHEMA))
        out_writer.close()
        tmp_path.unlink()

    # ---- 시계 요약
    clock_rows = []
    for key, (s, slope, icpt, nb, span) in sorted(ctab.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        clock_rows.append({"receiver_id": key[0], "boot_or_seg": key[1], "source": s, "n_bins": nb,
                           "span_min": round(span / 60000, 1), "drift_ppm": round(slope * 1e6, 2) if slope else None})

    # ---- 하트비트(수신기 쪽 누락)
    hb_rows = []
    for k, last in hb_last.items():
        first = hb_first[k]
        d = {"receiver_id": k[0], "boot_id": k[1]}
        for f in ("n_rx", "n_out", "n_drop", "n_filtered", "n_trunc", "n_net_drop"):
            if f in last and f in first:
                d[f"d_{f}"] = int(last[f]) - int(first[f])
        hb_rows.append(d)
    udp_rows = [{"receiver_boot": k, **{f: v.get(f) for f in ("datagrams_received", "datagrams_lost",
                                                               "duplicates", "reordered")}}
                for k, v in udp_last.items()]

    # ---- 정답: 토큰 라벨
    attributed = any(v[1] > 0 for v in tok.values())
    labels = []
    for tk, (n, npat, rxs) in tok.items():
        if tk is None:
            continue
        if not attributed:
            lab, srcl = UNLABELED, "session_not_attributed"
        elif npat > 0:
            lab, srcl = GLASSES, "name_pattern_attribution"
        else:
            lab, srcl = OTHER, "attributed_session_not_matched"
        labels.append({"session_id": session_id, "src_key": tk, "label": lab, "label_source": srcl,
                       "n_obs": n, "n_pattern_match": npat, "n_receivers": len(rxs)})

    # ---- 정답: 구간
    t_end = last_t_host
    intervals = _intervals(session_id, markers, trials, fp_sessions, t0, t_end)

    stem = path.stem
    return {
        "session_id": session_id, "file": str(path), "sha256": sha.hexdigest(), "bytes": path.stat().st_size,
        "out": str(out_path), "experiment_id": (header or {}).get("experiment_id", session_id.split("/")[0]),
        "data_status": (header or {}).get("data_status", "unknown"),
        "patterns": list(((header or {}).get("watch") or {}).get("name_patterns") or []),
        "date": f"{stem[0:4]}-{stem[4:6]}-{stem[6:8]}" if re.match(r"\d{8}T", stem) else None,
        "t0_host_ms": t0, "duration_ms": (t_end - t0) if (t_end is not None and t0 is not None) else None,
        "n_lines": n_lines, "n_bad_lines": n_bad, "n_obs": n_obs, "n_nonble_obs": n_nonble,
        "n_exact_dup": n_exact_dup, "repeat_gap_hist": rep_hist, "src_counts": dict(src_counts),
        "n_tokens": len(tok), "attributed": attributed,
        "n_glasses_pattern_obs": int(sum(v[1] for v in tok.values())),
        "n_glasses_token_obs": int(sum(v[0] for v in tok.values() if v[1] > 0)),
        "receivers": sorted({str(k[0]) for k in seg_ids}),
        "clock_source_rows": dict(n_by_source), "clock": clock_rows, "heartbeat": hb_rows, "udp": udp_rows,
        "labels": labels, "intervals": intervals, "elapsed_s": round(time.time() - t_start, 2),
        "adapter_version": ADAPTER_VERSION,
    }


def _intervals(session_id, markers, trials, fp_sessions, t0, t_end) -> list[dict]:
    """마커(장치 상태 트랙 / 그 밖 트랙)·시행·fp_session 을 세션 상대 시각 구간으로 만든다."""
    rows = []
    if t0 is None:
        return rows

    def base(kind, s, e):
        return {"session_id": session_id, "kind": kind, "start_ms": int(s - t0),
                "end_ms": int(e - t0) if e is not None else None, "state": None, "device_state": None,
                "wearer_id": None, "seat_id": None, "trial_id": None, "indoor_outdoor": None,
                "glasses_powered": None}

    for track in ("device_state", "other_marker"):
        ms = sorted((m for m in markers if (m.get("state") in DEVICE_STATES) == (track == "device_state")),
                    key=lambda m: m["t_host_ms"])
        for i, m in enumerate(ms):
            e = ms[i + 1]["t_host_ms"] if i + 1 < len(ms) else t_end
            r = base(f"marker_{track}", m["t_host_ms"], e)
            r["state"] = m.get("state")
            if track == "device_state":
                r["device_state"] = m.get("state")
                r["glasses_powered"] = _powered(m.get("state"))
            rows.append(r)
    starts = {}
    for tr in sorted(trials, key=lambda r: r["t_host_ms"]):
        k = (tr.get("trial_id"), tr.get("attempt"))
        if tr.get("action") == "start":
            starts[k] = tr
        elif tr.get("action") == "end" and k in starts:
            s = starts.pop(k)
            r = base("trial", s["t_host_ms"], tr["t_host_ms"])
            r.update(state=s.get("label"), device_state=s.get("device_state"), wearer_id=s.get("wearer_id"),
                     seat_id=s.get("seat_id"), trial_id=s.get("trial_id"),
                     glasses_powered=_powered(s.get("device_state")))
            rows.append(r)
    for k, s in starts.items():  # 끝 줄이 없는 시행(중단) — 기록 끝까지
        r = base("trial_unterminated", s["t_host_ms"], t_end)
        r.update(state=s.get("label"), device_state=s.get("device_state"), wearer_id=s.get("wearer_id"),
                 seat_id=s.get("seat_id"), trial_id=s.get("trial_id"), glasses_powered=_powered(s.get("device_state")))
        rows.append(r)
    for f in fp_sessions:
        r = base("fp_session", t0, t_end)
        r.update(device_state=f.get("device_state"), wearer_id=f.get("wearer_id"),
                 glasses_powered=_powered(f.get("device_state")))
        rows.append(r)
    return rows


def _powered(state):
    if state == "off":
        return False
    if state in DEVICE_STATES and state != "in_case":
        return True
    return None


# ---------------------------------------------------------------- 전체 실행

def list_raw_files(cfg: dict, sessions: list[str] | None = None) -> list[tuple[str, Path]]:
    root = Path(cfg["paths"]["raw_root"])
    out = []
    for exp in sessions or cfg["ingest"]["sessions"]:
        for p in sorted((root / exp / "live").glob("*.jsonl")):
            out.append((f"{exp}/{p.stem}", p))
    return out


def run_ingest(cfg: dict, sessions: list[str] | None = None, workers: int | None = None,
               files: list[tuple[str, Path]] | None = None) -> dict:
    """원본 → data/obs/<EXP>/<stem>.parquet, data/labels/*.parquet, data/ingest_manifest.json."""
    import pandas as pd

    from .manifest import write_json
    from .resources import peak_rss_mb

    ddir = Path(cfg["paths"]["data_dir"])
    files = files or list_raw_files(cfg, sessions)
    if not files:
        raise SystemExit("변환할 원본 JSONL 이 없습니다")
    hw = receiver_hw_map(cfg["paths"]["collectors_dir"])
    exps = sorted({sid.split("/")[0] for sid, _ in files})
    scan_by_exp = {e: scan_settings(cfg["paths"]["experiments_dir"], e) for e in exps}
    ic = cfg["ingest"]
    workers = workers or ic["workers"]
    files = sorted(files, key=lambda f: -f[1].stat().st_size)
    results = []
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(ingest_file, str(p), str(ddir / "obs" / f"{sid}.parquet"), sid, ic["glasses_pattern"],
                          ic["chunk_rows"], hw, scan_by_exp, ic["sub_interval_ms"]): sid for sid, p in files}
        for f in as_completed(futs):
            r = f.result()
            results.append(r)
            print(f"[ingest] {r['session_id']}: obs {r['n_obs']:,} 토큰 {r['n_tokens']:,} "
                  f"귀속 {'예' if r['attributed'] else '아니오'} 안경패턴 {r['n_glasses_pattern_obs']} "
                  f"({r['elapsed_s']} s)", flush=True)
    results.sort(key=lambda r: r["session_id"])
    statuses = {r["data_status"] for r in results}
    if len(statuses) > 1:
        raise SystemExit(f"data_status 가 섞여 있습니다: {statuses} — 실측과 합성을 같은 data_dir 에 넣지 않습니다")
    lab = ddir / "labels"
    lab.mkdir(parents=True, exist_ok=True)
    src_labels = pd.DataFrame([x for r in results for x in r["labels"]])
    src_labels["physical_device_id"] = np.where(src_labels["label"] == GLASSES, ic["physical_device_id"], None)
    src_labels.to_parquet(lab / "src_labels.parquet", index=False)
    iv = pd.DataFrame([x for r in results for x in r["intervals"]],
                      columns=["session_id", "kind", "start_ms", "end_ms", "state", "device_state", "wearer_id",
                               "seat_id", "trial_id", "indoor_outdoor", "glasses_powered"])
    iv.to_parquet(lab / "intervals.parquet", index=False)
    sess_cols = ["session_id", "experiment_id", "date", "data_status", "sha256", "bytes", "t0_host_ms",
                 "duration_ms", "n_obs", "n_tokens", "attributed", "n_glasses_pattern_obs", "n_glasses_token_obs",
                 "n_exact_dup"]
    sess = pd.DataFrame([{k: r[k] for k in sess_cols} for r in results])
    sess["receivers"] = [";".join(r["receivers"]) for r in results]
    sess["n_receivers"] = [len(r["receivers"]) for r in results]
    sess.to_parquet(lab / "sessions.parquet", index=False)
    manifest = {
        "adapter_version": ADAPTER_VERSION, "data_status": statuses.pop(), "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "elapsed_s": round(time.time() - t0, 1), "workers": workers, "peak_rss_mb_main": peak_rss_mb(),
        "sessions": {r["session_id"]: {k: v for k, v in r.items() if k not in ("labels", "intervals")} for r in results},
    }
    write_json(ddir / "ingest_manifest.json", manifest)
    return manifest


def obs_path(cfg: dict, session_id: str) -> Path:
    return Path(cfg["paths"]["data_dir"]) / "obs" / f"{session_id}.parquet"


def default_workers() -> int:
    return max(1, min(6, (os.cpu_count() or 2) // 3))
