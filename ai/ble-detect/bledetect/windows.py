"""분할별 WindowSet 만들기·저장·불러오기, 세션 관측 읽기, 창 시각의 정답 문맥(device_state) 붙이기.

저장 위치: data/windows/<split>/featurizer.json, data/windows/<split>/<train|val|test>/
  meta.parquet, tabular.parquet, y.parquet(정답 — 모델 입력 아님), seq.npy, mask.npy, tsl.npy, pad.npy, manifest.json
"""

from __future__ import annotations

import time
import zlib
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from .config import load_config
from .features import OBS_INPUT_COLUMNS, Featurizer
from .interface import META_COLUMNS, WindowSet
from .manifest import read_json, write_json
from .schema import GLASSES, OTHER, UNLABELED
from .split import load_split

SUBSETS = ("train", "val", "test")


# ---------------------------------------------------------------- 세션 관측

def load_session_obs(cfg: dict, session_id: str, columns=None) -> pd.DataFrame:
    """세션 관측을 (t_aligned_ms, receiver_id, 파일 순서) 로 안정 정렬해 읽는다. 오프라인·replay 공용 순서."""
    p = Path(cfg["paths"]["data_dir"]) / "obs" / f"{session_id}.parquet"
    df = pd.read_parquet(p, columns=list(columns) if columns else None)
    df = df.sort_values(["t_aligned_ms", "receiver_id"], kind="stable").reset_index(drop=True)
    return df


def session_end_ms(df: pd.DataFrame, hop_ms: int) -> int:
    """세션 마지막 창 끝 = ceil(max t_aligned / hop)·hop (replay 의 마지막 틱과 같다)."""
    if len(df) == 0:
        return 0
    t = max(int(df["t_aligned_ms"].max()), 1)
    return -(-t // hop_ms) * hop_ms


def window_context(intervals: pd.DataFrame, ends: np.ndarray) -> pd.DataFrame:
    """창 끝 시각의 device_state·glasses_powered. 우선순위: trial > 장치 상태 마커 > fp_session. 없으면 null."""
    n = len(ends)
    ds = np.full(n, None, dtype=object)
    gp = np.full(n, None, dtype=object)
    srcs = np.full(n, None, dtype=object)
    order = [("fp_session",), ("marker_device_state",), ("trial", "trial_unterminated")]
    for kinds in order:
        sub = intervals[intervals["kind"].isin(kinds) & intervals["device_state"].notna()]
        for r in sub.itertuples(index=False):
            e = r.end_ms if r.end_ms is not None and not pd.isna(r.end_ms) else np.iinfo(np.int64).max
            m = (ends > r.start_ms) & (ends <= e)
            ds[m] = r.device_state
            gp[m] = r.glasses_powered
            srcs[m] = kinds[0]
    return pd.DataFrame({"device_state": ds, "glasses_powered": gp, "context_source": srcs})


# ---------------------------------------------------------------- 특징 만들기(작업자)

def _sample_train(meta: pd.DataFrame, ycls: np.ndarray, scfg: dict, session_id: str) -> np.ndarray:
    """TRAIN 전용 토큰별 상한(결정적). 반환: 남길 행 인덱스(정렬)."""
    seed = (int(scfg["seed"]) + zlib.crc32(session_id.encode())) % (2**32)
    rng = np.random.default_rng(seed)
    keep = []
    cap_neg = scfg.get("max_train_windows_per_src")
    cap_pos = scfg.get("max_train_pos_windows_per_src")
    for _, idx in meta.groupby("src_key", sort=True).indices.items():
        cap = cap_pos if ycls[idx[0]] == GLASSES else cap_neg
        if cap is not None and len(idx) > cap:
            idx = np.sort(rng.choice(idx, size=int(cap), replace=False))
        keep.append(idx)
    return np.sort(np.concatenate(keep)) if keep else np.zeros(0, np.int64)


def featurize_session(args) -> dict:
    cfg, feat_path, session_id, subset, part_dir = args
    f = Featurizer.load(feat_path)
    ddir = Path(cfg["paths"]["data_dir"])
    df = load_session_obs(cfg, session_id, OBS_INPUT_COLUMNS)
    end_max = session_end_ms(df, f.p.hop_ms)
    out = f.transform_session(df, end_max)
    del df
    labels = pd.read_parquet(ddir / "labels" / "src_labels.parquet", filters=[("session_id", "==", session_id)])
    lab = labels.set_index("src_key")
    ends = out["window_end"]
    meta = pd.DataFrame({"session_id": session_id, "src_key": out["src_key"].astype(str),
                         "window_start": ends - f.p.window_ms, "window_end": ends,
                         "n_obs": out["n_obs"], "n_receivers": out["n_receivers"]})
    ycls = lab["label"].reindex(meta["src_key"]).fillna(UNLABELED).to_numpy()
    ok = ycls != UNLABELED
    n_total = int(len(meta))
    stats = {"session_id": session_id, "subset": subset, "windows_before_sampling": n_total,
             "windows_unlabeled_dropped": int((~ok).sum())}
    idx = np.flatnonzero(ok)
    if subset == "train":
        idx = idx[_sample_train(meta.iloc[idx].reset_index(drop=True), ycls[idx], cfg["sampling"], session_id)]
    iv = pd.read_parquet(ddir / "labels" / "intervals.parquet", filters=[("session_id", "==", session_id)])
    ctx = window_context(iv, ends[idx])
    y = pd.DataFrame({"y_class": ycls[idx],
                      "label_source": lab["label_source"].reindex(meta["src_key"].iloc[idx]).to_numpy(),
                      "physical_device_id": lab["physical_device_id"].reindex(meta["src_key"].iloc[idx]).to_numpy()})
    y = pd.concat([y, ctx], axis=1)
    pdir = Path(part_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    stem = session_id.replace("/", "__")
    meta.iloc[idx].reset_index(drop=True).to_parquet(pdir / f"{stem}.meta.parquet", index=False)
    out["tabular"].iloc[idx].reset_index(drop=True).to_parquet(pdir / f"{stem}.tab.parquet", index=False)
    y.to_parquet(pdir / f"{stem}.y.parquet", index=False)
    np.savez(pdir / f"{stem}.arr.npz", seq=out["seq"][idx], mask=out["mask"][idx], tsl=out["tsl"][idx], pad=out["pad"][idx])
    stats.update({"windows": int(len(idx)), "glasses_windows": int((ycls[idx] == GLASSES).sum()),
                  "other_windows": int((ycls[idx] == OTHER).sum())})
    return stats


def _fit_featurizer(cfg, train_sessions: list[str]) -> Featurizer:
    f = Featurizer(cfg["window"], cfg["features"])

    def frames():
        for sid in train_sessions:
            df = load_session_obs(cfg, sid, OBS_INPUT_COLUMNS)
            # 메모리 상한: 토큰 묶음으로 나눠 넘긴다(어휘·척도 합계는 같다)
            keys = df["src_key"].astype(str).to_numpy()
            grp = np.frombuffer(pd.util.hash_array(keys.astype(object)).tobytes(), dtype=np.uint64) % \
                max(1, len(df) // 400_000 + 1)
            for g in np.unique(grp):
                yield df[grp == g]

    return f.fit(frames(), train_sessions)


def run_featurize(cfg: dict, split_name: str = "default", workers: int | None = None) -> Path:
    t0 = time.time()
    sp = load_split(cfg, split_name)
    wdir = Path(cfg["paths"]["data_dir"]) / "windows" / split_name
    wdir.mkdir(parents=True, exist_ok=True)
    print(f"[featurize] TRAIN {len(sp['train'])} 세션으로 특징기 fit …", flush=True)
    f = _fit_featurizer(cfg, sp["train"])
    feat_path = wdir / "featurizer.json"
    f.save(feat_path)
    workers = workers or cfg["featurize"]["workers"]
    summary = {"split": split_name, "data_version": sp["data_version"], "featurizer": f.to_dict()["fit_info"],
               "window_cfg": cfg["window"], "features_cfg": cfg["features"], "sampling": cfg["sampling"], "subsets": {}}
    for subset in SUBSETS:
        part_dir = wdir / subset / "_parts"
        jobs = [(cfg, str(feat_path), sid, subset, str(part_dir)) for sid in sp[subset]]
        with ProcessPoolExecutor(max_workers=workers) as ex:
            stats = list(ex.map(featurize_session, jobs))
        info = _assemble(cfg, wdir / subset, part_dir, sp[subset], subset, f)
        info["sessions"] = stats
        summary["subsets"][subset] = {k: v for k, v in info.items()}
        print(f"[featurize] {subset}: 창 {info['n_windows']:,} (안경 {info['n_glasses']:,} / OTHER {info['n_other']:,})"
              f"{' — ' + '; '.join(info['notes']) if info['notes'] else ''}", flush=True)
    summary["elapsed_s"] = round(time.time() - t0, 1)
    write_json(wdir / "manifest.json", summary)
    return wdir


def _assemble(cfg, sdir: Path, part_dir: Path, sessions: list[str], subset: str, f: Featurizer) -> dict:
    metas, tabs, ys, arrs = [], [], [], []
    for sid in sessions:
        stem = sid.replace("/", "__")
        metas.append(pd.read_parquet(part_dir / f"{stem}.meta.parquet"))
        tabs.append(pd.read_parquet(part_dir / f"{stem}.tab.parquet"))
        ys.append(pd.read_parquet(part_dir / f"{stem}.y.parquet"))
        arrs.append(part_dir / f"{stem}.arr.npz")
    meta = pd.concat(metas, ignore_index=True)
    tab = pd.concat(tabs, ignore_index=True)
    y = pd.concat(ys, ignore_index=True)
    for c in f.categorical_features:  # 파일 간 범주 순서 고정
        tab[c] = pd.Categorical(tab[c].astype(str), categories=list(f.vocab[c]) + ["__UNK__", "__NA__"])
    notes = []
    keep = np.arange(len(meta))
    sc = cfg["sampling"]
    rng = np.random.default_rng(int(sc["seed"]))
    if subset == "train" and sc.get("neg_pos_ratio"):
        pos = np.flatnonzero(y["y_class"].to_numpy() == GLASSES)
        neg = np.flatnonzero(y["y_class"].to_numpy() == OTHER)
        cap = int(sc["neg_pos_ratio"]) * max(len(pos), 1)
        if len(neg) > cap:
            neg = np.sort(rng.choice(neg, size=cap, replace=False))
            notes.append(f"OTHER 창을 neg_pos_ratio={sc['neg_pos_ratio']} 로 {cap:,} 개로 줄임")
        keep = np.sort(np.concatenate([pos, neg]))
    elif subset != "train" and sc.get("max_eval_windows") and len(meta) > int(sc["max_eval_windows"]):
        keep = np.sort(rng.choice(len(meta), size=int(sc["max_eval_windows"]), replace=False))
        notes.append(f"평가 창 상한 max_eval_windows={sc['max_eval_windows']} 적용(결정적 표본) — 결과 해석 시 주의")
    sdir.mkdir(parents=True, exist_ok=True)
    meta.iloc[keep].reset_index(drop=True).to_parquet(sdir / "meta.parquet", index=False)
    tab.iloc[keep].reset_index(drop=True).to_parquet(sdir / "tabular.parquet", index=False)
    y.iloc[keep].reset_index(drop=True).to_parquet(sdir / "y.parquet", index=False)
    n = len(keep)
    T, F = f.p.T, len(f.seq_features)
    outs = {k: np.lib.format.open_memmap(sdir / f"{k}.npy", mode="w+", dtype=np.float32,
                                         shape=(n, T, F) if k == "seq" else (n, T)) for k in ("seq", "mask", "tsl", "pad")}
    pos_out = 0
    base = 0
    keep_set = keep
    for pth in arrs:
        z = np.load(pth)
        m = len(z["mask"])
        sel = keep_set[(keep_set >= base) & (keep_set < base + m)] - base
        for k in outs:
            outs[k][pos_out:pos_out + len(sel)] = z[k][sel]
        pos_out += len(sel)
        base += m
    for k in outs:
        outs[k].flush()
    del outs
    for p in part_dir.glob("*"):
        p.unlink()
    part_dir.rmdir()
    yy = y.iloc[keep]
    info = {"n_windows": int(n), "n_glasses": int((yy["y_class"] == GLASSES).sum()),
            "n_other": int((yy["y_class"] == OTHER).sum()), "n_sessions": len(sessions),
            "n_src": int(meta.iloc[keep].groupby(["session_id", "src_key"]).ngroups), "notes": notes,
            "device_state_counts_glasses": yy.loc[yy["y_class"] == GLASSES, "device_state"].fillna("null").value_counts().to_dict()}
    write_json(sdir / "manifest.json", info)
    return info


# ---------------------------------------------------------------- 불러오기

class _RawObsAccessor:
    """i 번째 창의 원 관측(세션 파케이에서 지연 로드, 최근 세션 1개 캐시)."""

    def __init__(self, cfg: dict, meta: pd.DataFrame):
        self.cfg, self.meta = cfg, meta
        self.cache: OrderedDict[str, pd.DataFrame] = OrderedDict()

    def session(self, sid: str) -> pd.DataFrame:
        """공개: 세션 관측 전체(반복 보고 제외, 정렬). WindowBatch.session_obs 가 이것을 쓴다."""
        return self._session(sid)

    def _session(self, sid: str) -> pd.DataFrame:
        if sid not in self.cache:
            df = load_session_obs(self.cfg, sid)
            df = df[~df["is_exact_dup"]].reset_index(drop=True)
            self.cache[sid] = df
            while len(self.cache) > 1:  # 창은 세션 순으로 정렬돼 있어 1개로 충분(메모리 상한)
                self.cache.popitem(last=False)
        return self.cache[sid]

    def __call__(self, i: int) -> pd.DataFrame:
        r = self.meta.iloc[i]
        df = self._session(r["session_id"])
        sel = (df["src_key"].to_numpy() == r["src_key"]) & (df["t_aligned_ms"].to_numpy() > r["window_start"]) & \
              (df["t_aligned_ms"].to_numpy() <= r["window_end"])
        return df[sel]


def load_windowset(cfg: dict, split_name: str, subset: str, mmap: bool = True) -> WindowSet:
    """data/windows/<split>/<subset> 를 WindowSet 으로. 분할 해시를 먼저 확인한다."""
    sp = load_split(cfg, split_name)
    wdir = Path(cfg["paths"]["data_dir"]) / "windows" / split_name
    man = read_json(wdir / "manifest.json")
    if man["data_version"] != sp["data_version"]:
        raise RuntimeError("창 캐시의 data_version 이 분할과 다릅니다 — featurize 를 다시 하세요")
    f = Featurizer.load(wdir / "featurizer.json")
    sdir = wdir / subset
    meta = pd.read_parquet(sdir / "meta.parquet")
    tab = pd.read_parquet(sdir / "tabular.parquet")
    for c in f.categorical_features:
        tab[c] = pd.Categorical(tab[c].astype(str), categories=list(f.vocab[c]) + ["__UNK__", "__NA__"])
    y = pd.read_parquet(sdir / "y.parquet")
    mm = "r" if mmap else None
    arr = {k: np.load(sdir / f"{k}.npy", mmap_mode=mm) for k in ("seq", "mask", "tsl", "pad")}
    acc = _RawObsAccessor(cfg, meta)
    return WindowSet(meta=meta[list(META_COLUMNS)], tabular=tab, seq=arr["seq"], mask=arr["mask"], tsl=arr["tsl"],
                     pad=arr["pad"], seq_features=list(f.seq_features), raw_obs_fn=acc, session_obs_fn=acc.session,
                     y=y, info={"split": split_name, "subset": subset, "data_version": sp["data_version"],
                                "featurizer": str(wdir / "featurizer.json"), **read_json(sdir / "manifest.json")})


def load_featurizer(cfg: dict, split_name: str) -> Featurizer:
    return Featurizer.load(Path(cfg["paths"]["data_dir"]) / "windows" / split_name / "featurizer.json")


__all__ = ["load_windowset", "load_session_obs", "run_featurize", "load_featurizer", "window_context", "load_config"]
