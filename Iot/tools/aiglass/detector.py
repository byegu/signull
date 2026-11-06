"""기준선(baseline) 탐지·분류기: 설정 파일의 시그니처 규칙을 관측값에 적용한다.

규칙 형식 (detector.signatures[<class>] 는 규칙 리스트):
    {"modality": "ble", "ble_company_id": ["0xFFFF"], "ble_service_uuids": ["FFF0"]}
규칙 안의 모든 필드가 맞으면(AND) 일치, 한 클래스의 규칙 중 하나라도 맞으면(OR) 그 클래스에 일치.
값 목록 필드는 관측값이 그 중 하나를 가지면 맞는 것으로 본다(세미콜론 다중값은 교집합).

판정: 결정 창(window_s) 안에서 클래스별 일치 관측 수가 min_matching_observations 에
처음 도달한 시각을 그 클래스의 결정 시각으로 본다. 도달한 클래스 중 일치 수가 가장 많은
클래스(동률이면 먼저 도달한 클래스)를 예측 레이블로 한다. 도달한 클래스가 없으면 'none'.
"""

from __future__ import annotations

from .common import to_float
from .schema import NONE_LABEL


def _values(v: str) -> set[str]:
    return {x.strip().upper() for x in (v or "").split(";") if x.strip()}


def rule_matches(obs: dict, rule: dict) -> bool:
    for field, allowed in rule.items():
        if field == "modality":
            if obs.get("modality") != allowed:
                return False
            continue
        allowed_set = {str(a).upper() for a in (allowed if isinstance(allowed, list) else [allowed])}
        if not (_values(obs.get(field, "")) & allowed_set):
            return False
    return True


def matching_classes(obs: dict, signatures: dict) -> list[str]:
    return [label for label, rules in signatures.items() if any(rule_matches(obs, r) for r in rules)]


def predict_trial(observations: list[dict], trial: dict, detector: dict, modalities: list[str]) -> dict:
    """한 시행에 대해 지정한 관측 방식 조합만 사용해 예측한다. observations 는 시간순 정렬 가정."""
    window_s = detector.get("window_s") or to_float(trial.get("duration_s"), float("inf"))
    min_rssi = detector.get("min_rssi_dbm")
    need = detector.get("min_matching_observations", 1)
    signatures = detector.get("signatures", {})

    counts: dict[str, int] = {}
    reached_at: dict[str, float] = {}
    n_used = 0
    for o in observations:
        if o["modality"] not in modalities:
            continue
        t = to_float(o["t_rel_s"])
        if t is None or t < 0 or t > window_s:
            continue
        rssi = to_float(o.get("rssi_dbm"))
        if min_rssi is not None and rssi is not None and rssi < min_rssi:
            continue
        n_used += 1
        for label in matching_classes(o, signatures):
            counts[label] = counts.get(label, 0) + 1
            if counts[label] == need and label not in reached_at:
                reached_at[label] = t

    if reached_at:
        pred = max(reached_at, key=lambda lb: (counts[lb], -reached_at[lb]))
        decision_t = reached_at[pred]
    else:
        pred, decision_t = NONE_LABEL, None
    return {
        "pred_present": pred != NONE_LABEL,
        "pred_label": pred,
        "decision_time_s": decision_t,
        "n_obs_used": n_used,
        "n_matches_pred": counts.get(pred, 0) if pred != NONE_LABEL else 0,
    }
