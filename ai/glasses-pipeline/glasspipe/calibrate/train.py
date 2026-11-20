"""1세션 보정 학습·품질 게이트(S15P31B104-240, docs/glasses-pipeline/08-server-calibration-pipeline.md §4–5).

입력은 보정 세션에 모은 대상(안경) 관측 `CalRow` 와 자리 라벨이 붙은 시행 `Trial` 이다(시각은 모두 관측 시각 t_obs 기준).
학습은 수작업 경로(`tools/build_fpmap.py --source aiglass --settle-s 0`)와 같은 규칙을 따른다.

- 시행 구간: [t0 + settle_s, min(t1, t0 + trial_max_s)) — `aiglass fp_charz_grid4.collect` 의 w0·w1 와 같다.
  `min(t1 − t0, trial_max_s) < min_trial_s` 이면 시행을 뺀다(같은 곳의 'short' 규칙).
- 맵 센서 = 고사실 문맥의 센서 전체(정렬). 맵 센서 집합이 문맥과 다르면 분석기가 맵을 거부하므로(`Fpmap.room_mismatch`)
  대상 관측이 하나도 없는 센서는 게이트에서 실패로 둔다.
- 맵 만들기 = `glasspipe.locate.build.build_doc`(= build_fpmap 과 같은 함수, 학습 계산 `fit_hmm`).

품질 게이트(값은 잠정, 팀 미정 — 문서 §5)
1. 자리마다 '쓸 수 있는 시행'(구간 안 대상 관측 센서 ≥ min_sensors_per_trial) ≥ min_trials_per_seat.
2. 고사실 센서마다 대상 관측 ≥ 1.
3. 시행 하나 빼기(leave-one-trial-out) 검사: 그 시행을 뺀 나머지로 맵을 다시 학습하고, 뺀 시행을 시작부터(cold) 1 s 마다
   서버와 같은 `HmmLocator`(임계·마감 확정·최소 센서)로 판정 → 시작 뒤 `holdout_window_s` 안 첫 확정이 정답인 비율
   ≥ min_holdout_acc. **같은 세션 안 검사라 평가 세션(다른 녹화) 정확도보다 낙관적**이다. 운영 정확도 근거로 쓰지 않는다.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Iterable, Sequence

from glasspipe.contract import ClockSource, DataKind, LocationState, Observation, RoomContext, Track
from glasspipe.contract.types import AlertState
from glasspipe.locate.build import build_doc
from glasspipe.locate.fpmap import parse_fpmap
from glasspipe.locate.locator import HmmLocator, LocatorConfig


class CalibrationError(ValueError):
    """보정 입력·학습 오류(사람이 읽는 이유, 토큰 없음)."""


@dataclass(frozen=True)
class CalParams:
    """학습·게이트 값. 기본값은 S15P31B104-237 수작업 지도(τ30·α1·임계 0.95·settle 0)와 같고 게이트 값은 잠정이다."""

    tau_s: float = 30.0
    alpha: float = 1.0
    lookback_s: float = 120.0
    threshold: float = 0.95
    horizon_s: float = 20.0
    min_sensors: int = 2
    settle_s: float = 0.0
    trial_max_s: float = 30.0
    min_trial_s: float = 20.0
    # ---- 게이트(잠정)
    min_trials_per_seat: int = 3
    min_sensors_per_trial: int = 2
    min_holdout_acc: float = 0.6
    holdout_window_s: float = 15.0
    holdout_step_s: float = 1.0

    def hmm(self) -> dict:
        return {"tau_s": self.tau_s, "alpha": self.alpha, "lookback_s": self.lookback_s, "threshold": self.threshold,
                "horizon_s": self.horizon_s, "min_sensors": self.min_sensors}


@dataclass(frozen=True)
class Trial:
    """자리 라벨 시행 1개. 시각은 관측 시각(t_obs) 기준 epoch ms(라벨 시계 변환은 호출자)."""

    trial_id: str
    seat: str                 # fp_seat_id(맵 행 이름)
    t0_ms: int
    t1_ms: int


@dataclass(frozen=True)
class CalRow:
    """대상(안경) 관측 1건 — 토큰 없이 시각·센서·RSSI 만."""

    t_ms: int
    receiver_id: str
    rssi: float


@dataclass
class TrainResult:
    """학습 결과. `doc` 는 게이트를 통과하지 못해도 만들어질 수 있다(후보로 보관, 활성화는 `passed` 일 때만)."""

    doc: dict | None
    passed: bool
    gates: list[dict] = field(default_factory=list)
    trials: list[dict] = field(default_factory=list)
    holdout: dict | None = None
    error: str | None = None

    def report(self) -> dict:
        d = {"passed": self.passed, "gates": self.gates, "trials": self.trials, "holdout": self.holdout,
             "error": self.error}
        if self.doc is not None:
            d["fpmap_id"] = self.doc["fpmap_id"]
            d["fpmap_sha256"] = self.doc["sha256"]
            d["n_obs_per_seat"] = self.doc["basis"].get("n_obs_per_seat")
            d["empty_cells_filled"] = self.doc["basis"].get("empty_cells_filled")
        return d


def trial_window(tr: Trial, p: CalParams) -> tuple[int, int] | None:
    """학습 구간 [w0, w1) 또는 짧아서 빼면 None."""
    dur = min(tr.t1_ms - tr.t0_ms, int(p.trial_max_s * 1000))
    if dur < p.min_trial_s * 1000 - 1e-9:
        return None
    return tr.t0_ms + int(p.settle_s * 1000), tr.t0_ms + dur


def _slice(rows_sorted: Sequence[CalRow], lo: int, hi: int) -> list[CalRow]:
    import bisect
    ts = [r.t_ms for r in rows_sorted]
    return list(rows_sorted[bisect.bisect_left(ts, lo):bisect.bisect_left(ts, hi)])


def collect_samples(rows: Iterable[CalRow], trials: Sequence[Trial], seats: Sequence[str], sensors: Sequence[str],
                    p: CalParams) -> tuple[list[tuple[int, int, float]], list[dict], dict[str, list[CalRow]]]:
    """(학습 샘플, 시행별 요약, 시행 ID → 구간 관측). 샘플 순서 = 시행(시작 시각) 순, 시행 안 (t, 센서, rssi) 순."""
    ki = {s: i for i, s in enumerate(sensors)}
    si = {s: i for i, s in enumerate(seats)}
    rs = sorted((r for r in rows if r.receiver_id in ki), key=lambda r: (r.t_ms, ki[r.receiver_id], r.rssi))
    samples: list[tuple[int, int, float]] = []
    summary: list[dict] = []
    per_trial: dict[str, list[CalRow]] = {}
    for tr in sorted(trials, key=lambda t: (t.t0_ms, t.trial_id)):
        if tr.seat not in si:
            raise CalibrationError(f"시행 {tr.trial_id} 의 자리 {tr.seat!r} 가 자리 목록에 없습니다")
        w = trial_window(tr, p)
        row = {"trial_id": tr.trial_id, "seat": tr.seat, "duration_s": round((tr.t1_ms - tr.t0_ms) / 1000, 1)}
        if w is None:
            summary.append(row | {"status": "short", "n_obs": 0, "n_sensors": 0})
            continue
        got = _slice(rs, w[0], w[1])
        nsens = len({r.receiver_id for r in got})
        ok = nsens >= p.min_sensors_per_trial
        summary.append(row | {"status": "ok" if ok else "few_sensors", "n_obs": len(got), "n_sensors": nsens})
        per_trial[tr.trial_id] = got
        for r in got:
            samples.append((si[tr.seat], ki[r.receiver_id], float(r.rssi)))
    return samples, summary, per_trial


def _holdout(rows_by_trial: dict[str, list[CalRow]], all_rows_sorted: Sequence[CalRow], trials: Sequence[Trial],
             seats: Sequence[str], sensors: Sequence[str], p: CalParams, base: dict, deadline_s: float | None) -> dict:
    """시행 하나 빼기 검사(모듈 설명 게이트 3). 학습은 뺀 시행을 제외한 구간 관측, 판정 입력은 뺀 시행 시작 뒤 관측."""
    ki = {s: i for i, s in enumerate(sensors)}
    si = {s: i for i, s in enumerate(seats)}
    used = [t for t in trials if t.trial_id in rows_by_trial]
    room = RoomContext(session_id="calibration-holdout", room_id=base["room_id"], sensor_uids=tuple(sensors),
                       layout_version=base["layout_version"], fpmap_id="holdout")
    out_rows, correct, n = [], 0, 0
    for tr in used:
        samples = [(si[t.seat], ki[r.receiver_id], float(r.rssi))
                   for t in used if t.trial_id != tr.trial_id for r in rows_by_trial[t.trial_id]]
        seats_left = {t.seat for t in used if t.trial_id != tr.trial_id}
        if tr.seat not in seats_left:
            out_rows.append({"trial_id": tr.trial_id, "seat": tr.seat, "result": "no_other_trial_for_seat"})
            n += 1
            continue
        doc = build_doc(fpmap_id="holdout", room_id=base["room_id"], layout_version=base["layout_version"],
                        data_status="lab_experiment", seats=list(seats), sensors=list(sensors), samples=samples,
                        seat_map={}, hmm=p.hmm(), basis={"note": "holdout"}, created_at="1970-01-01T00:00:00Z")
        loc = HmmLocator(parse_fpmap(doc), room, LocatorConfig(deadline_confirm_s=deadline_s))
        end = tr.t0_ms + int(p.holdout_window_s * 1000)
        seen = _slice(all_rows_sorted, tr.t0_ms, end)    # 시행 시작 뒤 관측만(cold)
        obs = [Observation(receiver_id=r.receiver_id, src_key="0" * 16, t_host_ms=r.t_ms, t_obs_ms=r.t_ms,
                           t_server_ms=r.t_ms, clock_source=ClockSource.SYNC, gateway_id="calibration",
                           data_kind=DataKind.REPLAY, rssi_dbm=int(round(r.rssi)), session_id=room.session_id,
                           room_id=room.room_id) for r in seen]
        first = obs[0].t_obs_ms if obs else tr.t0_ms
        track = Track(track_id="trk-holdout", room_session_id=room.room_session_id, src_key="0" * 16,
                      session_id=room.session_id, room_id=room.room_id, created_ms=first, first_obs_ms=first,
                      last_obs_ms=first, alert_state=AlertState.ACTIVE)
        res, t_conf = None, None
        step = int(p.holdout_step_s * 1000)
        t = tr.t0_ms + step
        while t <= end:
            r = loc.decide(track, [o for o in obs if o.t_obs_ms < t], t)
            if r.state is LocationState.CONFIRMED:
                res, t_conf = r.seat.fp_seat_id, t
                break
            t += step
        ok = res == tr.seat
        correct += ok
        n += 1
        out_rows.append({"trial_id": tr.trial_id, "seat": tr.seat, "pred": res,
                         "t_confirm_s": round((t_conf - tr.t0_ms) / 1000, 1) if t_conf else None, "correct": ok})
    acc = correct / n if n else 0.0
    return {"method": "leave_one_trial_out_cold", "window_s": p.holdout_window_s, "deadline_s": deadline_s,
            "n": n, "correct": correct, "acc": round(acc, 4), "rows": out_rows,
            "note": "같은 세션 안 검사(낙관적). 평가는 다른 세션으로 따로 한다"}


def train_fpmap(rows: Iterable[CalRow], trials: Sequence[Trial], *, seats: Sequence[str], sensors: Sequence[str],
                seat_map: dict, fpmap_id: str, room_id: str, layout_version: int, params: CalParams | None = None,
                data_status: str = "real", deadline_s: float | None = 7.0, basis: dict | None = None,
                created_at: str | None = None) -> TrainResult:
    """보정 세션 → 맵 문서 + 게이트 결과. 예외 대신 `TrainResult.error` 로 돌려준다(입력 형식 오류만 CalibrationError)."""
    p = params or CalParams()
    seats, sensors = list(seats), sorted(sensors)
    if len(seats) < 2:
        raise CalibrationError("자리가 2개 이상이어야 합니다")
    if not sensors:
        raise CalibrationError("고사실 센서가 없습니다")
    rows = list(rows)
    samples, summary, per_trial = collect_samples(rows, trials, seats, sensors, p)
    gates: list[dict] = []
    ok_trials = {s["trial_id"] for s in summary if s["status"] == "ok"}
    per_seat = {s: sum(1 for t in trials if t.seat == s and t.trial_id in ok_trials) for s in seats}
    bad_seats = {s: n for s, n in per_seat.items() if n < p.min_trials_per_seat}
    gates.append({"name": "trials_per_seat", "passed": not bad_seats, "required": p.min_trials_per_seat,
                  "min_sensors_per_trial": p.min_sensors_per_trial, "per_seat": per_seat,
                  "reason": None if not bad_seats else f"쓸 수 있는 시행이 모자란 자리: {sorted(bad_seats)}"})
    seen_sensors = {sensors[k] for _, k, _ in samples}
    missing = [s for s in sensors if s not in seen_sensors]
    gates.append({"name": "sensor_coverage", "passed": not missing, "missing": missing,
                  "reason": None if not missing else f"대상 관측이 없는 센서: {missing}(맵 센서 집합이 문맥과 달라짐)"})
    if not samples:
        return TrainResult(None, False, gates, summary, None, "학습 구간 안 대상 관측이 없습니다")
    full_basis = dict(basis or {}, source="server_calibration", n_trials=len(trials), n_trials_ok=len(ok_trials),
                      trials_per_seat=per_seat, settle_s=p.settle_s, trial_max_s=p.trial_max_s,
                      min_trial_s=p.min_trial_s,
                      time_base="t_obs(분석기 시계 정렬 시각), 시행 구간은 같은 시각으로 바꾼 라벨")
    used_trials = [t for t in trials if t.trial_id in ok_trials]
    train_samples = [x for t in sorted(used_trials, key=lambda t: (t.t0_ms, t.trial_id))
                     for x in [(seats.index(t.seat), sensors.index(r.receiver_id), float(r.rssi))
                               for r in per_trial[t.trial_id]]]
    if not train_samples:
        return TrainResult(None, False, gates, summary, None, "쓸 수 있는 시행이 없습니다")
    doc = build_doc(fpmap_id=fpmap_id, room_id=room_id, layout_version=layout_version, data_status=data_status,
                    seats=seats, sensors=sensors, samples=train_samples, seat_map=seat_map, hmm=p.hmm(),
                    basis=full_basis, created_at=created_at)
    ki = {s: i for i, s in enumerate(sensors)}
    rs = sorted((r for r in rows if r.receiver_id in ki), key=lambda r: (r.t_ms, ki[r.receiver_id], r.rssi))
    ho = _holdout({k: v for k, v in per_trial.items() if k in ok_trials}, rs, used_trials, seats, sensors, p,
                  {"room_id": room_id, "layout_version": layout_version}, deadline_s)
    gates.append({"name": "holdout", "passed": ho["n"] > 0 and ho["acc"] >= p.min_holdout_acc,
                  "required": p.min_holdout_acc, "acc": ho["acc"], "n": ho["n"],
                  "reason": None if ho["n"] > 0 and ho["acc"] >= p.min_holdout_acc
                  else f"시행 하나 빼기 정확도 {ho['acc']:.2f} < {p.min_holdout_acc}"})
    return TrainResult(doc, all(g["passed"] for g in gates), gates, summary, ho)


def params_dict(p: CalParams) -> dict:
    return {k: (v if not isinstance(v, float) or math.isfinite(v) else None) for k, v in asdict(p).items()}
