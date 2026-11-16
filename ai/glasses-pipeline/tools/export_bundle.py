"""bledetect LightGBM run → glasspipe 탐지 모델 번들 `<out>/detect/<bundle_id>/` 내보내기(I2).

    cd ai/glasses-pipeline
    ../ble-detect/.venv/bin/python tools/export_bundle.py                # LATEST_default → bundles/detect/lab-v0
    ../ble-detect/.venv/bin/python tools/export_bundle.py --run ../ble-detect/runs/lgbm/<stamp> --bundle-id <id>

번들 파일: model.txt, detector.json(run 그대로), featurizer.json(run_manifest.featurizer, fit_info 의 학습 세션 목록은
개수로 바꿈), alert.json(bledetect configs/base.yaml alert + 창 hop), bundle_manifest.json.
- 제3자 기기 토큰(소문자 hex 16자)·토큰 목록 키가 하나라도 있으면 내보내기 실패.
- `data_status` 기본 lab_experiment(연구실 실험 데이터, 정확도 미확정 — 00-decisions). 01 문서 §6.1 의 "real 이 아니면
  거부" 는 00-decisions 의 lab-v0 결정으로 대체: lab_experiment 를 manifest 에 명시한다.
- 마지막 줄에 manifest sha256 을 출력한다(운영 `.env` 고정값). 번들은 Git 에 넣지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
import tempfile
from pathlib import Path

_GP_ROOT = Path(__file__).resolve().parents[1]           # ai/glasses-pipeline
_BLE_ROOT = _GP_ROOT.parent / "ble-detect"               # ai/ble-detect
for _p in (_GP_ROOT, _BLE_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from glasspipe.detect import schema as S  # noqa: E402

EXPECTED_ALERT = {"k": 3, "n": 5, "release_after_n": 5, "gap_release_s": 30.0, "merge_gap_s": 10.0}
"""기준 문서(01 §4.6, §6.1) 경보 값. base.yaml 값이 다르면 경고만 남기고 base.yaml(학습 때 값)을 쓴다."""


class ExportError(RuntimeError):
    pass


def _resolve_run(run: str | None, ble_root: Path) -> Path:
    if run:
        p = Path(run).resolve()
    else:
        latest = ble_root / "runs" / "lgbm" / "LATEST_default"
        if not latest.is_file():
            raise ExportError(f"{latest} 없음")
        p = (ble_root / "runs" / "lgbm" / latest.read_text(encoding="utf-8").strip()).resolve()
    if not (p / "run_manifest.json").is_file() or not (p / "model" / "model.txt").is_file():
        raise ExportError(f"lgbm run 이 아닙니다: {p}")
    return p


def _rel(p: Path, base: Path) -> str:
    try:
        return str(p.resolve().relative_to(base.resolve()))
    except ValueError:
        return p.name


def build_bundle(run_dir: Path, out_root: Path, bundle_id: str, data_status: str = "lab_experiment",
                 notes: str | None = None, force: bool = False, ble_root: Path = _BLE_ROOT) -> tuple[Path, str]:
    """번들을 만들고 (번들 경로, manifest sha256) 을 돌려준다."""
    import yaml
    from bledetect.features import FEATURIZER_VERSION
    from bledetect.schema import ADAPTER_VERSION, check_feature_names

    if data_status not in S.DATA_STATUS_VALUES:
        raise ExportError(f"data_status 는 {S.DATA_STATUS_VALUES} 중 하나")
    if not bundle_id or "/" in bundle_id or bundle_id.startswith("."):
        raise ExportError("bundle_id 형식 오류")
    rm = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    if rm.get("model_id") != "lgbm":
        raise ExportError("lgbm run 만 지원")
    detj_bytes = (run_dir / "model" / "detector.json").read_bytes()
    detj = json.loads(detj_bytes)
    fpath = Path(rm["featurizer"])
    if not fpath.is_absolute():
        fpath = ble_root / fpath
    fj = json.loads(fpath.read_text(encoding="utf-8"))
    if fj.get("version") not in S.SUPPORTED_FEATURIZER_VERSIONS or fj["version"] != FEATURIZER_VERSION:
        raise ExportError("지원하지 않는 featurizer version")
    if check_feature_names(detj["features"]) or fj.get("use_rssi"):
        raise ExportError("금지 특징이 모델 입력에 있습니다")
    if not set(detj["features"]) <= set(fj["tabular_features"]):
        raise ExportError("모델 특징이 특징기 출력에 없습니다")

    # 학습 세션 목록(실험 폴더·시각)은 운영에 필요 없다 → 개수로 바꾼다. Featurizer.load 는 fit_info 를 쓰지 않는다.
    fi = dict(fj.get("fit_info") or {})
    if "fit_sessions" in fi:
        fi["n_fit_sessions"] = len(fi.pop("fit_sessions") or [])
    fj["fit_info"] = fi
    feat_bytes = json.dumps(fj, ensure_ascii=False, indent=1).encode("utf-8")

    base = yaml.safe_load((ble_root / "configs" / "base.yaml").read_text(encoding="utf-8"))
    alert = S.alert_from_cfg(base["alert"], float(fj["window_cfg"]["hop_s"]))
    diff = {k: (alert[k], v) for k, v in EXPECTED_ALERT.items() if alert[k] != v}
    if diff:
        print(f"[export] 경고: base.yaml alert 가 기준 문서 값과 다릅니다(학습 값 사용): {diff}", file=sys.stderr)
    alert_bytes = json.dumps(alert, indent=1).encode("utf-8")
    model_bytes = (run_dir / "model" / "model.txt").read_bytes()

    # 토큰 검사(값은 출력하지 않고 위치만)
    bad = S.scan_tokens_json(detj) + S.scan_tokens_json(fj) + S.scan_tokens_json(alert) + \
        S.scan_tokens_model_txt(model_bytes.decode("utf-8", errors="replace"))
    if bad:
        raise ExportError(f"번들에 토큰 형식 값/토큰 목록이 있습니다: {bad[:10]}")

    files = {"model.txt": model_bytes, "detector.json": detj_bytes, "featurizer.json": feat_bytes,
             "alert.json": alert_bytes}
    ch = (rm.get("fit_report") or {}).get("chosen_threshold") or {}
    manifest = {
        "bundle_schema": S.BUNDLE_SCHEMA, "bundle_id": bundle_id,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source_run": "ai/ble-detect/" + _rel(run_dir, ble_root), "run_created_at": rm.get("created_at"),
        "model_id": detj["model_id"], "model_version": detj["version"],
        "featurizer_version": fj["version"], "adapter_version": ADAPTER_VERSION,
        "data_version": rm.get("data_version"), "split": rm.get("split"),
        "feature_schema_sha256": S.feature_schema_sha256(detj, fj),
        "files": {k: S.sha256_bytes(v) for k, v in files.items()},
        "thresholds": {"t_hi": detj.get("t_hi"), "t_lo": detj.get("t_lo"), "criterion": ch.get("criterion")},
        "score_type": detj.get("score_type"), "alert": alert, "data_status": data_status,
        "notes": notes or ("연구실 실험 데이터로 학습한 비교 실험 모델. 운영 정확도(오경보율·탐지율) 미확정. "
                           "raw_score 는 보정 전 점수."),
    }
    if S.scan_tokens_json({k: v for k, v in manifest.items() if k not in ("files", "feature_schema_sha256",
                                                                          "data_version")}):
        raise ExportError("manifest 에 토큰 형식 값이 있습니다")
    man_bytes = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")

    dest = out_root / "detect" / bundle_id
    if dest.exists() and not force:
        raise ExportError(f"이미 있습니다: {dest} (--force 로 덮어쓰기)")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{bundle_id}.", dir=dest.parent))
    try:
        tmp.chmod(0o755)  # mkdtemp 는 700 — 읽기 전용 마운트(다른 uid 컨테이너)에서도 읽히게
        for k, v in files.items():
            (tmp / k).write_bytes(v)
        (tmp / S.MANIFEST_NAME).write_bytes(man_bytes)
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest, S.sha256_bytes(man_bytes)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", help="lgbm run 폴더(기본 ai/ble-detect/runs/lgbm/LATEST_default)")
    ap.add_argument("--out", default=str(_GP_ROOT / "bundles"), help="번들 루트(기본 ai/glasses-pipeline/bundles)")
    ap.add_argument("--bundle-id", default="lab-v0")
    ap.add_argument("--data-status", default="lab_experiment", choices=S.DATA_STATUS_VALUES)
    ap.add_argument("--notes")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        run = _resolve_run(a.run, _BLE_ROOT)
        dest, sha = build_bundle(run, Path(a.out), a.bundle_id, a.data_status, a.notes, a.force)
    except ExportError as e:
        print(f"[export] 실패: {e}", file=sys.stderr)
        return 2
    print(f"[export] bundle {a.bundle_id} → {dest}")
    print(f"[export] source run: {_rel(run, _BLE_ROOT)}, data_status={a.data_status}")
    print(f"manifest_sha256={sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
