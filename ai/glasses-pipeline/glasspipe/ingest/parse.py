"""MQTT `up` 묶음 검증·파싱과 줄 정규화(docs/sensor-mqtt-contract.md §2–§3, 01 문서 §4.1–§4.2).

- 묶음 형식 오류는 묶음 전체를, 줄 형식 오류는 그 줄만 버린다(`InputRejected`). 예외 메시지에 토큰·관측 값을 넣지 않는다.
- 줄 정규화는 bledetect `SessionContext.obs_row` 를 그대로 써서 학습·평가 경로와 같은 열·null 규칙을 지킨다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from bledetect.adapter import SessionContext

from ..contract.errors import InputRejected, RejectReason
from ..contract.types import MQTT_PAYLOAD_VERSION, DataKind

TOPIC_RE = re.compile(r"^signull/([^/]+)/v1/gw/([^/]+)/(up|status)$")
GATEWAY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")
RECEIVER_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
U32_MAX = 2**32 - 1

# ---- 원본: Iot/tools/aiglass/schema.py FORBIDDEN_COLUMNS·MAC_RE (infra/sensor-forwarder/gateway_publish.py 와 같은 사본) ----
FORBIDDEN_KEYS = frozenset({
    "mac", "mac_address", "macaddr", "src_mac", "dst_mac", "bssid", "bd_addr", "bdaddr",
    "address", "addr", "payload", "raw_payload", "adv_data", "raw", "raw_bytes", "data",
    "ssid", "probe_ssid", "local_name", "device_name", "name", "ip", "ip_address",
    "content", "message", "imei", "phone", "email", "owner", "person", "person_name",
})
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$|^[0-9A-Fa-f]{12}$")
# ---- 사본 끝 ----


def has_private(obj: Any) -> bool:
    """금지 키(대소문자 무시)나 MAC 형태 문자열이 어디든(중첩 포함) 있으면 True."""
    if isinstance(obj, dict):
        return any(str(k).lower() in FORBIDDEN_KEYS or has_private(v) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return any(has_private(v) for v in obj)
    if isinstance(obj, str):
        return bool(MAC_RE.match(obj.strip()))
    return False


def parse_topic(topic: str) -> tuple[str, str, str] | None:
    """토픽 → (env, gatewayId, 'up'|'status'). 계약 형식이 아니면 None."""
    m = TOPIC_RE.match(topic or "")
    if not m or not GATEWAY_ID_RE.match(m.group(2)):
        return None
    return m.group(1), m.group(2), m.group(3)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def decode_json(payload: bytes | str | dict) -> dict:
    """페이로드 → dict. 객체가 아니면 BAD_JSON."""
    if isinstance(payload, dict):
        return payload
    try:
        if isinstance(payload, (bytes, bytearray, memoryview)):
            payload = bytes(payload).decode("utf-8")
        data = json.loads(payload)
    except (ValueError, UnicodeDecodeError, TypeError):
        raise InputRejected(RejectReason.BAD_JSON) from None
    if not isinstance(data, dict):
        raise InputRejected(RejectReason.BAD_JSON)
    return data


@dataclass(frozen=True)
class UpBatch:
    """검증된 `up` 묶음 머리 + 원소. `items` 는 게이트웨이 JSONL 줄 그대로(고치지 않음)."""

    gateway_id: str
    gw_boot_id: str
    seq: int
    data_kind: DataKind
    record_file: str
    record_from: int
    t_publish_ms: int | None
    items: list


def parse_up(topic_gateway: str, data: dict) -> UpBatch:
    """`up` 페이로드 검증. 실패 시 InputRejected(묶음 단위)."""
    v = data.get("v")
    if not _is_int(v) or v != MQTT_PAYLOAD_VERSION:
        raise InputRejected(RejectReason.BAD_VERSION)
    if data.get("gateway_id") != topic_gateway:
        raise InputRejected(RejectReason.TOPIC_PAYLOAD_MISMATCH)
    boot, seq, rf, rfrom, items = (data.get(k) for k in ("gw_boot_id", "seq", "record_file", "record_from", "items"))
    if not isinstance(boot, str) or not (1 <= len(boot) <= 32):
        raise InputRejected(RejectReason.BAD_ENVELOPE, "gw_boot_id")
    if not _is_int(seq) or not (0 <= seq <= U32_MAX):
        raise InputRejected(RejectReason.BAD_ENVELOPE, "seq")
    if not isinstance(rf, str) or not rf or "/" in rf or "\\" in rf:
        raise InputRejected(RejectReason.BAD_ENVELOPE, "record_file")
    if not _is_int(rfrom) or rfrom < 0:
        raise InputRejected(RejectReason.BAD_ENVELOPE, "record_from")
    if not isinstance(items, list):
        raise InputRejected(RejectReason.BAD_ENVELOPE, "items")
    try:
        kind = DataKind(data.get("data_kind"))
    except ValueError:
        raise InputRejected(RejectReason.BAD_DATA_KIND) from None
    tp = data.get("t_publish_ms")
    return UpBatch(topic_gateway, boot, seq, kind, rf, rfrom, tp if _is_int(tp) else None, items)


@dataclass(frozen=True)
class SyncSample:
    """펌웨어 `sync` 응답(SYNC 명령). 운영 노트북은 보내지 않지만 들어오면 시계 정렬에 쓴다."""

    receiver_id: str
    boot_id: str | None
    t_dev_ms: int
    t_ref_ms: int


class LineNormalizer:
    """게이트웨이 JSONL 줄 1개 → 정규 행 dict(obs_row 열) / SyncSample / None(관측 아님).

    obs 줄 검사: 개인정보(금지 키·MAC) → 수신기 ID → 토큰(소문자 hex 16) → t_dev_ms ≥ 0·t_host_ms 정수.
    """

    def __init__(self):
        # 헤더 없는 문맥: 이름 패턴 목록이 없어 name_pattern_id 는 '?P<k>' 형태로 남는다(탐지 특징 아님).
        self._ctx = SessionContext("glasspipe/live", None)

    def normalize(self, item: Any) -> dict | SyncSample | None:
        if not isinstance(item, dict):
            raise InputRejected(RejectReason.BAD_ITEM)
        if item.get("src") != "node":
            return None
        msg = item.get("msg")
        if not isinstance(msg, dict):
            raise InputRejected(RejectReason.BAD_ITEM)
        mtype = msg.get("type")
        if mtype not in ("obs", "sync"):
            return None
        if has_private(item):
            raise InputRejected(RejectReason.FORBIDDEN_KEY)
        if mtype == "sync":
            return self._sync(item, msg)
        row = self._ctx.obs_row(item)
        if row is None:  # modality != ble
            return None
        rx = row.get("receiver_id")
        if not isinstance(rx, str) or not RECEIVER_RE.match(rx):
            raise InputRejected(RejectReason.BAD_RECEIVER)
        tok = row.get("src_key")
        if not isinstance(tok, str) or not TOKEN_RE.match(tok):
            raise InputRejected(RejectReason.BAD_TOKEN)
        t_dev, t_host = msg.get("t_dev_ms"), item.get("t_host_ms")
        if not _is_int(t_dev) or t_dev < 0 or not _is_int(t_host) or t_host <= 0:
            raise InputRejected(RejectReason.BAD_TIME)
        return row

    @staticmethod
    def _sync(item: dict, msg: dict) -> SyncSample:
        rx = msg.get("observer_id") or item.get("observer_id")
        t_dev, t_ref = msg.get("t_dev_ms"), msg.get("t_ref_ms")
        if not isinstance(rx, str) or not RECEIVER_RE.match(rx):
            raise InputRejected(RejectReason.BAD_RECEIVER)
        if not _is_int(t_dev) or t_dev < 0 or not _is_int(t_ref) or t_ref <= 0:
            raise InputRejected(RejectReason.BAD_TIME)
        boot = item.get("boot_id")
        return SyncSample(rx, str(boot) if boot is not None else None, t_dev, t_ref)
