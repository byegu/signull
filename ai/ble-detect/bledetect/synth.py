"""합성 make live JSONL 생성기(인터페이스·테스트 전용, data_status=synthetic).

실측이 아니다. 성능 주장·실측 데이터와 혼용 금지(ingest/split/compare 가 거부). 토큰은 가짜 값(00000000f0000…)이다.
구조만 실측 형식을 따른다: session 머리, node obs/hb/sync, dgram, marker, trial.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

SYN_EXP = "SYN-001-synthetic"


def _tok(i: int) -> str:
    return f"{0xF0000000 + i:016x}"


def write_session(path: Path, seed: int, seconds: int, n_rx: int = 3, glasses: bool = True, n_other: int = 12,
                  start_ms: int = 1_800_000_000_000, detail: bool = False, dup_every: int = 97) -> Path:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    t0 = start_ms
    lines.append({"t_host_ms": t0, "src": "session", "experiment_id": SYN_EXP, "data_status": "synthetic",
                  "port": "udp:0", "observer_id": None, "detail": detail,
                  "watch": {"company_ids": [], "service_uuids": [], "name_patterns": ["x01"]},
                  "states": ["off", "worn_idle", "photo"], "started_at_utc": "synthetic"})
    rxs = [f"SYN-R{i + 1}" for i in range(n_rx)]
    offs = {r: rng.randint(-5_000_000, 5_000_000) for r in rxs}
    boots = {r: rng.randint(1, 2**31) for r in rxs}
    devs = []
    if glasses:
        devs.append({"tok": _tok(seed * 100), "itvl": 100, "pdu": "ADV_IND", "cid": "", "svc": "FFF0", "tx": "",
                     "name": "P1", "p_rx": 0.6})
    for k in range(n_other):
        kind = rng.choice(["phone", "beacon", "tag"])
        if kind == "phone":
            d = {"pdu": "ADV_IND", "cid": "0x004C", "svc": "", "tx": str(rng.choice([8, 12])), "itvl": rng.choice([180, 300])}
        elif kind == "beacon":
            d = {"pdu": "ADV_NONCONN_IND", "cid": "0xFFFF", "svc": "", "tx": "", "itvl": rng.choice([100, 1000])}
        else:
            d = {"pdu": "ADV_NONCONN_IND", "cid": "", "svc": "FEF3", "tx": "", "itvl": rng.choice([500, 2000])}
        d.update({"tok": _tok(seed * 100 + k + 1), "name": "", "p_rx": rng.uniform(0.2, 0.7)})
        devs.append(d)
    events = []
    for d in devs:
        on_from = rng.randint(0, seconds * 300)
        t = on_from + rng.randint(0, d["itvl"])
        while t < seconds * 1000:
            for r in rxs:
                if rng.random() < d["p_rx"]:
                    events.append((t + rng.randint(0, 3), r, d))
            t += d["itvl"] + rng.randint(0, 10)
    events.sort(key=lambda e: e[0])
    for i, (t, r, d) in enumerate(events):
        msg = {"type": "obs", "observer_id": r, "t_dev_ms": t + offs[r] + 10_000_000, "modality": "ble",
               "device_token": d["tok"], "rssi_dbm": rng.randint(-90, -40), "channel": "", "ble_pdu_type": d["pdu"],
               "ble_company_id": d["cid"], "ble_service_uuids": d["svc"], "ble_name_pattern": d["name"],
               "ble_tx_power_dbm": d["tx"]}
        if detail:
            msg.update({"ble_addr_kind": "public" if d["name"] else "rpa", "ble_adv_props": "0x13", "ble_primary_phy": "1M",
                        "ble_secondary_phy": "", "ble_data_len": 20, "ble_ad_types": "01;09", "ble_flags": "0x06",
                        "ble_mfg_len": 0, "ble_hdr_tx_power_dbm": ""})
        host = t0 + t + rng.randint(20, 900)  # 묶음 업링크 지연 흉내
        rec = {"t_host_ms": host, "src": "node", "msg": msg, "port": f"udp:0/{r}", "boot_id": boots[r]}
        lines.append(rec)
        if dup_every and i % dup_every == 0:
            lines.append(dict(rec))  # 정확한 반복 보고
    for s in range(0, seconds, 5):
        for r in rxs:
            lines.append({"t_host_ms": t0 + s * 1000 + 3, "src": "node", "port": f"udp:0/{r}", "boot_id": boots[r],
                          "msg": {"type": "sync", "observer_id": r, "t_ref_ms": t0 + s * 1000,
                                  "t_dev_ms": s * 1000 + offs[r] + 10_000_000 - 0 + rng.randint(1, 15), "src": "host", "n": s}})
    lines.append({"t_host_ms": t0 + 1000, "src": "marker", "state": "worn_idle"})
    lines.append({"t_host_ms": t0 + seconds * 600, "src": "marker", "state": "off"})
    lines.append({"t_host_ms": t0 + 2000, "src": "trial", "action": "start", "trial_id": "syn_t1", "attempt": 1,
                  "seat_id": "syn-seat", "label": "S1", "x": 0.0, "y": 0.0, "wearer_id": "W00",
                  "device_state": "worn_idle"})
    lines.append({"t_host_ms": t0 + seconds * 500, "src": "trial", "action": "end", "trial_id": "syn_t1", "attempt": 1})
    body = [lines[0]] + sorted(lines[1:], key=lambda r: r["t_host_ms"])
    with open(path, "w", encoding="utf-8") as fh:
        for r in body:
            fh.write(json.dumps(r) + "\n")
    return path


def write_synthetic(out_root: str | Path, n_sessions: int = 6, seconds: int = 300, seed: int = 1) -> list[Path]:
    """<out_root>/SYN-001-synthetic/live/<stem>.jsonl. 마지막 세션은 안경 없음(비귀속)."""
    out = []
    for i in range(n_sessions):
        stem = f"2099010{i % 9 + 1}T0000{i:02d}Z"
        out.append(write_session(Path(out_root) / SYN_EXP / "live" / f"{stem}.jsonl", seed * 1000 + i, seconds,
                                 glasses=(i != n_sessions - 1)))
    return out
