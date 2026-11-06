"""node_ble NET_UPLINK UDP 데이터그램 해석 (펌웨어 0.4.0-net, firmware/node_ble/main/net_uplink.c).

데이터그램 = 머리말 + 내용
  머리말(리틀 엔디언): b"AG", ver(1)=1|2, flags(1: b0 deflate, b1 짧은 형식, b2 이진 고정 형식), boot_id(u32), seq(u32),
  줄 수(u16), 압축 전 길이(u16), observer_id 길이(u8) + observer_id
  내용: 줄들('\n' 구분). flags b0 이면 raw deflate(zlib 헤더 없음) → zlib.decompress(data, -15).
이진 고정 형식(b2, ver 2, 펌웨어 0.5.0-net bin_fmt.c): 레코드 = 텍스트 줄 또는 사전 부호화한 관측 → decode_bin.
짧은 형식(b1): obs 줄만 키가 짧고 type·observer_id·modality·빈 값이 빠져 있다 → 원래 키로 되돌린다.
  표 SHORT_KEYS 는 펌웨어 K_LONG/K_SHORT 와 같아야 한다.

표준 라이브러리만 쓴다. 이 모듈은 줄(dict) 복원과 유실 계산만 한다(저장·화면은 호출자).
"""

from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass, field

MAGIC = b"AG"
HEADER = struct.Struct("<2sBBIIHHB")  # magic, ver, flags, boot_id, seq, n_lines, raw_len, oid_len
FLAG_DEFLATE = 1
FLAG_SHORT = 2
FLAG_BIN = 4

# 이진 형식의 미리 정한 사전 — 펌웨어 bin_fmt.h BF_PDU_* 와 같은 순서
PDU_NAMES = ("ADV_IND", "ADV_DIRECT_IND", "ADV_SCAN_IND", "ADV_NONCONN_IND", "SCAN_RSP", "LEGACY_OTHER",
             "EXT_ADV_CONN", "EXT_ADV_SCAN", "EXT_ADV_NONCONN")

SHORT_KEYS = {
    "t": "t_dev_ms", "d": "device_token", "r": "rssi_dbm", "c": "channel", "p": "ble_pdu_type",
    "m": "ble_company_id", "u": "ble_service_uuids", "n": "ble_name_pattern", "x": "ble_tx_power_dbm",
    "ak": "ble_addr_kind", "ap": "ble_adv_props", "p1": "ble_primary_phy", "p2": "ble_secondary_phy",
    "sd": "ble_adv_sid", "pi": "ble_periodic_itvl", "ds": "ble_data_status", "dl": "ble_data_len",
    "at": "ble_ad_types", "fl": "ble_flags", "ml": "ble_mfg_len", "hx": "ble_hdr_tx_power_dbm",
}
# 짧은 형식에서 빈 값이라 빠졌을 수 있는 기본 obs 필드(DETAIL 아닌 것) → 빈 문자열로 되돌린다
BASE_OBS_FIELDS = ("channel", "ble_pdu_type", "ble_company_id", "ble_service_uuids", "ble_name_pattern",
                   "ble_tx_power_dbm")


class DatagramError(ValueError):
    """형식이 맞지 않는 데이터그램."""


@dataclass
class Datagram:
    observer_id: str
    boot_id: int
    seq: int
    flags: int
    n_lines: int
    raw_len: int
    wire_len: int
    messages: list[dict] = field(default_factory=list)
    bad_lines: int = 0


def expand_short(m: dict, observer_id: str) -> dict:
    """짧은 형식 obs 한 줄을 원래 키의 obs 로."""
    out = {"type": "obs", "observer_id": observer_id}
    for k, v in m.items():
        out[SHORT_KEYS.get(k, k)] = v
    out.setdefault("modality", "ble")
    for k in BASE_OBS_FIELDS:
        out.setdefault(k, "")
    # 키 순서를 펌웨어 전체 형식과 비슷하게(type, observer_id, t_dev_ms, modality, …)
    order = ["type", "observer_id", "t_dev_ms", "modality", "device_token", "rssi_dbm", "channel"]
    return {**{k: out[k] for k in order if k in out}, **{k: v for k, v in out.items() if k not in order}}


def parse(data: bytes) -> Datagram:
    if len(data) < HEADER.size or data[:2] != MAGIC:
        raise DatagramError("머리말 없음(AG 아님) — node_ble 0.4.0-net UDP 가 아닌 데이터그램")
    magic, ver, flags, boot_id, seq, n_lines, raw_len, oid_len = HEADER.unpack_from(data)
    if ver not in (1, 2):
        raise DatagramError(f"모르는 버전 {ver} (지원: 1, 2)")
    off = HEADER.size
    if len(data) < off + oid_len:
        raise DatagramError("observer_id 가 잘림")
    oid = data[off:off + oid_len].decode("ascii", "replace")
    body = data[off + oid_len:]
    if flags & FLAG_DEFLATE:
        try:
            body = zlib.decompress(body, -15)
        except zlib.error as e:
            raise DatagramError(f"압축 풀기 실패: {e}") from e
    if len(body) != raw_len:
        raise DatagramError(f"내용 길이 {len(body)} ≠ 머리말 {raw_len}")
    dg = Datagram(oid, boot_id, seq, flags, n_lines, raw_len, len(data))
    if flags & FLAG_BIN:
        dg.messages, dg.bad_lines = decode_bin(body, oid)
        return dg
    for ln in body.split(b"\n"):
        if not ln.strip():
            continue
        try:
            m = json.loads(ln)
        except ValueError:
            dg.bad_lines += 1
            continue
        if flags & FLAG_SHORT and "type" not in m:
            m = expand_short(m, oid)
        dg.messages.append(m)
    return dg


@dataclass
class SeqTracker:
    """(observer_id, boot_id) 마다 seq 로 유실·중복·순서 바뀜을 센다."""
    received: int = 0
    lost: int = 0
    duplicate: int = 0
    reordered: int = 0
    _next: dict = field(default_factory=dict)
    _seen: dict = field(default_factory=dict)

    def add(self, dg: Datagram) -> None:
        key = (dg.observer_id, dg.boot_id)
        seen = self._seen.setdefault(key, set())
        if dg.seq in seen:
            self.duplicate += 1
            return
        seen.add(dg.seq)
        self.received += 1
        nxt = self._next.get(key)
        if nxt is None:
            self._next[key] = dg.seq + 1
        elif dg.seq == nxt:
            self._next[key] = nxt + 1
        elif dg.seq > nxt:
            self.lost += dg.seq - nxt  # 빈 번호 → 일단 유실, 늦게 오면 되돌림
            self._next[key] = dg.seq + 1
        else:
            self.reordered += 1
            self.lost -= 1

    def summary(self) -> dict:
        total = self.received + self.lost
        return {"datagrams_received": self.received, "datagrams_lost": self.lost, "duplicates": self.duplicate,
                "reordered": self.reordered,
                "datagram_delivery": (self.received / total) if total else None}


def _varint(b: bytes, i: int) -> tuple[int, int]:
    v = shift = 0
    while True:
        if i >= len(b):
            raise DatagramError("varint 가 잘림")
        c = b[i]
        i += 1
        v |= (c & 0x7F) << shift
        if c < 0x80:
            return v, i
        shift += 7


def decode_bin(body: bytes, oid: str) -> tuple[list[dict], int]:
    """이진 고정 형식 내용 → 메시지(dict) 목록. 관측은 전체 형식과 같은 키로 복원한다."""
    out: list[dict] = []
    toks: list[str] = []
    profs: list[dict] = []
    prev_t = None
    i = 0
    while i < len(body):
        h = body[i]
        i += 1
        if h == 0x00:  # 텍스트 줄
            n, i = _varint(body, i)
            try:
                out.append(json.loads(body[i:i + n]))
            except ValueError:
                return out, 1
            i += n
            continue
        if not h & 0x01:
            raise DatagramError(f"모르는 레코드 0x{h:02X}")
        new_tok, new_prof = bool(h & 0x80), bool(h & 0x40)
        v, i = _varint(body, i)
        if prev_t is None:
            t = v
        else:
            t = prev_t + ((v >> 1) ^ -(v & 1))
        prev_t = t
        if new_tok:
            toks.append(body[i:i + 8].hex())
            tok = toks[-1]
            i += 8
        else:
            tok = toks[body[i]]
            i += 1
        rssi = struct.unpack_from("<b", body, i)[0]
        i += 1
        if new_prof:
            pdu, pf = body[i], body[i + 1]
            i += 2
            prof = {"ble_pdu_type": PDU_NAMES[pdu] if pdu < len(PDU_NAMES) else str(pdu),
                    "ble_company_id": "", "ble_service_uuids": "", "ble_name_pattern": "", "ble_tx_power_dbm": ""}
            if pf & 0x01:
                prof["ble_company_id"] = "0x%04X" % struct.unpack_from("<H", body, i)[0]
                i += 2
            if pf & 0x02:
                prof["ble_tx_power_dbm"] = str(struct.unpack_from("<b", body, i)[0])
                i += 1
            if pf & 0x04:
                n = body[i]
                prof["ble_service_uuids"] = body[i + 1:i + 1 + n].decode("ascii", "replace")
                i += 1 + n
            if (pf >> 3) & 0x07:
                prof["ble_name_pattern"] = "P%d" % ((pf >> 3) & 0x07)
            profs.append(prof)
        else:
            prof = profs[body[i]]
            i += 1
        out.append({"type": "obs", "observer_id": oid, "t_dev_ms": t, "modality": "ble", "device_token": tok,
                    "rssi_dbm": rssi, "channel": "", **prof})
    return out, 0
