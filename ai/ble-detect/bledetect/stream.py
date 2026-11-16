"""replay / live: 한 스트림 → bin 틱마다 특징기가 창을 한 번 만들고 → 같은 WindowBatch 를 모델별 제한 큐로 나눠 준다.

- 특징 계산은 오프라인과 같은 Featurizer._compute(transform_at) 를 쓴다(테스트로 같음을 확인).
- 모델마다 작업 스레드 1개 + 크기 제한 큐. 느린 모델은 drop_oldest(가장 오래된 묶음 버림) 또는 block.
- 모델별 지연(큐 대기 포함/추론만), 버린 묶음 수, 최대 큐 깊이를 기록한다(= 네 모델 동시 실행 지연).
- 출력: runs/replay|live/<stamp>/predictions_<model>.parquet, alerts_<model>.parquet, stream_stats.json
- 틱 처리 시점: replay(aligned 순서)는 관측 시각 순서대로 넣고 창 끝 E 이하가 모두 들어오면 처리.
  host 순서·live 는 도착 시각(t_host − t0) 이 E + lateness_s 를 넘을 때 처리하고, 그 뒤 도착한 E 이하 관측은 late 로 센다.
"""

from __future__ import annotations

import json
import queue
import socket
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from .adapter import SessionContext, receiver_hw_map
from .alert import AlertParams, AlertTracker, merge_events
from .features import OBS_INPUT_COLUMNS, Featurizer
from .interface import WindowBatch, predictions_to_frame
from .manifest import hardware_info, read_json, run_stamp, write_json
from .resources import apply_thread_caps, peak_rss_mb
from .runner import load_detector
from .windows import load_featurizer, load_session_obs, session_end_ms

BUF_COLUMNS = list(dict.fromkeys(list(OBS_INPUT_COLUMNS) + ["t_rx_dev_ms", "t_host_ms", "name_pattern_id", "session_id"]))


class ObsBuffer:
    """최근 (window + tsl_cap) 길이의 관측만 보관."""

    def __init__(self, keep_ms: int):
        self.keep_ms = keep_ms
        self.parts: list[pd.DataFrame] = []
        self.df = pd.DataFrame(columns=BUF_COLUMNS)

    def add(self, df: pd.DataFrame):
        if len(df):
            self.parts.append(df)

    def snapshot(self, end: int) -> pd.DataFrame:
        if self.parts:
            import warnings
            warnings.simplefilter("ignore", FutureWarning)
            self.df = pd.concat([self.df] + self.parts, ignore_index=True) if len(self.df) else \
                pd.concat(self.parts, ignore_index=True)
            self.parts = []
        lo = end - self.keep_ms
        if len(self.df) and int(self.df["t_aligned_ms"].min()) <= lo:
            self.df = self.df[self.df["t_aligned_ms"].to_numpy() > lo].reset_index(drop=True)
        return self.df


class ModelWorker(threading.Thread):
    def __init__(self, det, qmax: int, policy: str, alert_p: AlertParams):
        super().__init__(daemon=True, name=f"worker-{det.model_id}")
        self.det, self.policy = det, policy
        self.q: queue.Queue = queue.Queue(maxsize=qmax)
        self.frames: list[pd.DataFrame] = []
        self.lat_total, self.lat_model = [], []
        self.drops = 0
        self.max_depth = 0
        self.alert_p = alert_p
        self.trackers: dict[tuple, AlertTracker] = {}
        self.error: str | None = None

    def submit(self, batch: WindowBatch):
        item = (time.perf_counter(), batch)
        if self.policy == "block":
            self.q.put(item)
        else:
            while True:
                try:
                    self.q.put_nowait(item)
                    break
                except queue.Full:
                    try:
                        self.q.get_nowait()
                        self.q.task_done()
                        self.drops += 1
                    except queue.Empty:
                        pass
        self.max_depth = max(self.max_depth, self.q.qsize())

    def run(self):
        while True:
            item = self.q.get()
            if item is None:
                self.q.task_done()
                break
            t_enq, b = item
            try:
                t = time.perf_counter()
                preds = self.det.predict(b)
                done = time.perf_counter()
                f = predictions_to_frame(preds)
                f["infer_ms"] = (done - t) * 1000 / max(len(b), 1)
                f["session_id"] = b.meta["session_id"].to_numpy()
                act = np.zeros(len(f), dtype=bool)
                for i, (sid, sk, e, pc) in enumerate(zip(f["session_id"], f["src_key"], f["window_end"], f["pred_class"])):
                    tr = self.trackers.get((sid, sk))
                    if tr is None:
                        tr = self.trackers[(sid, sk)] = AlertTracker(self.alert_p)
                    act[i] = tr.update(int(e), pc)
                f["alert_active"] = act
                self.frames.append(f)
                self.lat_model.append((done - t) * 1000)
                self.lat_total.append((done - t_enq) * 1000)
            except Exception as e:  # noqa: BLE001 — 한 모델 오류가 다른 모델을 멈추지 않게
                self.error = repr(e)
            finally:
                self.q.task_done()

    def stop(self):
        self.q.put(None)

    def alerts(self) -> pd.DataFrame:
        rows = []
        for (sid, sk), tr in self.trackers.items():
            for e in tr.finish():
                rows.append({"session_id": sid, "src_key": sk, **e})
        return pd.DataFrame(rows, columns=["session_id", "src_key", "start_ms", "end_ms", "n_updates", "censored"])


class StreamEngine:
    def __init__(self, cfg: dict, featurizer: Featurizer, detectors: list, session_id: str,
                 record_windows: bool = False):
        self.cfg, self.f, self.session_id = cfg, featurizer, session_id
        rc = cfg["replay"]
        self.alert_p = AlertParams.from_cfg(cfg["alert"], cfg["window"]["hop_s"])
        self.workers = [ModelWorker(d, int(rc["queue_max"]), rc["drop_policy"], self.alert_p) for d in detectors]
        for w in self.workers:
            w.start()
        self.buf = ObsBuffer(max(featurizer.p.window_ms, getattr(featurizer, "history_ms", 0)) + featurizer.p.cap_ms)
        self.hop = featurizer.p.hop_ms
        self.next_end = self.hop
        self.feat_ms: list[float] = []
        self.n_ticks = 0
        self.n_windows = 0
        self.n_late = 0
        self.max_processed_end = 0
        self.recorded: list[dict] = []
        self.record = record_windows

    def add(self, df: pd.DataFrame):
        if len(df):
            late = int((df["t_aligned_ms"].to_numpy() <= self.max_processed_end).sum())
            self.n_late += late
        self.buf.add(df)

    def tick_until(self, watermark_ms: int):
        """창 끝 E ≤ watermark 인 틱을 차례로 처리."""
        while self.next_end <= watermark_ms:
            self._tick(self.next_end)
            self.next_end += self.hop

    def _tick(self, end: int):
        t = time.perf_counter()
        snap = self.buf.snapshot(end)
        snap_le = snap[snap["t_aligned_ms"].to_numpy() <= end] if len(snap) else snap
        out = self.f.transform_at(snap_le, end) if len(snap_le) else None
        self.feat_ms.append((time.perf_counter() - t) * 1000)
        self.n_ticks += 1
        self.max_processed_end = end
        if out is None or len(out["window_end"]) == 0:
            return
        n = len(out["window_end"])
        self.n_windows += n
        if self.record:
            self.recorded.append(out)
        meta = pd.DataFrame({"session_id": self.session_id, "src_key": out["src_key"].astype(str),
                             "window_start": out["window_end"] - self.f.p.window_ms, "window_end": out["window_end"],
                             "n_obs": out["n_obs"], "n_receivers": out["n_receivers"]})
        frozen = snap_le

        def raw(i, meta=meta, frozen=frozen):
            r = meta.iloc[i]
            tt = frozen["t_aligned_ms"].to_numpy()
            return frozen[(frozen["src_key"].to_numpy() == r["src_key"]) & (tt > r["window_start"]) & (tt <= r["window_end"])]

        def sess_obs(sid, frozen=frozen):
            return frozen

        b = WindowBatch(meta, out["tabular"], out["seq"], out["mask"], out["tsl"], out["pad"], self.f.seq_features, raw,
                        session_obs_fn=sess_obs)
        for w in self.workers:
            w.submit(b)

    def close(self, out_dir: Path, extra: dict) -> dict:
        for w in self.workers:
            w.stop()
        for w in self.workers:
            w.join()
        out_dir.mkdir(parents=True, exist_ok=True)
        stats = {"session_id": self.session_id, "ticks": self.n_ticks, "windows": self.n_windows,
                 "late_obs": self.n_late, "featurize_ms_per_tick": _pct(self.feat_ms),
                 "latency_mode": "all_models_concurrent (모델별 스레드, 같은 묶음 공유)", "models": {}, **extra}
        for w in self.workers:
            mid = w.det.model_id
            pf = pd.concat(w.frames, ignore_index=True) if w.frames else predictions_to_frame([])
            pf.to_parquet(out_dir / f"predictions_{mid}.parquet", index=False)
            al = w.alerts()
            al.to_parquet(out_dir / f"alerts_{mid}.parquet", index=False)
            stats["models"][mid] = {"batches_done": len(w.lat_model), "dropped_batches": w.drops,
                                    "max_queue_depth": w.max_depth, "latency_total_ms_per_batch": _pct(w.lat_total),
                                    "latency_model_ms_per_batch": _pct(w.lat_model), "predictions": int(len(pf)),
                                    "alert_events": int(len(al)), "error": w.error,
                                    "uses_label_source": bool(w.det.uses_label_source)}
        stats["peak_rss_mb"] = peak_rss_mb()
        write_json(out_dir / "stream_stats.json", stats)
        return stats


def _pct(v):
    if not v:
        return None
    a = np.asarray(v, float)
    return {"n": int(len(a)), "p50": float(np.quantile(a, 0.5)), "p95": float(np.quantile(a, 0.95)), "max": float(a.max())}


def _detectors(cfg, models, split="default"):
    return [load_detector(cfg, m, split=split)[0] for m in models]


def replay_frames(cfg: dict, featurizer: Featurizer, detectors: list, session_id: str, speed: float = 0.0,
                  order: str = "aligned", max_seconds: float | None = None, out_dir: Path | None = None,
                  record_windows: bool = False, df: pd.DataFrame | None = None) -> tuple[dict, StreamEngine]:
    """세션을 원래 시간 순서로 흘려 보낸다(speed=0 이면 최대 속도)."""
    if df is None:
        df = load_session_obs(cfg, session_id, [c for c in BUF_COLUMNS if c != "session_id"] + ["is_exact_dup", "t_host_ms"])
        df = df.loc[:, ~df.columns.duplicated()]
    end_last = session_end_ms(df, featurizer.p.hop_ms)
    if "is_exact_dup" in df.columns:
        df = df[~df["is_exact_dup"].fillna(False).astype(bool)].reset_index(drop=True)
    if max_seconds:
        lim = int(max_seconds * 1000)
        df = df[df["t_aligned_ms"] <= lim].reset_index(drop=True)
        end_last = min(end_last, -(-lim // featurizer.p.hop_ms) * featurizer.p.hop_ms)
    eng = StreamEngine(cfg, featurizer, detectors, session_id, record_windows)
    lateness = int(round(cfg["window"]["lateness_s"] * 1000))
    t_wall0 = time.perf_counter()
    if order == "host":
        t0 = int((df["t_host_ms"] - df["t_aligned_ms"]).min()) if len(df) else 0  # 대략적 머리 시각
        arr = (df["t_host_ms"].to_numpy() - t0)
        idx = np.argsort(arr, kind="stable")
        df, clock = df.iloc[idx].reset_index(drop=True), arr[idx]
    else:
        clock = df["t_aligned_ms"].to_numpy()
    lag = lateness if order == "host" else 0
    i, n = 0, len(df)
    end = eng.next_end
    while end <= end_last:
        j = int(np.searchsorted(clock, end + lag, side="right"))
        if j > i:
            eng.add(df.iloc[i:j])
            i = j
        if speed and speed > 0:
            due = (end / 1000.0) / speed
            now = time.perf_counter() - t_wall0
            if due > now:
                time.sleep(due - now)
        eng.tick_until(end)
        end = eng.next_end
    eng.tick_until(end_last)
    stats = None
    if out_dir is not None:
        stats = eng.close(out_dir, {"mode": "replay", "order": order, "speed": speed,
                                    "wall_s": round(time.perf_counter() - t_wall0, 2), "obs": n})
    return stats, eng


def run_replay(cfg, models, session_id, speed, split, order, max_seconds):
    apply_thread_caps(cfg["resources"])
    f = load_featurizer(cfg, split)
    dets = _detectors(cfg, models, split)
    out = Path(cfg["paths"]["runs_dir"]) / "replay" / f"{run_stamp()}_{session_id.replace('/', '__')}"
    ingest = read_json(Path(cfg["paths"]["data_dir"]) / "ingest_manifest.json")
    stats, _ = replay_frames(cfg, f, dets, session_id, speed, order, max_seconds, out)
    stats["data_status"] = ingest["data_status"]
    stats["hardware"] = hardware_info()
    write_json(out / "stream_stats.json", stats)
    print(f"[replay] {session_id}: 틱 {stats['ticks']}, 창 {stats['windows']:,}, {stats['wall_s']} s → {out}")
    for k, v in stats["models"].items():
        print(f"  {k}: 묶음 {v['batches_done']}, 버림 {v['dropped_batches']}, 지연 p95 "
              f"{(v['latency_total_ms_per_batch'] or {}).get('p95')} ms, 경보 {v['alert_events']}"
              f"{' [CIRCULAR]' if v['uses_label_source'] else ''}{' 오류 ' + v['error'] if v['error'] else ''}")
    return out


# ---------------------------------------------------------------- live

class OnlineClock:
    """실시간 시계 정렬: sync 표본 ≥3 이면 min(t_dev − t_ref), 아니면 지금까지의 max(t_dev − t_host).

    오프라인 ingest 의 직선 맞춤과 달리 누적 추정이라 초반 값이 다를 수 있다(문서화된 차이).
    """

    def __init__(self):
        self.sync: dict = {}
        self.sync_n: dict = defaultdict(int)
        self.env: dict = {}

    def add_sync(self, key, t_dev, t_ref):
        d = t_dev - t_ref
        self.sync[key] = min(self.sync.get(key, d), d)
        self.sync_n[key] += 1

    def aligned(self, key, t_dev, t_host) -> int:
        if t_dev is None:
            return t_host
        d = t_dev - t_host
        self.env[key] = max(self.env.get(key, d), d)
        off = self.sync[key] if self.sync_n.get(key, 0) >= 3 else self.env[key]
        return int(round(t_dev - off))


def _line_source(source: str, stop: threading.Event, q: queue.Queue):
    if source == "stdin":
        for line in sys.stdin:
            if stop.is_set():
                break
            q.put(line)
    elif source.startswith("udp:"):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", int(source.split(":")[1])))
        s.settimeout(0.5)
        while not stop.is_set():
            try:
                data, _ = s.recvfrom(65535)
            except socket.timeout:
                continue
            for line in data.decode("utf-8", "replace").splitlines():
                q.put(line)
    elif source.startswith("tcp:"):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", int(source.split(":")[1])))
        srv.listen(1)
        srv.settimeout(0.5)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            with conn, conn.makefile("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    q.put(line)
                    if stop.is_set():
                        break
    else:
        raise ValueError(f"모르는 source: {source}")
    q.put(None)


def run_live(cfg, models, source, split, max_seconds=None):
    """make live 가 쓰는 것과 같은 JSONL 줄을 받아 실시간으로 탐지한다(Iot/ 수정 없음).

    예) tail -n +1 -F ~/aiglass/data/raw/<EXP>/live/<최신>.jsonl | python -m bledetect live --source stdin --models rule
    """
    apply_thread_caps(cfg["resources"])
    f = load_featurizer(cfg, split)
    dets = _detectors(cfg, models, split)
    hw = receiver_hw_map(cfg["paths"]["collectors_dir"])
    stop = threading.Event()
    q: queue.Queue = queue.Queue(maxsize=100_000)
    th = threading.Thread(target=_line_source, args=(source, stop, q), daemon=True)
    th.start()
    ctx = None
    t0 = None
    clock = OnlineClock()
    eng = None
    lateness = int(round(cfg["window"]["lateness_s"] * 1000))
    pending: list[dict] = []
    dup_last: dict = {}
    last_host = None
    wall0 = time.time()
    n_lines = 0
    while True:
        try:
            line = q.get(timeout=0.5)
        except queue.Empty:
            line = ""
        if line is None:
            break
        if max_seconds and time.time() - wall0 > max_seconds:
            break
        if not line or not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        n_lines += 1
        th_ms = rec.get("t_host_ms")
        if rec.get("src") == "session":
            ctx = SessionContext(f"live/{rec.get('experiment_id')}", rec, hw, {})
            t0 = th_ms
            continue
        if t0 is None and isinstance(th_ms, (int, float)):
            t0 = th_ms
            ctx = ctx or SessionContext("live/unknown", {"t_host_ms": t0}, hw, {})
        if eng is None and ctx is not None:
            eng = StreamEngine(cfg, f, dets, ctx.session_id)
        m = rec.get("msg")
        if isinstance(m, dict) and m.get("type") == "sync" and m.get("t_dev_ms") is not None:
            clock.add_sync((m.get("observer_id"), str(rec.get("boot_id"))), int(m["t_dev_ms"]), int(m["t_ref_ms"]))
            continue
        row = ctx.obs_row(rec) if ctx else None
        if row is None or row["src_key"] is None:
            continue
        key = (row["receiver_id"], str(row["boot_id"]))
        full = (row["src_key"], row["t_rx_dev_ms"], row["rssi_dbm"], row["pdu_type"], row["company_id"], row["service_uuids"])
        if dup_last.get(row["receiver_id"]) == full:
            continue
        dup_last[row["receiver_id"]] = full
        row["t_aligned_ms"] = clock.aligned(key, row["t_rx_dev_ms"], row["t_host_ms"]) - t0
        row["is_exact_dup"] = False
        pending.append({c: row.get(c) for c in BUF_COLUMNS})
        last_host = row["t_host_ms"]
        if len(pending) >= 200 or (last_host - t0 - lateness) >= eng.next_end:
            eng.add(pd.DataFrame(pending, columns=BUF_COLUMNS))
            pending = []
            eng.tick_until(int(last_host - t0 - lateness))
    stop.set()
    if eng is None:
        print("[live] 관측 줄이 없었습니다")
        return None
    if pending:
        eng.add(pd.DataFrame(pending, columns=BUF_COLUMNS))
    if last_host is not None:
        eng.tick_until(int(last_host - t0))
    out = Path(cfg["paths"]["runs_dir"]) / "live" / run_stamp()
    stats = eng.close(out, {"mode": "live", "source": source, "lines": n_lines,
                            "clock": "online cumulative (OnlineClock) — 오프라인 ingest 정렬과 다를 수 있음"})
    print(f"[live] 줄 {n_lines:,}, 틱 {stats['ticks']}, 창 {stats['windows']:,}, late {stats['late_obs']} → {out}")
    return out
