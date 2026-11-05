"""데이터 스키마와 설정·원본 데이터 검증.

원칙: 원본 관측값에는 통신 내용(페이로드), 원본 MAC/BD_ADDR, SSID, 사용자 지정 기기 이름처럼
사람이나 통신 내용과 연결될 수 있는 값을 저장하지 않는다. 허용된 컬럼만 받고,
금지 컬럼이나 MAC 주소 형태의 값이 보이면 오류로 처리한다.
"""

from __future__ import annotations

import re
from pathlib import Path

from .common import (
    EXPERIMENT_ID_RE,
    EXPERIMENTS,
    REAL_STATUS,
    SYNTHETIC_STATUS,
    csv_header,
    read_csv,
    rel,
    resolve,
)

MODALITIES = ("ble", "wifi")
# 관측 장비 하나가 두 방식을 시분할로 받는 경우(node_combo). 관측 행의 modality 는 여전히 ble | wifi
OBSERVER_MODALITIES = MODALITIES + ("wifi+ble",)
SAMPLE_TYPES = ("positive", "negative", "control")
NONE_LABEL = "none"

# 원본 관측값 컬럼: 이름 -> (필수 여부, 설명)
OBSERVATION_COLUMNS = {
    "trial_id": (True, "trials.csv의 시행 ID"),
    "t_rel_s": (True, "시행 시작 기준 경과 시간(초)"),
    "observer_id": (True, "설정 파일 observers[].id"),
    "modality": (True, "ble | wifi"),
    "device_token": (True, "실험별 비밀 키로 만든 비식별 토큰(원본 주소 아님)"),
    "rssi_dbm": (False, "수신 신호 세기(dBm)"),
    "channel": (False, "BLE 광고 채널(37/38/39) 또는 Wi-Fi 채널 번호"),
    "ble_pdu_type": (False, "ADV_IND, ADV_NONCONN_IND, SCAN_RSP 등"),
    "ble_company_id": (False, "Manufacturer Specific Data의 Company ID(16진수, 예: 0xFFFF)"),
    "ble_service_uuids": (False, "광고된 서비스 UUID, 세미콜론 구분"),
    "ble_name_pattern": (False, "이름 원문 대신, 수집 시 매칭된 패턴 ID"),
    "ble_tx_power_dbm": (False, "광고된 TX Power Level"),
    "wifi_frame_subtype": (False, "probe_req, beacon, action 등 관리 프레임 종류"),
    "wifi_oui": (False, "전역 할당 주소일 때의 제조사 OUI(로컬 주소면 비움)"),
    "wifi_mac_randomized": (False, "로컬 관리(랜덤) 주소 비트 여부 0/1"),
    "wifi_ie_signature": (False, "Information Element 구성의 해시(내용 원문 아님)"),
}

TRIAL_COLUMNS = {
    "trial_id": (True, "시행 ID(실험 내 고유)"),
    "condition_id": (True, "설정 파일 conditions[].condition_id"),
    "repetition": (True, "같은 조건 내 반복 번호(1부터)"),
    "event_time_s": (False, "대상 기기 작동/진입 시각(시행 시작 기준 초). 음성·대조 시행은 비움"),
    "collected_on": (False, "수집 날짜(YYYY-MM-DD)"),
    "started_at": (False, "시행 시작 시각(현지, ISO 8601). 관측 시각 = started_at + t_rel_s"),
    "notes": (False, "특이사항(개인정보 기재 금지)"),
}

# 저장하면 안 되는 컬럼 이름(소문자 비교)
FORBIDDEN_COLUMNS = {
    "mac", "mac_address", "macaddr", "src_mac", "dst_mac", "bssid", "bd_addr", "bdaddr",
    "address", "addr", "payload", "raw_payload", "adv_data", "raw", "raw_bytes", "data",
    "ssid", "probe_ssid", "local_name", "device_name", "name", "ip", "ip_address",
    "content", "message", "imei", "phone", "email", "owner", "person", "person_name",
}

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$")



class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    @property
    def ok(self) -> bool:
        return not self.errors

    def print(self, title: str) -> None:
        print(f"[{title}] 오류 {len(self.errors)}건, 경고 {len(self.warnings)}건")
        for e in self.errors:
            print(f"  ✗ {e}")
        for w in self.warnings:
            print(f"  ! {w}")


def class_labels(cfg: dict) -> list[str]:
    return [t["label"] for t in cfg.get("targets", [])]


def modality_set_name(ms: list[str]) -> str:
    return "+".join(ms)


def validate_config(cfg: dict, rep: Report) -> None:
    exp_id = cfg.get("experiment_id", "")
    if not EXPERIMENT_ID_RE.match(exp_id):
        rep.error(f"experiment_id '{exp_id}' 형식 오류 (예: EXP-001, EXP-0001-ble-baseline)")
    cfg_path = cfg.get("_config_path", "")
    want = f"{rel(EXPERIMENTS)}/{exp_id}/"
    if exp_id and want not in cfg_path:
        rep.warn(f"설정 파일 위치({cfg_path})가 {want} 와 다릅니다")

    status = cfg.get("data_status")
    if status not in (SYNTHETIC_STATUS, REAL_STATUS):
        rep.error(f"data_status는 '{REAL_STATUS}' 또는 '{SYNTHETIC_STATUS}' 이어야 합니다 (현재: {status})")

    for key in ("title", "research_question", "date", "inputs", "targets",
                "observers", "conditions", "detector", "evaluation"):
        if key not in cfg:
            rep.error(f"설정 키 누락: {key}")
    if not rep.ok:
        return

    # 승인은 외부 승인 사이트에서 관리한다(2026-11-03). 설정에 ethics 항목을 두지 않고 검증하지 않는다.

    labels = class_labels(cfg)
    if len(set(labels)) != len(labels):
        rep.error("targets[].label 중복")
    if NONE_LABEL in labels:
        rep.error(f"'{NONE_LABEL}' 은 예약된 레이블입니다")
    for t in cfg["targets"]:
        _check_device_ref(t, "targets", rep)

    obs_ids = [o.get("id") for o in cfg["observers"]]
    if len(set(obs_ids)) != len(obs_ids):
        rep.error("observers[].id 중복")
    for o in cfg["observers"]:
        if o.get("modality") not in OBSERVER_MODALITIES:
            rep.error(f"observer {o.get('id')}: modality는 {OBSERVER_MODALITIES} 중 하나여야 합니다")
        _check_device_ref(o, "observers", rep)

    cond_ids = [c.get("condition_id") for c in cfg["conditions"]]
    if len(set(cond_ids)) != len(cond_ids):
        rep.error("conditions[].condition_id 중복")
    for c in cfg["conditions"]:
        cid = c.get("condition_id")
        st = c.get("sample_type")
        tl = c.get("target_label")
        if st not in SAMPLE_TYPES:
            rep.error(f"condition {cid}: sample_type은 {SAMPLE_TYPES} 중 하나")
        if st == "positive" and tl not in labels:
            rep.error(f"condition {cid}: 양성 조건의 target_label '{tl}' 이 targets에 없습니다")
        if st == "negative" and tl != NONE_LABEL:
            rep.error(f"condition {cid}: 음성 조건의 target_label 은 '{NONE_LABEL}' 이어야 합니다")
        if not isinstance(c.get("repetitions"), int) or c["repetitions"] < 1:
            rep.error(f"condition {cid}: repetitions 는 1 이상의 정수")

    det = cfg["detector"]
    if det.get("type") != "signature_rule":
        rep.error("detector.type 은 현재 'signature_rule' 만 지원합니다")
    for label in det.get("signatures", {}):
        if label not in labels:
            rep.error(f"detector.signatures 에 targets에 없는 레이블: {label}")
    for label in labels:
        if label not in det.get("signatures", {}):
            rep.warn(f"{label}: detector.signatures 에 규칙이 없어 탐지될 수 없습니다")

    ev = cfg["evaluation"]
    for ms in ev.get("modality_sets", []):
        if not ms or any(m not in MODALITIES for m in ms):
            rep.error(f"evaluation.modality_sets 항목 오류: {ms}")
    cond_keys = set().union(*(c.keys() for c in cfg["conditions"])) if cfg["conditions"] else set()
    for g in ev.get("group_by", []):
        if g not in cond_keys:
            rep.error(f"evaluation.group_by '{g}' 가 conditions 의 키가 아닙니다")


def _check_device_ref(item: dict, kind: str, rep: Report) -> None:
    ref = item.get("device_ref")
    if not ref:
        rep.warn(f"{kind} {item.get('label') or item.get('id')}: device_ref(장비 기록 파일) 없음")
    elif not resolve(ref).exists():
        rep.warn(f"{kind}: device_ref 파일이 없습니다: {ref}")


def _check_columns(path: Path, spec: dict, rep: Report, extra_allowed: set[str]) -> list[str]:
    header = csv_header(path)
    lower = [h.strip().lower() for h in header]
    for h in lower:
        if h in FORBIDDEN_COLUMNS:
            rep.error(f"{rel(path)}: 금지된 컬럼 '{h}' (원본 주소·통신 내용·개인정보 저장 금지)")
        elif h not in spec and h not in extra_allowed:
            rep.error(f"{rel(path)}: 스키마에 없는 컬럼 '{h}' (필요하면 inputs.extra_columns_allowed 에 등록)")
    for col, (required, _) in spec.items():
        if required and col not in lower:
            rep.error(f"{rel(path)}: 필수 컬럼 누락 '{col}'")
    return header


def validate_inputs(cfg: dict, rep: Report, observations: str | None = None,
                    trials: str | None = None) -> tuple[list[dict], list[dict]]:
    """원본 파일을 검증하고 (observations, trials) 행을 반환. 오류 시 빈 리스트일 수 있음."""
    inputs = cfg.get("inputs", {})
    obs_path = resolve(observations or inputs.get("observations", ""))
    trials_path = resolve(trials or inputs.get("trials", ""))
    extra = set(inputs.get("extra_columns_allowed", []))
    for p in (obs_path, trials_path):
        if not p.is_file():
            rep.error(f"입력 파일이 없습니다: {rel(p)}")
    if not rep.ok:
        return [], []

    _check_columns(obs_path, OBSERVATION_COLUMNS, rep, extra)
    _check_columns(trials_path, TRIAL_COLUMNS, rep, extra)
    if not rep.ok:
        return [], []

    obs = read_csv(obs_path)
    trial_rows = read_csv(trials_path)

    cond_ids = {c["condition_id"] for c in cfg["conditions"]}
    trial_ids = set()
    for i, t in enumerate(trial_rows, start=2):
        tid = t["trial_id"]
        if tid in trial_ids:
            rep.error(f"trials.csv:{i}: trial_id 중복 '{tid}'")
        trial_ids.add(tid)
        if t["condition_id"] not in cond_ids:
            rep.error(f"trials.csv:{i}: 설정에 없는 condition_id '{t['condition_id']}'")

    observer_mod = {o["id"]: o["modality"] for o in cfg["observers"]}
    bad = 0
    for i, r in enumerate(obs, start=2):
        problems = []
        if r["trial_id"] not in trial_ids:
            problems.append(f"알 수 없는 trial_id '{r['trial_id']}'")
        if r["modality"] not in MODALITIES:
            problems.append(f"modality '{r['modality']}'")
        if r["observer_id"] not in observer_mod:
            problems.append(f"설정에 없는 observer_id '{r['observer_id']}'")
        elif r["modality"] not in observer_mod[r["observer_id"]].split("+"):
            problems.append("observer 와 modality 불일치")
        for k, v in r.items():
            if v and MAC_RE.match(v.strip()):
                problems.append(f"'{k}' 에 MAC 주소 형태의 값 — 비식별 토큰으로 바꿔야 함")
        if problems:
            bad += 1
            if bad <= 10:
                rep.error(f"{rel(obs_path)}:{i}: " + "; ".join(problems))
    if bad > 10:
        rep.error(f"{rel(obs_path)}: 그 밖에 {bad - 10}개 행 오류")

    counts = {}
    for t in trial_rows:
        counts[t["condition_id"]] = counts.get(t["condition_id"], 0) + 1
    for c in cfg["conditions"]:
        n = counts.get(c["condition_id"], 0)
        if n != c["repetitions"]:
            rep.warn(f"condition {c['condition_id']}: 계획 반복 {c['repetitions']}회, 실제 시행 {n}회")
    return obs, trial_rows
