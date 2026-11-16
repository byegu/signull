"""세션 단위 분할(창 만들기 전에). 한 세션(모든 수신기 포함)은 한 분할에만 들어간다.

- default: 귀속(attributed) 세션을 실험별로 섞어(seed) train/val/test 비율로 나눈다. 각 분할에 귀속 세션 ≥1 을 보장한다.
- lodo_<date>: 날짜 하나를 test 로(leave-one-date-out). val 은 나머지에서 seed 로 고른다.
- loeo_<exp>: 실험 하나를 test 로(leave-one-experiment-out).
- 비귀속 세션은 UNLABELED 로 지도 학습·평가에서 빠지며 manifest 의 excluded_unlabeled 에 남는다.
splits/<name>.json 에 세션 목록, 원본 SHA-256, 어댑터 버전, data_version, seed, warnings 를 쓴다.
모든 모델은 load_split() 으로 읽고, 현재 ingest manifest 의 해시와 다르면 실행을 거부한다.
"""

from __future__ import annotations

import random
import time
from pathlib import Path

import pandas as pd

from .manifest import data_version, read_json, write_json


class SplitMismatch(RuntimeError):
    pass


def _sessions(cfg) -> tuple[pd.DataFrame, dict]:
    ddir = Path(cfg["paths"]["data_dir"])
    man = read_json(ddir / "ingest_manifest.json")
    sess = pd.read_parquet(ddir / "labels" / "sessions.parquet")
    return sess, man


def _manifest(name, cfg, man, sess, train, val, test, warnings, extra=None) -> dict:
    used = sorted(train + val + test)
    hashes = {s: man["sessions"][s]["sha256"] for s in used}
    att = sess.set_index("session_id")
    excluded = sorted(set(sess.loc[~sess["attributed"], "session_id"]))
    d = {
        "name": name, "seed": cfg["split"]["seed"], "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "data_status": man["data_status"], "adapter_version": man["adapter_version"],
        "data_version": data_version(hashes, man["adapter_version"]), "session_sha256": hashes,
        "train": sorted(train), "val": sorted(val), "test": sorted(test), "excluded_unlabeled": excluded,
        "counts": {k: {"sessions": len(v), "glasses_pattern_obs": int(att.loc[v, "n_glasses_pattern_obs"].sum()) if v else 0,
                       "obs": int(att.loc[v, "n_obs"].sum()) if v else 0,
                       "experiments": sorted(set(att.loc[v, "experiment_id"])) if v else []}
                   for k, v in (("train", train), ("val", val), ("test", test))},
        "warnings": warnings,
    }
    if extra:
        d.update(extra)
    return d


def _check(train, val, test, cfg, warnings):
    m = cfg["split"].get("min_attributed_for_meaningful_test", 3)
    if len(test) < m:
        warnings.append(f"test 귀속 세션 {len(test)}개 < {m}: 시험 결과의 일반화 해석이 제한됩니다")
    if not val:
        warnings.append("val 귀속 세션 0개")
    if not train:
        warnings.append("train 귀속 세션 0개 — 학습 불가")


def make_default(cfg, sess: pd.DataFrame, man: dict) -> dict:
    rng = random.Random(cfg["split"]["seed"])
    fr = cfg["split"]["fractions"]
    att = sess[sess["attributed"]]
    train, val, test = [], [], []
    for exp, g in sorted(att.groupby("experiment_id"), key=lambda kv: kv[0]):
        ids = sorted(g["session_id"])
        rng.shuffle(ids)
        n = len(ids)
        nt = int(round(n * fr["test"]))
        nv = int(round(n * fr["val"]))
        if n >= 3:
            nt, nv = max(nt, 1), max(nv, 1)
        test += ids[:nt]
        val += ids[nt:nt + nv]
        train += ids[nt + nv:]
    # 분할마다 귀속 세션 ≥1 (가능하면): 가장 큰 train 실험에서 옮긴다
    for target in (test, val):
        if not target and len(train) > 1:
            target.append(train.pop(rng.randrange(len(train))))
    warnings = []
    _check(train, val, test, cfg, warnings)
    exps_test = set(att.set_index("session_id").loc[test, "experiment_id"]) if test else set()
    if len(exps_test) < att["experiment_id"].nunique():
        warnings.append(f"test 에 없는 실험: {sorted(set(att['experiment_id']) - exps_test)} (세션 수가 적어 반올림으로 train 에만 감)")
    warnings.append("같은 실험·날짜의 세션은 환경·주변 기기가 겹쳐 독립이 아닙니다 — lodo/loeo 폴드도 함께 보고하세요")
    return _manifest("default", cfg, man, sess, train, val, test, warnings)


def make_folds(cfg, sess: pd.DataFrame, man: dict) -> list[dict]:
    att = sess[sess["attributed"]]
    out = []
    for key, col, prefix in (("date", "date", "lodo"), ("experiment", "experiment_id", "loeo")):
        for v in sorted(att[col].dropna().unique()):
            rng = random.Random(f"{cfg['split']['seed']}-{prefix}-{v}")
            test = sorted(att.loc[att[col] == v, "session_id"])
            rest = sorted(att.loc[att[col] != v, "session_id"])
            rng.shuffle(rest)
            nv = max(1, int(round(len(rest) * cfg["split"]["fractions"]["val"]))) if len(rest) >= 2 else 0
            val, train = rest[:nv], rest[nv:]
            warnings = []
            _check(train, val, test, cfg, warnings)
            name = f"{prefix}_{str(v).replace('/', '_')}"
            out.append(_manifest(name, cfg, man, sess, train, val, sorted(test), warnings, {"fold_of": key, "held_out": v}))
    return out


def run_split(cfg) -> list[Path]:
    sess, man = _sessions(cfg)
    sdir = Path(cfg["paths"]["data_dir"]) / "splits"
    paths = [write_json(sdir / "default.json", make_default(cfg, sess, man))]
    for m in make_folds(cfg, sess, man):
        paths.append(write_json(sdir / f"{m['name']}.json", m))
    d = read_json(paths[0])
    print(f"default: train {len(d['train'])} / val {len(d['val'])} / test {len(d['test'])} 세션, "
          f"제외(비귀속) {len(d['excluded_unlabeled'])}, 폴드 {len(paths) - 1}개")
    for w in d["warnings"]:
        print("  경고:", w)
    return paths


def load_split(cfg, name: str) -> dict:
    """분할을 읽고 현재 ingest manifest 와 해시·어댑터 버전·data_status 가 같은지 확인한다(다르면 SplitMismatch)."""
    ddir = Path(cfg["paths"]["data_dir"])
    p = ddir / "splits" / f"{name}.json"
    if not p.exists():
        raise FileNotFoundError(f"분할 파일 없음: {p} — python -m bledetect split 먼저")
    sp = read_json(p)
    man = read_json(ddir / "ingest_manifest.json")
    if sp["adapter_version"] != man["adapter_version"]:
        raise SplitMismatch(f"어댑터 버전 불일치: split {sp['adapter_version']} vs ingest {man['adapter_version']}")
    if sp["data_status"] != man["data_status"]:
        raise SplitMismatch("data_status 불일치(실측/합성 혼용 금지)")
    for sid, h in sp["session_sha256"].items():
        cur = man["sessions"].get(sid, {}).get("sha256")
        if cur != h:
            raise SplitMismatch(f"원본 해시 불일치: {sid} — 데이터가 바뀌었습니다. ingest·split 을 다시 하세요")
    if data_version(sp["session_sha256"], sp["adapter_version"]) != sp["data_version"]:
        raise SplitMismatch("data_version 재계산 불일치")
    return sp
