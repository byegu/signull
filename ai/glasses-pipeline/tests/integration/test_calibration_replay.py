"""실측 보정 녹화 재생 → 서버 1세션 보정 끝에서 끝(S15P31B104-240).

2026-11-20 새 장소 보정 세션 `EXP-020-wknn-map/live/20261120T042213Z.jsonl`(자리 4 × 5시행, 수신기 4대)을
MQTT 묶음(REPLAY)으로 분석기 엔진에 넣고(실제 수집부·시계 정렬), 녹화의 시행 줄(노트북 시각 = 관측 시각 기준)을 라벨 입력으로
보낸 뒤 학습·게이트·활성까지 돌린다. 만든 지도를 같은 녹화의 수작업 지도(`tools/build_fpmap.py --settle-s 0 τ30·α1·0.95`,
`~/aiglass/results/EXP-020-wknn-map/one_session/site/maps/site-grid4-20261120-1s-042213.json`)와 비교한다.

- 녹화가 없으면 skip(통과로 세지 않음). 토큰 원문은 메모리에서만 다룬다.
- 시각 기준 차이: 수작업은 aiglass 정렬(sync 시프트), 분석기는 glasspipe 시계 정렬 — 시행 경계 근처 관측 몇 개가 달라질 수 있어
  허용 오차(평균 1 dB, 표준편차 0.5 dB, 관측 수 5 %)로 비교한다.
- 같은 세션 안 검사(시행 하나 빼기)는 낙관적이다. 정확도 목표(다른 세션 평가)는 이 시험이 보이지 않는다.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from fixtures import replay_raw

STEM = "20261120T042213Z"
RAW = replay_raw.RAW_ROOT / "EXP-020-wknn-map" / "live" / f"{STEM}.jsonl"
REF = Path(os.environ.get("GLASSPIPE_CALIB_REF_MAP", str(
    Path.home() / "aiglass/results/EXP-020-wknn-map/one_session/site/maps/site-grid4-20261120-1s-042213.json")))
TOKEN = "calib-replay-token-0123456789"
SENSORS = ["OBS-B01", "OBS-B02", "OBS-B04", "OBS-B05"]

pytestmark = pytest.mark.skipif(not RAW.is_file(), reason=f"실측 녹화 없음: {RAW}")


class _NoDetector:
    """탐지는 이 시험 범위 밖(보정 기록은 탐지 준비와 무관하게 돈다)."""

    ready = False
    not_ready_reason = "test_no_detector"
    hop_ms, keep_ms = 1000, 10_000

    def describe(self):
        return {}

    def predict(self, *a):
        raise AssertionError("부르지 않는다")


def _trials(lines):
    """녹화 trial 줄 → [{trialId, seat, t0Ms, t1Ms}] (시작·끝이 있는 것, 같은 trial_id 는 늦은 시도)."""
    start, out = {}, {}
    for d in lines:
        key = (d.get("trial_id"), d.get("attempt"))
        if d.get("action") == "start":
            start[key] = d
        elif d.get("action") == "end" and key in start:
            s = start.pop(key)
            out[d["trial_id"]] = {"trialId": d["trial_id"], "seat": s["label"], "t0Ms": s["t_host_ms"],
                                  "t1Ms": d["t_host_ms"]}
    return sorted(out.values(), key=lambda x: x["t0Ms"])


def test_replay_calibration_session_matches_manual_map(tmp_path):
    from inproc import Rig, room

    rig = Rig(tmp_path, None, [room(session="cal", room_id="site-20261120", sensors=SENSORS, gateways=("GW-REPLAY",),
                                    fpmap_id=None, layout_version=1, data_kind="REPLAY")],
              detector=_NoDetector(), cfg_over={"calib_enabled": True, "calib_token": TOKEN},
              topic_env="local")
    eng = rig.engine
    auth = f"Bearer {TOKEN}"
    try:
        code, s = eng.calibration_request("POST", "/calibration/sessions",
                                          {"sessionId": "cal", "roomId": "site-20261120"}, auth)
        assert code == 201, s
        cid = s["calib_id"]
        trial_lines = []
        topic = "signull/local/v1/gw/GW-REPLAY/up"
        batch = []
        cur = None
        for t_end, p in replay_raw.iter_batches(RAW, "GW-REPLAY"):
            trial_lines += [d for d in p["items"] if d.get("src") == "trial"]
            sec = t_end // 1000
            if cur is not None and sec != cur:
                rig.step([(topic, x) for x in batch])
                batch = []
            cur = sec
            batch.append(p)
        if batch:
            rig.step([(topic, x) for x in batch])
        trials = _trials(trial_lines)
        assert len(trials) == 20
        code, r = eng.calibration_request("POST", f"/calibration/sessions/{cid}/trials",
                                          {"clock": "obs", "trials": trials}, auth)
        assert code == 200 and r["added"] == 20, r
        code, r = eng.calibration_request("POST", f"/calibration/sessions/{cid}/finish", {}, auth)
        assert code == 202, r
        for _ in range(400):
            eng.tick()
            eng.calib.wait_idle(0.05)
            s = eng.calibration_request("GET", f"/calibration/sessions/{cid}", {}, auth)[1]
            if s["state"] in ("ACTIVE", "CANDIDATE", "REJECTED", "FAILED"):
                break
        res = s["result"] or {}
        summary = {"state": s["state"], "error": s.get("error"), "rows": s["rows"],
                   "target_sources": s["target_sources"], "clock_offset_ms": s["clock_offset_ms"],
                   "gates": [{k: g.get(k) for k in ("name", "passed", "reason", "acc", "per_seat")}
                             for g in res.get("gates", [])],
                   "holdout": {k: (res.get("holdout") or {}).get(k) for k in ("acc", "n", "correct")},
                   "n_obs_per_seat": res.get("n_obs_per_seat"), "train_s": res.get("train_s")}
        print("\nCALIB_REPLAY", json.dumps(summary, ensure_ascii=False))
        assert s["state"] == "ACTIVE", summary
        fid = s["fpmap_id"]
        doc = json.loads((tmp_path / "state" / "calibration" / "fpmap" / f"{fid}.json").read_text(encoding="utf-8"))
        assert doc["sensors"] == SENSORS and [x["fp_seat_id"] for x in doc["seats"]] == ["P1", "P2", "P3", "P4"]
        assert doc["data_status"] == "lab_experiment"      # REPLAY 관측 → 실측 표시 안 함
        # 재시작 없이 교체
        eng.tick()
        eng._run_control()
        assert eng.status()["rooms"]["fpmap"]["cal/site-20261120"] == fid   # 문맥 맵 교체(탐지기 없음 → 위치 단계는 안 돔)
        if REF.is_file():
            ref = json.loads(REF.read_text(encoding="utf-8"))
            dmu = max(abs(a - b) for ra, rb in zip(doc["mu"], ref["mu"]) for a, b in zip(ra, rb))
            dsg = max(abs(a - b) for a, b in zip(doc["sigma"], ref["sigma"]))
            n_doc, n_ref = doc["basis"]["n_obs_per_seat"], ref["basis"]["n_obs_per_seat"]
            print("CALIB_REF_DIFF", json.dumps({"max_dmu_db": round(dmu, 3), "max_dsigma_db": round(dsg, 3),
                                                "n_obs_per_seat": n_doc, "ref_n_obs_per_seat": n_ref}))
            assert ref["sensors"] == doc["sensors"]
            assert dmu <= 1.0 and dsg <= 0.5
            assert all(abs(a - b) <= max(3, 0.05 * b) for a, b in zip(n_doc, n_ref))
    finally:
        rig.close()
