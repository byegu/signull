"""탐지 모델 번들(`bundles/detect/<bundle_id>/`) 형식·해시·토큰 검사 — 내보내기(tools/export_bundle.py)와 로딩이 같이 쓴다.

근거: docs/glasses-pipeline/01-pipeline-design.md §4.5, §6.1, 00-decisions.md.

- `feature_schema_sha256` = sha256(정규 JSON{features, categorical_features, vocab, window_cfg,
  include_detail_features, use_rssi}). features 는 detector.json, 나머지는 featurizer.json 에서 읽는다.
- 번들 manifest 자체의 sha256(파일 바이트)은 운영 `.env` 에 고정하고 로딩 때 대조한다.
- 번들에는 제3자 기기 토큰(src_key, 소문자 hex 16자)이 들어가면 안 된다. `scan_tokens` 로 검사한다.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable

BUNDLE_SCHEMA = "gp-detect-bundle-1"
MANIFEST_NAME = "bundle_manifest.json"
MODEL_FILES = ("model.txt", "detector.json", "featurizer.json", "alert.json")
OPTIONAL_FILES = ("gate.json",)
"""선택 파일. manifest files 에 있으면 해시를 검사하고 쓴다. gate.json = 1세션 보정 외형 범위 거르기(S15P31B104-236)."""
SUPPORTED_FEATURIZER_VERSIONS = ("featurizer-1.0.0", "featurizer-1.1.0")
GATE_SCHEMA = "gp-detect-gate-1"
DATA_STATUS_VALUES = ("real", "lab_experiment")
"""manifest `data_status` 허용값. lab_experiment = 연구실 실험 데이터로 학습(정확도 미확정, 00-decisions)."""

ALERT_KEYS = ("k", "n", "release_after_n", "gap_release_s", "merge_gap_s", "hop_s")

# 소문자 hex 16자(수신기 HMAC 토큰 형식). 숫자만으로 된 16자리(부동소수 자릿수)는 오탐이라 영문 hex 1자 이상 요구.
_TOKEN_RE = re.compile(r"(?<![0-9A-Za-z])(?=[0-9a-f]*[a-f])[0-9a-f]{16}(?![0-9A-Za-z])")
_FORBIDDEN_KEY_RE = re.compile(r"(^|_)(src_keys?|device_tokens?|tokens?|token_list|allowed_tokens|glasses_tokens)$")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(obj: Any) -> bytes:
    """해시용 정규 JSON(키 정렬, 공백 없음, UTF-8)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def feature_schema_sha256(detector_json: dict, featurizer_json: dict) -> str:
    """학습/운영 특징 일치 해시(01 문서 §4.5 (2))."""
    doc = {
        "features": list(detector_json["features"]),
        "categorical_features": list(featurizer_json["categorical_features"]),
        "vocab": featurizer_json["vocab"],
        "window_cfg": featurizer_json["window_cfg"],
        "include_detail_features": bool(featurizer_json["include_detail_features"]),
        "use_rssi": bool(featurizer_json["use_rssi"]),
    }
    # featurizer-1.1.0 선택 특징은 있을 때만 넣는다(1.0.0 번들 해시 불변)
    for k in ("period_pstar_ms", "rssi_rank", "n_rx_installed"):
        if featurizer_json.get(k):
            doc[k] = featurizer_json[k]
    return sha256_bytes(canonical_json(doc))


def _walk(obj: Any, path: str = "$") -> Iterable[tuple[str, str, bool]]:
    """(경로, 문자열, 키 여부)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield f"{path}.{k}", str(k), True
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from _walk(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj, False


def scan_tokens_json(obj: Any) -> list[str]:
    """JSON 값 안의 토큰 형식 문자열·토큰 목록 키 위치 목록(값 자체는 돌려주지 않는다)."""
    bad = []
    for path, s, is_key in _walk(obj):
        if is_key and _FORBIDDEN_KEY_RE.search(s.lower()):
            bad.append(f"{path} (forbidden key)")
        elif _TOKEN_RE.search(s):
            bad.append(f"{path} (token-like value)")
    return bad


def scan_tokens_model_txt(text: str) -> list[str]:
    """LightGBM model.txt 의 문자열 영역(feature_names, pandas_categorical)만 검사한다(수치 영역은 대상 아님)."""
    bad = []
    for i, line in enumerate(text.splitlines(), 1):
        if line.startswith(("feature_names=", "pandas_categorical:", "feature_infos=")):
            if _TOKEN_RE.search(line):
                bad.append(f"model.txt:{i} (token-like value)")
    return bad


def alert_from_cfg(a: dict, hop_s: float) -> dict:
    """bledetect `configs/base.yaml: alert` + 창 hop → alert.json 내용."""
    return {"k": int(a["k"]), "n": int(a["n"]), "release_after_n": int(a["release_after_n"]),
            "gap_release_s": float(a["gap_release_s"]), "merge_gap_s": float(a["merge_gap_s"]),
            "hop_s": float(hop_s)}
