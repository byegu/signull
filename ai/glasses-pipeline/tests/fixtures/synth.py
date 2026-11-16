"""합성 MQTT up 묶음 생성기 (data_status=synthetic, 실측 아님 — 정확도 근거로 쓰지 않는다).

형식은 docs/sensor-mqtt-contract.md §3 의 `up` 페이로드와 게이트웨이 Recorder 줄(`src=node`, `msg.type=obs`)을 따른다.
- 토큰은 가짜 16 hex(`a0000000…`, `b…`)다. 실제 기기 토큰이 아니다.
- 시각: 송신원 측정 시각 t_meas(UTC ms) → 수신기 `t_dev_ms = t_meas − start + boot_offset[rid]`,
  게이트웨이 수신 `t_host_ms` = 1 s UDP 묶음 경계로 올림 + 작은 지연(포락선 시계가 수렴하도록 일부 줄은 지연이 작다).
- 묶음: 게이트웨이 1 s 마다 1개, `seq` 0부터, `record_file`/`record_from` 은 줄 번호로 이어진다.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field

DATA_STATUS = "synthetic"


def tok(prefix: str, i: int) -> str:
    """가짜 토큰(소문자 hex 16자). prefix 는 hex 한 글자."""
    assert len(prefix) == 1 and prefix in "0123456789abcdef"
    return f"{prefix}{i:015x}"


@dataclass
class Device:
    """합성 송신원 1개. rssi: 수신기별 평균 dBm(없는 수신기는 못 받음)."""

    token: str
    rssi: dict[str, float]
    itvl_ms: int = 100
    pdu: str = "ADV_IND"
    company_id: str = ""
    service_uuids: str = ""
    tx_power: str = ""
    on_ms: int = 0              # start 기준 켜짐 시각
    off_ms: int | None = None   # start 기준 꺼짐 시각(None = 끝까지)
    p_rx: float = 0.8
    rssi_sd: float = 2.0
    silent: dict[str, tuple[int, int]] = field(default_factory=dict)  # 수신기별 침묵 구간 [a, b) ms


def glasses_like(token: str, rssi: dict[str, float], **kw) -> Device:
    """안경 비슷한 모양(연결 가능 광고, 서비스 UUID). ScriptedDetector 는 토큰으로 판정하므로 모양은 참고용."""
    return Device(token=token, rssi=rssi, itvl_ms=kw.pop("itvl_ms", 100), pdu="ADV_IND", service_uuids="FFF0", **kw)


def phone_like(token: str, rssi: dict[str, float], **kw) -> Device:
    return Device(token=token, rssi=rssi, itvl_ms=kw.pop("itvl_ms", 300), pdu="ADV_IND", company_id="0x004C",
                  tx_power="12", **kw)


def beacon_like(token: str, rssi: dict[str, float], **kw) -> Device:
    return Device(token=token, rssi=rssi, itvl_ms=kw.pop("itvl_ms", 1000), pdu="ADV_NONCONN_IND",
                  company_id="0xFFFF", **kw)


@dataclass
class Receiver:
    rid: str
    boot_id: int
    boot_offset_ms: int  # t_dev_ms = (t_meas − start) + boot_offset


def receivers(ids, seed: int = 1) -> list[Receiver]:
    rng = random.Random(seed)
    return [Receiver(r, rng.randint(1, 2**31), rng.randint(50_000, 5_000_000)) for r in ids]


def obs_lines(devices: list[Device], rxs: list[Receiver], start_ms: int, seconds: float, seed: int = 7,
              port_prefix: str = "udp:7777") -> list[dict]:
    """게이트웨이 Recorder 줄 목록(t_host_ms 오름차순). 맨 앞에 session 머리말(data_status=synthetic)."""
    rng = random.Random(seed)
    end = int(seconds * 1000)
    out: list[tuple[int, int, dict]] = []
    rx_by = {r.rid: r for r in rxs}
    for d in devices:
        t = d.on_ms + rng.randint(0, d.itvl_ms)
        stop = end if d.off_ms is None else min(end, d.off_ms)
        while t < stop:
            for rid, mean in d.rssi.items():
                r = rx_by.get(rid)
                if r is None:
                    continue
                sil = d.silent.get(rid)
                if sil and sil[0] <= t < sil[1]:
                    continue
                if rng.random() >= d.p_rx:
                    continue
                tm = t + rng.randint(0, 3)
                # 1 s UDP 묶음: 다음 초 경계 + 5–40 ms. 묶음 경계 근처 관측은 지연이 작아 포락선이 수렴한다.
                t_host = start_ms + (tm // 1000 + 1) * 1000 + rng.randint(5, 40)
                msg = {"type": "obs", "observer_id": rid, "t_dev_ms": tm + r.boot_offset_ms, "modality": "ble",
                       "device_token": d.token, "rssi_dbm": int(round(rng.gauss(mean, d.rssi_sd))), "channel": "",
                       "ble_pdu_type": d.pdu, "ble_company_id": d.company_id, "ble_service_uuids": d.service_uuids,
                       "ble_name_pattern": "", "ble_tx_power_dbm": d.tx_power}
                out.append((t_host, tm, {"t_host_ms": t_host, "src": "node", "msg": msg,
                                         "port": f"{port_prefix}/{rid}", "boot_id": r.boot_id}))
            t += d.itvl_ms + rng.randint(0, 10)
    out.sort(key=lambda x: (x[0], x[1]))
    head = {"t_host_ms": start_ms, "src": "session", "experiment_id": "V1-SYNTHETIC", "data_status": DATA_STATUS,
            "port": port_prefix, "observer_id": None, "detail": False}
    return [head] + [x[2] for x in out]


def hb_lines(rxs: list[Receiver], start_ms: int, seconds: float, port_prefix: str = "udp:7777") -> list[dict]:
    out = []
    for s in range(0, int(seconds), 5):
        for r in rxs:
            out.append({"t_host_ms": start_ms + s * 1000 + 50, "src": "node", "port": f"{port_prefix}/{r.rid}",
                        "boot_id": r.boot_id, "msg": {"type": "hb", "observer_id": r.rid, "modality": "ble",
                                                      "t_dev_ms": s * 1000 + r.boot_offset_ms, "started": True,
                                                      "key_set": True}})
    return out


@dataclass
class Gateway:
    gateway_id: str
    env: str = "local"
    gw_boot_id: str = "20261116T000000Z-v1aa"
    data_kind: str = "SYNTHETIC"
    seq: int = 0
    line_no: int = 0

    @property
    def topic(self) -> str:
        return f"signull/{self.env}/v1/gw/{self.gateway_id}/up"

    @property
    def record_file(self) -> str:
        return f"{self.gw_boot_id}.jsonl"

    def batch(self, items: list[dict], t_publish_ms: int) -> dict:
        p = {"v": 1, "gateway_id": self.gateway_id, "gw_boot_id": self.gw_boot_id, "seq": self.seq,
             "data_kind": self.data_kind, "record_file": self.record_file, "record_from": self.line_no,
             "t_publish_ms": t_publish_ms, "items": items}
        self.seq += 1
        self.line_no += len(items)
        return p

    def batches(self, lines: list[dict], bin_ms: int = 1000, publish_delay_ms: int = 100) -> list[dict]:
        """t_host_ms 기준 1 s 묶음으로 나눈다(게이트웨이 발행 주기 흉내). 2000줄 한도도 지킨다."""
        lines = sorted(lines, key=lambda d: d["t_host_ms"])
        out, cur, cur_bin = [], [], None
        for ln in lines:
            b = ln["t_host_ms"] // bin_ms
            if cur and (b != cur_bin or len(cur) >= 2000):
                out.append(self.batch(cur, cur_bin * bin_ms + bin_ms + publish_delay_ms))
                cur = []
            cur_bin = b
            cur.append(ln)
        if cur:
            out.append(self.batch(cur, cur_bin * bin_ms + bin_ms + publish_delay_ms))
        return out


def encode(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def seat_rssi(seat_xy: tuple[float, float], sensor_xy: dict[str, tuple[float, float]], p0: float = -50.0,
              n: float = 2.2) -> dict[str, float]:
    """로그 거리 감쇠로 자리별 수신기 평균 RSSI(합성 맵·합성 관측 공용)."""
    out = {}
    for rid, (x, y) in sensor_xy.items():
        d = max(0.3, math.dist(seat_xy, (x, y)))
        out[rid] = p0 - 10 * n * math.log10(d)
    return out


def fpmap_sha256(doc: dict) -> str:
    """fpmap-1 문서 규칙(locate/fpmap.py 머리말): `sha256` 키를 뺀 정규 JSON(키 정렬, `,` `:`, UTF-8)의 sha256."""
    import hashlib
    body = {k: v for k, v in doc.items() if k != "sha256"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def synth_fpmap(fpmap_id: str, room_id: str, layout_version: int, seats: list[dict],
                sensor_xy: dict[str, tuple[float, float]], sigma: float = 3.0, threshold: float = 0.85) -> dict:
    """fpmap-1 형식(01 §6.2) 합성 맵. seats: [{fp_seat_id, layout_seat_id, label, xy}]. data_status=synthetic."""
    sensors = list(sensor_xy)
    mu = [[round(seat_rssi(s["xy"], sensor_xy)[k], 2) for k in sensors] for s in seats]
    doc = {"fpmap_id": fpmap_id, "schema": "fpmap-1", "room_id": room_id, "layout_version": layout_version,
           "data_status": DATA_STATUS,
           "seats": [{"fp_seat_id": s["fp_seat_id"], "layout_seat_id": s["layout_seat_id"], "label": s["label"]}
                     for s in seats],
           "sensors": sensors, "mu": mu, "sigma": [sigma] * len(sensors),
           "hmm": {"tau_s": 20, "alpha": 1.0, "lookback_s": 120, "threshold": threshold, "horizon_s": 20,
                   "min_sensors": 2},
           "basis": {"recordings": [], "fit": "synthetic", "threshold_basis": "synthetic test only"}}
    doc["sha256"] = fpmap_sha256(doc)
    return doc
