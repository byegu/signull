"""validate: 스키마·정답 표·누설 검사 + 데이터 보고용 집계(data/validate_report.json).

실패 항목이 있으면 종료 코드 1. 보고용 집계에는 토큰 값을 넣지 않는다(개수만).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from .features import Featurizer
from .manifest import read_json, write_json
from .schema import ALWAYS_NULL, CLASSES, GLASSES, MAC_RE, OBS_SCHEMA, OTHER, UNLABELED, check_feature_names


def run_validate(cfg: dict) -> int:
    ddir = Path(cfg["paths"]["data_dir"])
    man = read_json(ddir / "ingest_manifest.json")
    errors, notes = [], []
    rep: dict = {"data_status": man["data_status"], "adapter_version": man["adapter_version"], "sessions": {}}
    sess = pd.read_parquet(ddir / "labels" / "sessions.parquet").set_index("session_id")
    labels = pd.read_parquet(ddir / "labels" / "src_labels.parquet")
    iv = pd.read_parquet(ddir / "labels" / "intervals.parquet")
    rssi_rows = []
    detail_by_exp: dict = {}
    for sid, info in man["sessions"].items():
        p = ddir / "obs" / f"{sid}.parquet"
        if info["n_obs"] == 0:
            notes.append(f"{sid}: 관측 0 (파일만 있음)")
            continue
        if not p.exists():
            errors.append(f"{sid}: 파케이 없음")
            continue
        pf = pq.ParquetFile(p)
        if not pf.schema_arrow.equals(OBS_SCHEMA, check_metadata=False):
            errors.append(f"{sid}: 스키마 불일치")
        tbl = pf.read(columns=list(ALWAYS_NULL) + ["receiver_id", "src_key", "rssi_dbm", "detail", "company_id",
                                                     "service_uuids", "clock_source", "uplink_delay_ms"])
        for c in ALWAYS_NULL:
            if tbl.column(c).null_count != tbl.num_rows:
                errors.append(f"{sid}: {c} 에 값이 있음(항상 null 이어야 함)")
        for c in ("company_id", "service_uuids", "src_key"):
            vals = pd.unique(tbl.column(c).to_pandas().dropna().astype(str))
            if any(MAC_RE.search(v) for v in vals):
                errors.append(f"{sid}: {c} 에 MAC 형태 값")
        d = tbl.select(["receiver_id", "src_key", "rssi_dbm"]).to_pandas()
        exp = info["experiment_id"]
        det = float(np.mean(tbl.column("detail").to_numpy(zero_copy_only=False)))
        detail_by_exp.setdefault(exp, []).append(det)
        delay = tbl.column("uplink_delay_ms").to_pandas()
        rep["sessions"][sid] = {"n_obs": info["n_obs"], "attributed": info["attributed"],
                                "n_exact_dup": info["n_exact_dup"], "repeat_gap_hist": info["repeat_gap_hist"],
                                "detail_frac": det, "clock_source_rows": info["clock_source_rows"],
                                "uplink_delay_ms_p50": float(delay.median()) if delay.notna().any() else None,
                                "uplink_delay_ms_p95": float(delay.quantile(0.95)) if delay.notna().any() else None,
                                "heartbeat": info["heartbeat"], "udp": info["udp"], "clock": info["clock"]}
        # 수신기 RSSI 상대 오프셋(기술 통계): 같은 토큰을 여러 수신기가 본 경우 토큰 평균 대비 수신기 중앙값 차
        if d["receiver_id"].nunique() >= 2:
            g = d.groupby(["src_key", "receiver_id"])["rssi_dbm"].median().rename("med").reset_index()
            g = g[g.groupby("src_key")["receiver_id"].transform("nunique") >= 2]
            if len(g):
                g["resid"] = g["med"] - g.groupby("src_key")["med"].transform("mean")
                for rx, v in g.groupby("receiver_id")["resid"]:
                    rssi_rows.append({"session_id": sid, "receiver_id": rx, "rssi_offset_db_median": float(v.median()),
                                      "n_tokens": int(len(v))})
    # 정답 표
    if not set(labels["label"]).issubset(set(CLASSES) | {UNLABELED}):
        errors.append("src_labels 에 모르는 label")
    for sid, g in labels.groupby("session_id"):
        att = bool(sess.loc[sid, "attributed"])
        if att and (g["label"] == UNLABELED).any():
            errors.append(f"{sid}: 귀속 세션에 UNLABELED")
        if not att and (g["label"] != UNLABELED).any():
            errors.append(f"{sid}: 비귀속 세션에 라벨")
        if att and (g["label"] == GLASSES).sum() < 1:
            errors.append(f"{sid}: 귀속 세션인데 안경 토큰 없음")
    if iv["indoor_outdoor"].notna().any():
        errors.append("intervals.indoor_outdoor 에 값(라벨이 없어야 함)")
    gl = labels[labels["label"] == GLASSES]
    rep["labels"] = {"by_label": labels["label"].value_counts().to_dict(),
                     "glasses_tokens_distinct_values": int(gl["src_key"].nunique()),
                     "glasses_sessions": int(gl["session_id"].nunique()),
                     "glasses_obs_without_pattern": int((gl["n_obs"] - gl["n_pattern_match"]).sum()),
                     "glasses_obs_total": int(gl["n_obs"].sum())}
    if rep["labels"]["glasses_obs_without_pattern"] == 0:
        notes.append("안경 토큰의 모든 관측에 name_pattern_id=x01 이 있다 → name_pattern_id 는 정답과 1:1(순환). "
                     "ML 특징 금지 유지, 규칙 모델이 쓰면 CIRCULAR")
    # 토큰 이월: 비귀속 세션에 같은 실험의 귀속 토큰 값이 나타나는지(개수만, 라벨에는 쓰지 않음)
    exp_of = sess["experiment_id"]
    gl_by_exp = gl.assign(exp=gl["session_id"].map(exp_of)).groupby("exp")["src_key"].apply(set).to_dict()
    carry = []
    for sid, g in labels[labels["label"] == UNLABELED].groupby("session_id"):
        toks = gl_by_exp.get(exp_of[sid], set())
        hit = g[g["src_key"].isin(toks)]
        if len(hit):
            carry.append({"session_id": sid, "n_obs_of_glasses_token_value": int(hit["n_obs"].sum())})
    rep["unattributed_sessions_with_known_glasses_token_value"] = carry
    rep["rssi_receiver_offsets"] = rssi_rows
    rep["detail_frac_by_experiment"] = {k: float(np.mean(v)) for k, v in detail_by_exp.items()}
    # 분할·창 누설 검사
    sdir = ddir / "splits"
    for sp_path in sorted(sdir.glob("*.json")) if sdir.exists() else []:
        sp = read_json(sp_path)
        a, b, c = set(sp["train"]), set(sp["val"]), set(sp["test"])
        if (a & b) or (a & c) or (b & c):
            errors.append(f"{sp_path.name}: 세션이 두 분할에 있음")
        if (a | b | c) & set(sp["excluded_unlabeled"]):
            errors.append(f"{sp_path.name}: 비귀속 세션이 분할에 들어감")
    wroot = ddir / "windows"
    for wdir in sorted(wroot.glob("*")) if wroot.exists() else []:
        if not (wdir / "featurizer.json").exists():
            continue
        f = Featurizer.load(wdir / "featurizer.json")
        bad = check_feature_names(f.tabular_features + f.seq_features, use_rssi=f.use_rssi)
        if bad:
            errors.append(f"{wdir.name}: 금지 특징 이름 {bad}")
        sp = read_json(sdir / f"{wdir.name}.json")
        for subset in ("train", "val", "test"):
            mp = wdir / subset / "meta.parquet"
            if not mp.exists():
                continue
            meta = pd.read_parquet(mp, columns=["session_id", "src_key"])
            if not set(meta["session_id"]).issubset(set(sp[subset])):
                errors.append(f"{wdir.name}/{subset}: 분할 밖 세션의 창")
            tab_cols = pq.ParquetFile(wdir / subset / "tabular.parquet").schema_arrow.names
            if any(c in tab_cols for c in ("y_class", "label", "src_key", "name_pattern_id", "session_id")):
                errors.append(f"{wdir.name}/{subset}: 정답·신원 컬럼이 tabular 에 있음")
            toks = set(meta["src_key"].unique())
            for c in Featurizer.load(wdir / "featurizer.json").vocab.values():
                if toks & set(c):
                    errors.append(f"{wdir.name}: 범주 어휘에 토큰 값")
    rep["errors"], rep["notes"] = errors, notes
    write_json(ddir / "validate_report.json", rep)
    for n in notes:
        print("참고:", n)
    for e in errors:
        print("오류:", e)
    print(f"[validate] 세션 {len(man['sessions'])}, 오류 {len(errors)}, 참고 {len(notes)} → {ddir / 'validate_report.json'}")
    return 1 if errors else 0
