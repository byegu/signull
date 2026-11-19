"""원 구현(~/aiglass, 읽기 전용) ↔ glasspipe.locate 이식 정합성 점검(정확도 재주장 아님).

비교
1. 맵 μ·σ: 이 저장소 맵 파일 vs 원 구현 `hmm_threshold.HMM().fit`(같은 네 녹화) vs report.json `equivalence_dump`.
2. 사후확률: 녹화마다 첫 t_host_ms + k·1 s 격자 전체에서 `HmmLocator.decide`(Observation 경로) 의 사후확률 vs
   `hmm_threshold.hmm_probs`(W5a 기준) 와 `live_classify.hmm_probs`(W5b 실시간) — 최대 절대 차.
3. 판정: 원 규칙(최근 20 s 센서 < 2 → 보류, 최고 사후 ≥ 임계 → 자리, 아니면 보류) vs 새 상태.
   새 구현의 연결 추정(관측 공백 > gap_release_s)은 원 구현에 없으므로 따로 센다.
4. report.json 에 저장된 6 시각 확률과의 차.

실행: cd ai/glasses-pipeline && PYTHONDONTWRITEBYTECODE=1 ../ble-detect/.venv/bin/python tests/locate/aiglass_equivalence.py \
        [--aiglass-root ~/aiglass] [--fpmap bundles/fpmap/lab-grid4-20261113.json]
~/aiglass 에는 아무것도 쓰지 않는다(바이트코드 저장 끔).
"""
from __future__ import annotations

import argparse
import bisect
import importlib.util
import json
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import numpy as np  # noqa: E402

from glasspipe.contract import (AlertState, ClockSource, DataKind, LocationState, Observation, RoomContext,  # noqa: E402
                                Track)
from glasspipe.locate import HmmLocator, LocatorConfig, load_fpmap  # noqa: E402

HT_REL = "results/EXP-020-wknn-map/hmm_threshold"
SRC_KEY = "0" * 16


def _import_ht(root: Path):
    sys.dont_write_bytecode = True
    tools = str(root / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    spec = importlib.util.spec_from_file_location("aiglass_hmm_threshold", root / HT_REL / "hmm_threshold.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    from aiglass import live_classify as L  # type: ignore
    return mod, L


def run(aiglass_root: Path, fpmap_path: Path, gap_release_s: float = 30.0) -> dict:
    t_start = time.time()
    root = Path(aiglass_root).expanduser().resolve()
    HT, L = _import_ht(root)
    rep = json.loads((root / HT_REL / "report.json").read_text(encoding="utf-8"))
    dump = rep["equivalence_dump"]
    fm = load_fpmap(fpmap_path)
    assert list(fm.sensors) == HT.SENSORS and [s.fp_seat_id for s in fm.seats] == HT.SEATS
    cfg, s, obs, live, positions, units, recs, notes = HT.load()
    ref = HT.HMM().fit([u for u in units if u["rec"] in HT.DEV], len(HT.SENSORS))
    h = fm.hmm
    out = {"fpmap_id": fm.fpmap_id, "fpmap_sha256": fm.sha256,
           "params": {"tau_s": h.tau_s, "alpha": h.alpha, "lookback_s": h.lookback_s, "threshold": h.threshold,
                      "horizon_s": h.horizon_s, "min_sensors": h.min_sensors, "gap_release_s": gap_release_s},
           "mu_maxabs_vs_aiglass_fit": float(np.max(np.abs(np.array(fm.mu) - ref.mu))),
           "sigma_maxabs_vs_aiglass_fit": float(np.max(np.abs(np.array(fm.sigma) - ref.sig))),
           "mu_maxabs_vs_report_dump": float(np.max(np.abs(np.array(fm.mu) - np.array(dump["model"]["mu"])))),
           "sigma_maxabs_vs_report_dump": float(np.max(np.abs(np.array(fm.sigma) - np.array(dump["model"]["sig"])))),
           "recordings": {}}
    live_model = {"seats": HT.SEATS, "mu": ref.mu.tolist(), "sig": ref.sig.tolist()}
    room = RoomContext(session_id="eq", room_id=fm.room_id, sensor_uids=fm.sensors, layout_version=fm.layout_version,
                       fpmap_id=fm.fpmap_id)
    tot = {"ticks": 0, "p_maxabs_vs_hmm_threshold": 0.0, "p_maxabs_vs_live_classify": 0.0, "decision_agree": 0,
           "decision_compared": 0, "seat_agree_when_confirmed": 0, "n_confirmed_ref": 0, "excluded_gap_rule": 0}
    for rec, R in recs.items():
        events = R["events"]
        obs_all = [Observation(receiver_id=fm.sensors[k], src_key=SRC_KEY, t_host_ms=int(te), t_obs_ms=int(te),
                               t_server_ms=int(te), clock_source=ClockSource.SYNC, gateway_id="eq",
                               data_kind=DataKind.REPLAY, rssi_dbm=r, session_id="eq", room_id=fm.room_id)
                   for te, k, r in events]
        ts = [o.t_obs_ms for o in obs_all]
        loc = HmmLocator.load(fpmap_path, room,
                              config=LocatorConfig(gap_release_s=gap_release_s, deadline_confirm_s=None))
        assert loc.ready, loc.not_ready_reason
        trk = Track(track_id="trk-eq-" + rec, room_session_id=room.room_session_id, src_key=SRC_KEY, session_id="eq",
                    room_id=fm.room_id, created_ms=ts[0], first_obs_ms=ts[0], last_obs_ms=ts[-1],
                    alert_state=AlertState.ACTIVE)
        g0 = R["grid0"]
        t, t_end = g0 + HT.TICK_MS, ts[-1] + 45_000
        st = {"ticks": 0, "p_maxabs_vs_hmm_threshold": 0.0, "p_maxabs_vs_live_classify": 0.0, "decision_agree": 0,
              "decision_compared": 0, "seat_agree_when_confirmed": 0, "n_confirmed_ref": 0, "excluded_gap_rule": 0,
              "state_counts": {}}
        while t <= t_end:
            a = bisect.bisect_left(ts, t - int(h.lookback_s * 1000) - 1)
            b = bisect.bisect_right(ts, t)
            res = loc.decide(trk, obs_all[a:b], t)
            p_ref = HT.hmm_probs(ref, events, t, HT.LOOKBACK_S, h.tau_s, h.alpha)
            p_live = L.hmm_probs(live_model, events, t, HT.LOOKBACK_S, h.tau_s, h.alpha)
            st["ticks"] += 1
            st["state_counts"][res.state.value] = st["state_counts"].get(res.state.value, 0) + 1
            if res.state is LocationState.PRESUMED_CONNECTED or (res.hold_reason is not None
                                                                 and res.hold_reason.value == "signal_lost_unconfirmed"):
                st["excluded_gap_rule"] += 1
            else:
                p = np.array([sp.p for sp in res.seat_posterior])
                st["p_maxabs_vs_hmm_threshold"] = max(st["p_maxabs_vs_hmm_threshold"], float(np.max(np.abs(p - p_ref))))
                st["p_maxabs_vs_live_classify"] = max(st["p_maxabs_vs_live_classify"],
                                                      float(np.max(np.abs(p - np.array(p_live)))))
                hold = HT.n_sensors_recent(R["stimes"], t) < HT.MIN_SENSORS
                i = int(np.argmax(p_ref))
                ref_conf = (not hold) and float(p_ref[i]) >= h.threshold
                ours_conf = res.state is LocationState.CONFIRMED
                ref_reason = None if ref_conf else ("few_sensors" if hold else "below_threshold")
                ours_reason = None if ours_conf else res.hold_reason.value
                st["decision_compared"] += 1
                st["decision_agree"] += int(ref_conf == ours_conf and ref_reason == ours_reason
                                            and res.n_sensors_recent == HT.n_sensors_recent(R["stimes"], t))
                if ref_conf:
                    st["n_confirmed_ref"] += 1
                    st["seat_agree_when_confirmed"] += int(ours_conf and res.seat.fp_seat_id == HT.SEATS[i])
            t += HT.TICK_MS
        out["recordings"][rec] = st
        for k in tot:
            tot[k] = max(tot[k], st[k]) if k.startswith("p_") else tot[k] + st[k]
    out["total"] = tot
    # report.json 저장 시각(081412Z, 같은 최종 모델)
    R = recs[dump["recording"]]
    pts = []
    for d in dump["points"]:
        q = np.array([sp.p for sp in HmmLocator(fm, room).decide(
            Track(track_id="trk-dump", room_session_id=room.room_session_id, src_key=SRC_KEY, session_id="eq",
                  room_id=fm.room_id, created_ms=0, first_obs_ms=0, last_obs_ms=0, alert_state=AlertState.ACTIVE),
            [Observation(receiver_id=fm.sensors[k], src_key=SRC_KEY, t_host_ms=te, t_obs_ms=te, t_server_ms=te,
                         clock_source=ClockSource.SYNC, gateway_id="eq", data_kind=DataKind.REPLAY, rssi_dbm=r)
             for te, k, r in R["events"]], d["t_ms"]).seat_posterior])
        pts.append(float(np.max(np.abs(q - np.array(d["probs"])))))
    out["report_dump_points_maxabs"] = max(pts)
    out["n_report_dump_points"] = len(pts)
    out["elapsed_s"] = round(time.time() - t_start, 1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--aiglass-root", type=Path, default=Path("~/aiglass"))
    ap.add_argument("--fpmap", type=Path, default=_ROOT / "bundles" / "fpmap" / "lab-grid4-20261113.json")
    ap.add_argument("--gap-release-s", type=float, default=30.0)
    a = ap.parse_args(argv)
    print(json.dumps(run(a.aiglass_root, a.fpmap, a.gap_release_s), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
