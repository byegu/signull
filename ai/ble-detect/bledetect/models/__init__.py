"""모델 레지스트리. 키 → "모듈:클래스" (지연 import).

변형(variant) 키: REGISTRY 에 없는 키 X 는 configs/models/X.yaml 의 `base: <등록 키>` 로 풀린다.
예) configs/models/rule_noname.yaml 에 `base: rule` 과 `use_name_pattern: false` 를 두면
`--model rule_noname` 이 rule 의 Detector 를 그 설정으로 만들고 model_id 를 'rule_noname' 으로 기록한다.
이름 패턴(정답 근거)을 쓰는 변형은 uses_label_source=True(평가표 'circular'), 안 쓰는 변형은 False 여야 한다.
"""

from __future__ import annotations

import importlib

REGISTRY: dict[str, str] = {
    "rule": "bledetect.models.rule.detector:Detector",
    "lgbm": "bledetect.models.lgbm.detector:Detector",
    "gru": "bledetect.models.gru.detector:Detector",
    "tcn": "bledetect.models.tcn.detector:Detector",
    "_dummy": "bledetect.models._dummy.detector:Detector",
}


def resolve(key: str) -> tuple[type, dict, str]:
    """키 → (Detector 클래스, 모델 설정 dict, model_id). 변형이면 base 의 클래스 + 변형 설정."""
    from ..config import load_model_config
    mcfg = load_model_config(key)
    base = key if key in REGISTRY else mcfg.get("base")
    if base is None or base not in REGISTRY:
        raise KeyError(f"모르는 모델 키: {key} (REGISTRY 또는 configs/models/{key}.yaml 의 base 필요)")
    if base != key:
        mcfg = {**load_model_config(base), **mcfg}
    mod, cls = REGISTRY[base].split(":")
    try:
        klass = getattr(importlib.import_module(mod), cls)
    except ModuleNotFoundError as e:
        raise ModuleNotFoundError(f"{key}: {mod} 가 아직 구현되지 않았습니다 ({e})") from e
    mcfg["model_id"] = key
    return klass, mcfg, key


def create(key: str, overrides: dict | None = None):
    klass, mcfg, mid = resolve(key)
    det = klass({**mcfg, **(overrides or {})})
    det.model_id = mid
    return det
