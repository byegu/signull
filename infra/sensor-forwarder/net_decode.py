"""센서 UDP 데이터그램 본문 해석과 기록 줄 변환 (S15P31B104-110).

원본: Iot/tools/aiglass/net_udp.py, 동기 사본 (parse·decode_bin·_detail·expand_short 와 상수).
S15P31B104-239: 펌웨어 0.5.8-net 이진 상세 확장(ver 3, NETDETAIL ON) 해석 추가. 이 사본이 옛 판이면 ver 3 은 '모르는 버전'으로 버린다.
설치본(zip)에는 Iot/ 가 없어 그대로 옮겨 왔다. 원본이 바뀌면 이 파일도 같이 고친다.
test_net_decode.py 가 같은 입력에 대해 원본과 결과가 같은지 확인한다(원본이 있는 저장소에서만).

datagram_lines 는 실험실 `make live` 의 기록(live.py Hub.on_dgram·node_line)과 같은 줄을 만든다.
- src "dgram" 머리 정보 1줄(내용 없음) + src "node" 메시지 줄들. 108 계약 `up` 의 items 원소가 된다.
- 관측 내용은 펌웨어가 낸 값 그대로다(주소는 실험 키 HMAC 토큰). 화면·로그에 출력하지 않는다.
표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass, field

# ---- 아래는 원본 net_udp.py 와 같게 유지한다 ----
MAGIC = b"AG"
HEADER = struct.Struct("<2sBBIIHHB")  # magic, ver, flags, boot_id, seq, n_lines, raw_len, oid_len
FLAG_DEFLATE = 1
FLAG_SHORT = 2
FLAG_BIN = 4
FLAG_DETAIL = 8  # ver 3: 이진 + 광고 상세 확장
VERSIONS = (1, 2, 3)

# 상세 확장 dx 비트 — 펌웨어 bin_fmt.h BF_AK_* / BF_DX_* 와 같게
ADDR_KINDS = ("public", "random_static", "rpa", "nrpa", "random_reserved")
DX_FLAGS, DX_NAME, DX_MFG, DX_TRUNC = 0x08, 0x10, 0x20, 0x40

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
    if ver not in VERSIONS:
        raise DatagramError(f"모르는 버전 {ver} (지원: 1, 2, 3)")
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
        dg.messages, dg.bad_lines = decode_bin(body, oid, detail=ver >= 3 and bool(flags & FLAG_DETAIL))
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


def _detail(body: bytes, i: int) -> tuple[dict, int]:
    """속성 묶음 끝의 상세 확장(ver 3) → USB DETAIL 과 같은 키."""
    dx, dlen = body[i], body[i + 1]
    i += 2
    ak = dx & 0x07
    # 주소 종류 7 = 모름(NETDETAIL 을 켠 직후 상세 없이 쌓였던 관측) → 빈 값
    out = {"ble_addr_kind": ADDR_KINDS[ak] if ak < len(ADDR_KINDS) else "", "ble_data_len": dlen,
           "ble_ad_types": "", "ble_flags": "", "ble_mfg_len": 0, "ble_name_len": "",
           "ble_data_trunc": 1 if dx & DX_TRUNC else 0}
    if dx & DX_FLAGS:
        out["ble_flags"] = "0x%02X" % body[i]
        i += 1
    if dx & DX_NAME:
        out["ble_name_len"] = str(body[i])
        i += 1
    if dx & DX_MFG:
        out["ble_mfg_len"] = body[i]
        i += 1
    n = body[i]
    if i + 1 + n > len(body):
        raise DatagramError("상세 AD 타입 목록이 잘림")
    out["ble_ad_types"] = ";".join("%02X" % t for t in body[i + 1:i + 1 + n])
    return out, i + 1 + n


def decode_bin(body: bytes, oid: str, detail: bool = False) -> tuple[list[dict], int]:
    """이진 고정 형식 내용 → 메시지(dict) 목록. 관측은 전체 형식과 같은 키로 복원한다.

    detail=True(ver 3) 이면 속성 묶음마다 상세 확장을 읽어 붙인다. ver 2 는 False(기본, 예전과 같음).
    """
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
            if detail:
                d, i = _detail(body, i)
                prof.update(d)
            profs.append(prof)
        else:
            prof = profs[body[i]]
            i += 1
        out.append({"type": "obs", "observer_id": oid, "t_dev_ms": t, "modality": "ble", "device_token": tok,
                    "rssi_dbm": rssi, "channel": "", **prof})
    return out, 0
# ---- 원본 사본 끝 ----


def port_name(listen_port: int, observer_id: str) -> str:
    """live.py run_udp 의 가상 포트 이름과 같게 "udp:<포트>/<observer_id>"."""
    return f"udp:{int(listen_port)}/{observer_id}"


def datagram_lines(dg: Datagram, port: str, t_rx_ms: int) -> list[dict]:
    """데이터그램 1개 → 기록 줄들. live.py Hub.on_dgram(머리 정보)과 node_line(메시지)과 같은 필드.

    node_line 처럼 dict 가 아니거나 type 이 없는 메시지는 버린다. node_gw 의 "dg"(BLE 경유 데이터그램)는
    UDP 로 오지 않으므로 다루지 않는다. 메시지 dict 는 복사하지 않고 그대로 싣는다(호출자가 고치지 않는다).
    """
    out = [{"t_host_ms": t_rx_ms, "src": "dgram", "port": port, "observer_id": dg.observer_id,
            "boot_id": dg.boot_id, "seq": dg.seq, "n_msgs": len(dg.messages), "wire_len": dg.wire_len,
            "raw_len": dg.raw_len, "bad_lines": dg.bad_lines}]
    for m in dg.messages:
        if isinstance(m, dict) and "type" in m:
            out.append({"t_host_ms": t_rx_ms, "src": "node", "msg": m, "port": port, "boot_id": dg.boot_id})
    return out
