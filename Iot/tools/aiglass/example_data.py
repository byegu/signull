"""합성(예시) 데이터 생성기 — 계산 흐름 시연 전용.

여기서 만든 값은 실제 기기·실제 측정과 무관하다. 기기 레이블(EXAMPLE-*), Company ID
(0xFFFF: Bluetooth SIG가 테스트용으로 예약한 값), 서비스 UUID, OUI 문자열은 모두 가짜다.
생성 파라미터는 설정 파일의 synthetic_generator 에 있고, seed 가 같으면 결과가 같다.
"""

from __future__ import annotations

import math
import random
import sys

from .common import SYNTHETIC_BANNER, is_synthetic, rel, resolve, write_csv
from .schema import OBSERVATION_COLUMNS, TRIAL_COLUMNS


def _rssi(rng, gen: dict, distance_m: float, obstruction: str) -> float:
    pl = gen["path_loss"]
    loss = pl["obstruction_loss_db"].get(obstruction, 0.0)
    return pl["rssi_at_1m_dbm"] - 10 * pl["exponent"] * math.log10(max(distance_m, 0.1)) - loss + rng.gauss(0, pl["noise_db"])


def _emit(rng, gen, trial_id, observer, profile, start, end, distance, obstruction, token):
    """[start, end) 동안 포아송 과정으로 관측값을 만든다. 수신 감도 미만은 버린다."""
    rows = []
    rate = profile["rate_hz"]
    if rate <= 0 or end <= start:
        return rows
    t = start + rng.expovariate(rate)
    while t < end:
        rssi = _rssi(rng, gen, distance, obstruction)
        if rssi >= gen["path_loss"]["sensitivity_dbm"]:
            row = {
                "trial_id": trial_id, "t_rel_s": round(t, 3), "observer_id": observer["id"],
                "modality": observer["modality"], "device_token": token, "rssi_dbm": round(rssi, 1),
                **profile.get("features", {}),
            }
            if observer["modality"] == "ble":
                row["channel"] = rng.choice((37, 38, 39))
            else:
                row["channel"] = rng.choice((1, 6, 11))
            rows.append(row)
        t += rng.expovariate(rate)
    return rows


def generate(cfg: dict) -> None:
    if not is_synthetic(cfg):
        sys.exit("data_status 가 synthetic_example 인 설정에서만 예시 데이터를 생성합니다.")
    gen = cfg["synthetic_generator"]
    rng = random.Random(gen["seed"])
    observers = cfg["observers"]
    obs_rows, trial_rows = [], []

    def tok() -> str:
        return f"{rng.getrandbits(64):016x}"  # 합성 토큰(실제 주소에서 유도하지 않음)

    for c in cfg["conditions"]:
        for rep in range(1, c["repetitions"] + 1):
            tid = f"{c['condition_id']}-R{rep:02d}"
            dur = c["duration_s"]
            event = gen["event_time_s"] if c["sample_type"] == "positive" else None
            trial_rows.append({"trial_id": tid, "condition_id": c["condition_id"], "repetition": rep,
                               "event_time_s": event, "collected_on": "",
                               "notes": "SYNTHETIC EXAMPLE — 실제 측정 아님"})
            dist = c.get("distance_m") or gen["background_distance_m"]
            obstruction = c.get("obstruction", "none")
            # 대상 기기 (양성 시행)
            if c["sample_type"] == "positive":
                prof = gen["profiles"][c["target_label"]]
                for o in observers:
                    p = prof.get(o["modality"])
                    if p:
                        p = {**p, "rate_hz": p["rate_hz"][c["device_state"]]}
                        obs_rows += _emit(rng, gen, tid, o, p, event, dur, dist, obstruction, tok())
            # 대조 시행: 기준 비콘
            if c["sample_type"] == "control":
                for o in observers:
                    p = gen["control_beacon"].get(o["modality"])
                    if p:
                        obs_rows += _emit(rng, gen, tid, o, p, 0, dur, 1.0, "none", tok())
            # 주변 기기(모든 시행): 무선 환경에 따라 개수 결정
            for _ in range(gen["background_devices"][c.get("rf_environment", "quiet")]):
                bg = rng.choice(gen["background_profiles"])
                o = next((o for o in observers if o["modality"] == bg["modality"]), None)
                if o:
                    obs_rows += _emit(rng, gen, tid, o, bg, 0, dur, rng.uniform(1, 10), "none", tok())
            # 혼동 유발 기기(hard negative): 일부 특징을 대상 기기와 공유
            if c.get("distractor"):
                d = gen["distractors"][c["distractor"]]
                o = next(o for o in observers if o["modality"] == d["modality"])
                obs_rows += _emit(rng, gen, tid, o, d, 0, dur, dist, obstruction, tok())

    obs_rows.sort(key=lambda r: (r["trial_id"], r["t_rel_s"]))
    obs_path = resolve(cfg["inputs"]["observations"])
    trials_path = resolve(cfg["inputs"]["trials"])
    write_csv(obs_path, obs_rows, list(OBSERVATION_COLUMNS))
    write_csv(trials_path, trial_rows, list(TRIAL_COLUMNS))
    print(SYNTHETIC_BANNER)
    print(f"예시 데이터 생성(seed={gen['seed']}): {rel(obs_path)} {len(obs_rows)}행, {rel(trials_path)} {len(trial_rows)}행")
