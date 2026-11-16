"""정규 관측 스키마·정답 상수·특징 금지 목록.

관측 1행 = 한 수신기가 받은 광고 보고 1건. 결측은 null 이며 이 단계에서 채우지 않는다.
원본 광고 바이트·주소·이름은 펌웨어 설계상 수집되지 않으므로 해당 컬럼(adv_raw_hex, mfg_data_hex,
service_data_hex, local_name)은 항상 null 이다. 값을 만들어 넣지 않는다.
"""

from __future__ import annotations

import re

import pyarrow as pa

ADAPTER_VERSION = "adapter-1.0.0"

GLASSES = "GLASSES-X01ULTRA"
OTHER = "OTHER"
UNLABELED = "UNLABELED"
ABSTAIN = "ABSTAIN"
CLASSES = (GLASSES, OTHER)  # 지도 학습·평가 대상 클래스(UNLABELED 제외)

# 장치 상태 어휘(EXP-010 세션 머리 states 기준). 마커가 이 목록에 있으면 device_state 로 본다.
DEVICE_STATES = ("off", "boot", "pairing", "connected_idle", "worn_idle", "photo", "video",
                 "media_transfer", "voice_ai", "in_case")

ALWAYS_NULL = ("adv_raw_hex", "mfg_data_hex", "service_data_hex", "local_name")

OBS_SCHEMA = pa.schema([
    ("session_id", pa.string()),
    ("experiment_id", pa.string()),
    ("receiver_id", pa.string()),
    ("receiver_hw", pa.string()),
    ("t_rx_dev_ms", pa.int64()),
    ("t_host_ms", pa.int64()),
    ("t_aligned_ms", pa.int64()),
    ("clock_offset_ms", pa.float64()),
    ("uplink_delay_ms", pa.float64()),
    ("clock_source", pa.string()),       # 확장: sync | obs_envelope | host
    ("boot_id", pa.string()),
    ("src_key", pa.string()),
    ("addr_kind", pa.string()),
    ("rssi_dbm", pa.int16()),
    ("pdu_type", pa.string()),
    ("adv_props", pa.string()),
    ("adv_raw_hex", pa.string()),
    ("adv_len", pa.int16()),
    ("ad_types", pa.string()),
    ("flags", pa.string()),
    ("company_id", pa.string()),
    ("mfg_len", pa.int16()),
    ("mfg_data_hex", pa.string()),
    ("service_uuids", pa.string()),
    ("service_data_hex", pa.string()),
    ("name_pattern_id", pa.string()),
    ("local_name", pa.string()),
    ("tx_power_dbm", pa.int16()),
    ("primary_phy", pa.string()),
    ("secondary_phy", pa.string()),
    ("scan_mode", pa.string()),
    ("scan_cfg", pa.string()),
    ("channel", pa.int16()),
    ("detail", pa.bool_()),              # 확장: 이 행에 DETAIL 필드가 있었는지
    ("is_exact_dup", pa.bool_()),        # 확장: 같은 수신기·같은 t_rx_dev_ms·같은 내용의 반복 보고
])
OBS_COLUMNS = [f.name for f in OBS_SCHEMA]

# 정답 근거 필드 — 특징 금지. 이 필드를 쓰는 탐지기는 uses_label_source=True(평가표에 'circular').
LABEL_SOURCE_FIELDS = ("name_pattern_id",)

# 특징 이름 금지 규칙(정규식, 소문자 이름에 search). 신원·수신기 신원·정답 근거·공간 특징 금지.
# n_receivers_seen 같은 '수신기 수'는 신원이 아니므로 허용(receiver_id 와 구분).
FEATURE_DENYLIST = (
    r"src_key", r"device_token", r"(^|_)token(_|$)", r"name_pattern", r"local_name", r"receiver_id",
    r"observer", r"boot_id", r"rssi", r"(^|_)addr(_|$)", r"(^|_)mac(_|$)", r"(^|_)[xy](_m)?$", r"(^|_)seat",
    r"wearer", r"position", r"(^|_)loc(_|$)", r"session_id", r"experiment", r"(^|_)port(_|$)",
)
# addr_kind 는 주소 '종류'(public/rpa…)라 신원이 아니다 → 명시적 허용.
FEATURE_ALLOWLIST_EXCEPTIONS = ("cat_addr_kind",)

MAC_RE = re.compile(r"(?i)\b[0-9a-f]{2}([:-])[0-9a-f]{2}(\1[0-9a-f]{2}){4}\b")


def check_feature_names(names, use_rssi: bool = False) -> list[str]:
    """금지 목록에 걸리는 특징 이름 목록을 돌려준다(빈 목록이면 통과)."""
    bad = []
    for n in names:
        low = n.lower()
        if n in FEATURE_ALLOWLIST_EXCEPTIONS:
            continue
        for d in FEATURE_DENYLIST:
            if d == "rssi" and use_rssi:
                continue
            if re.search(d, low):
                bad.append(n)
                break
        if MAC_RE.search(n):
            bad.append(n)
    return bad
