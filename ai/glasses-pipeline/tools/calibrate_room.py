"""방 1세션 보정 녹화 → glasspipe 탐지 번들(V7: featurizer-1.1.0 + gate.json + 경보 1/1) `<out>/detect/<bundle_id>/`.

    cd ai/glasses-pipeline
    ../ble-detect/.venv/bin/python tools/calibrate_room.py \\
        --raw ~/aiglass/data/raw/EXP-020-wknn-map/live/20261117T083540Z.jsonl --bundle-id lab-v7-20261117-083540

보정 녹화 조건: 그 방(고사실)의 수신기 배치 그대로, 등록 안경 1대가 이름 패턴(`watch.name_patterns`, 예 x01)으로
잡히게 착용·광고하며 15 분 안팎(안경 창 ≥ 20 개 필수, 좌석을 옮겨 다니면 범위가 넓어진다). 다른 기기는 평소대로 둔다.

1. 녹화 1개만 임시 폴더에 ingest(bledetect.adapter, 원본 읽기 전용) → 2. `bledetect.oneshot.calibrate`
→ 3. 번들 파일(model.txt, detector.json, featurizer.json, alert.json, gate.json) + bundle_manifest.json.
- 토큰 검사·manifest 형식은 `tools/export_bundle.py` 와 같다. 마지막 줄에 manifest sha256(운영 `.env` 고정값)을 출력한다.
- 번들은 Git 에 넣지 않는다(bundles/ 는 gitignore). 운영 지정은 기존대로 GLASSPIPE_DETECT_BUNDLE_ID/SHA256 하나.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
import tempfile
from pathlib import Path

_GP_ROOT = Path(__file__).resolve().parents[1]
_BLE_ROOT = _GP_ROOT.parent / "ble-detect"
for _p in (_GP_ROOT, _BLE_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from glasspipe.detect import schema as S  # noqa: E402

FILES = ("model.txt", "detector.json", "featurizer.json", "alert.json", "gate.json")


class CalibrateError(RuntimeError):
    pass


def ingest_one(raw: Path, exp: str, work: Path, cfg_over: dict | None = None) -> tuple[dict, str]:
    """원본 녹화 1개를 work/data 에 ingest 하고 (cfg, session_id) 를 돌려준다."""
    from bledetect.adapter import run_ingest
    from bledetect.config import load_config
    over = {"paths": {"data_dir": str(work / "data"), "runs_dir": str(work / "runs")}}
    for k, v in (cfg_over or {}).items():
        over[k] = {**over.get(k, {}), **v} if isinstance(v, dict) else v
    cfg = load_config(overrides=over)
    sid = f"{exp}/{raw.stem}"
    run_ingest(cfg, files=[(sid, raw)], workers=1)
    return cfg, sid


def build_calibrated_bundle(raw: Path, out_root: Path, bundle_id: str, exp: str | None = None,
                            data_status: str = "lab_experiment", notes: str | None = None, force: bool = False,
                            cfg_over: dict | None = None) -> tuple[Path, str, dict]:
    """(번들 경로, manifest sha256, 보정 보고)."""
    from bledetect.features import FEATURIZER_VERSION_V11
    from bledetect.oneshot import calibrate
    from bledetect.schema import ADAPTER_VERSION

    raw = Path(raw).expanduser().resolve()
    if not raw.is_file():
        raise CalibrateError(f"녹화 파일이 없습니다: {raw}")
    if data_status not in S.DATA_STATUS_VALUES:
        raise CalibrateError(f"data_status 는 {S.DATA_STATUS_VALUES} 중 하나")
    if not bundle_id or "/" in bundle_id or bundle_id.startswith("."):
        raise CalibrateError("bundle_id 형식 오류")
    exp = exp or raw.parent.parent.name
    dest = Path(out_root) / "detect" / bundle_id
    if dest.exists() and not force:
        raise CalibrateError(f"이미 있습니다: {dest} (--force 로 덮어쓰기)")
    with tempfile.TemporaryDirectory(prefix="gp-calib-") as td:
        work = Path(td)
        cfg, sid = ingest_one(raw, exp, work, cfg_over)
        mdir = work / "model"
        try:
            rep = calibrate(cfg, sid, mdir)
        except ValueError as e:
            raise CalibrateError(str(e)) from None
        blobs = {k: (mdir / k).read_bytes() for k in FILES}
    detj = json.loads(blobs["detector.json"])
    fj = json.loads(blobs["featurizer.json"])
    alert = json.loads(blobs["alert.json"])
    gate = json.loads(blobs["gate.json"])
    if fj.get("version") != FEATURIZER_VERSION_V11:
        raise CalibrateError("보정 특징기 버전이 featurizer-1.1.0 이 아닙니다")
    bad = S.scan_tokens_json(detj) + S.scan_tokens_json(fj) + S.scan_tokens_json(alert) + S.scan_tokens_json(gate) + \
        S.scan_tokens_model_txt(blobs["model.txt"].decode("utf-8", errors="replace"))
    if bad:
        raise CalibrateError(f"번들에 토큰 형식 값/토큰 목록이 있습니다: {bad[:10]}")
    manifest = {
        "bundle_schema": S.BUNDLE_SCHEMA, "bundle_id": bundle_id,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source_run": "tools/calibrate_room.py", "calibration_recording": f"{exp}/{raw.stem}",
        "model_id": detj["model_id"], "model_version": detj["version"],
        "featurizer_version": fj["version"], "adapter_version": ADAPTER_VERSION,
        "data_version": None, "split": "one_session_calibration",
        "feature_schema_sha256": S.feature_schema_sha256(detj, fj),
        "files": {k: S.sha256_bytes(v) for k, v in blobs.items()},
        "thresholds": {"t_hi": detj.get("t_hi"), "t_lo": detj.get("t_lo"),
                       "criterion": "보정 녹화 3겹 교차 점수에서 gate 통과 OTHER 창 최고 점수와 0.5 중 큰 값(1/1 경보)"},
        "score_type": detj.get("score_type"), "alert": alert, "data_status": data_status,
        "calibration": {k: rep[k] for k in ("pstar_ms", "n_receivers", "t_other_oof_max", "glasses_oof_max",
                                             "glasses_detectable_in_calibration", "n_windows", "n_glasses_windows",
                                             "n_trial_windows")},
        "notes": notes or ("1세션 보정 V25(S15P31B104-236). 잠금 평가 P 0.923·5초 재현율(D=1.7) 0.919, 오경보 약 0.5 건/h — "
                           "목표(0.9) 미달 상태로 사용자 결정에 따라 운영. raw_score 는 보정 전 점수."),
    }
    if S.scan_tokens_json({k: v for k, v in manifest.items() if k not in ("files", "feature_schema_sha256")}):
        raise CalibrateError("manifest 에 토큰 형식 값이 있습니다")
    man = json.dumps(manifest, ensure_ascii=False, indent=1).encode("utf-8")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{bundle_id}.", dir=dest.parent))
    try:
        tmp.chmod(0o755)
        for k, v in blobs.items():
            (tmp / k).write_bytes(v)
        (tmp / S.MANIFEST_NAME).write_bytes(man)
        if dest.exists():
            shutil.rmtree(dest)
        tmp.rename(dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return dest, S.sha256_bytes(man), rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw", required=True, help="보정 녹화 JSONL(make live 원본)")
    ap.add_argument("--exp", help="실험 ID(기본: 경로의 <EXP>/live/ 에서)")
    ap.add_argument("--out", default=str(_GP_ROOT / "bundles"), help="번들 루트(기본 ai/glasses-pipeline/bundles)")
    ap.add_argument("--bundle-id", required=True)
    ap.add_argument("--data-status", default="lab_experiment", choices=S.DATA_STATUS_VALUES)
    ap.add_argument("--notes")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    try:
        dest, sha, rep = build_calibrated_bundle(Path(a.raw), Path(a.out), a.bundle_id, a.exp, a.data_status, a.notes,
                                                 a.force)
    except CalibrateError as e:
        print(f"[calibrate] 실패: {e}", file=sys.stderr)
        return 2
    print(f"[calibrate] bundle {a.bundle_id} → {dest}")
    print(f"[calibrate] P*={rep['pstar_ms']:.1f} ms, 수신기 {rep['n_receivers']}, t_hi={rep['t_hi']:.6f}, "
          f"안경 창 {rep['n_glasses_windows']}, 시행 창 {rep['n_trial_windows']}, {rep['elapsed_s']} s")
    if not rep["glasses_detectable_in_calibration"]:
        print("[calibrate] 경고: 보정 녹화 교차 점수에서 안경 창이 임계값을 넘지 못했습니다(이 번들은 안경을 못 잡을 수 있음)",
              file=sys.stderr)
    print(f"manifest_sha256={sha}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
