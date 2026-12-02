"""계약 `Locator` 구현: 맵(fpmap-1) + HMM 필터로 트랙별 자리 판정(01 문서 §4.7).

판정 규칙(판정 시각 t, 트랙 송신원의 lookback 관측)
1. 맵 없음·검증 실패·세션 문맥 불일치·운영 환경의 비실측 맵 → `UNAVAILABLE`(seat·posterior 비움).
2. 쓸 관측 = 그 트랙 `src_key`·고사실 관측 중 맵 센서이고 RSSI 가 있고 `t_obs_ms < t` 인 것.
   마지막 관측 시각 `last_obs_ms` 가 없거나 `t − last_obs_ms > gap_release_s` 이면 광고가 멈춘 것으로 본다:
   - 이 트랙이 한 번 이상 `CONFIRMED` 였으면 `PRESUMED_CONNECTED`(마지막 확정 자리, 그때의 사후확률 유지).
     뜻은 "신호가 끊겨 폰 연결로 **추정**" — 전원 끔·퇴실·전파 차단과 구분할 수 없다.
   - 아니면 `HOLD(signal_lost_unconfirmed)`.
3. 그 밖: 구간 [t − L, t) 관측으로 사후확률 계산(L 보다 오래된 관측은 쓰지 않음).
   최근 horizon 안 관측 센서 수 < min_sensors → `HOLD(few_sensors)`;
   최고 사후 ≥ 임계 → `CONFIRMED`(argmax, 동률이면 맵 seats 앞쪽); 아니면 `HOLD(below_threshold)`.
   HOLD 에도 계산한 사후확률은 담는다(사건 seatCandidates 는 상태로 정해지므로 HOLD 는 []).
4. 마감 확정(`deadline_confirm_s`, 기본 7 s, None 이면 끔, S15P31B104-237): 3 에서 임계 미달이고 센서 조건을 만족하며 트랙 첫 관측
   (`track.first_obs_ms`, 없으면 쓸 관측 중 가장 이른 것) 뒤 `deadline_confirm_s` 초가 지났으면
   - 아직 확정한 적 없는 트랙 → 지금 사후 argmax 를 `CONFIRMED` 로 낸다(사후확률은 지금 값).
   - 이미 확정한 트랙 → 마지막 확정 자리를 `CONFIRMED` 로 유지(사후확률은 그 확정 당시 값).
   근거: 1세션 지도로는 초반 확신이 낮아도 시간이 지나면 argmax 가 대개 맞고, 미확정은 감독관에게 자리를 못 주므로
   마감 시점에 가장 그럴듯한 자리를 확정한다(~/aiglass results/EXP-020-wknn-map/one_session). 확정 정밀도는 임계 확정보다 낮다.
5. 대상 안경 첫 확정 고정(`lock_target_patterns`, S15P31B104-242, S15P31B104-235 고정 규칙을 대상에만): 트랙 관측 중
   `name_pattern_id` 가 이 패턴인 것이 있고(대상 안경) 그 트랙이 한 번 `CONFIRMED` 면, 신호가 이어지는 동안 3·4 대신 그
   자리를 `CONFIRMED` 로 낸다(사후확률은 확정 당시 값, 품질 근거는 현재 값). 고정은 `forget`(트랙 만료)까지 — 대상 안경이
   끊겼다 다시 나타나면 트랙 관리자가 새 트랙을 만들어 자리를 새로 정한다. 비대상 송신원은 1~4 그대로.

1~3 의 판정·확률은 원 구현(live_classify.Classifier.tick + decide_hmm, 지연 보류 W3 제외)과 같다.
2(연결 추정)는 원 구현에 없는 01 문서 규칙이다. `clock_unaligned` 사유는 판정 규칙이 정해지지 않아 내지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

from glasspipe.contract import (FpmapValidationError, HoldReason, LocationResult, LocationState, Observation,
                                RoomContext, SeatPosterior, Track)

from .fpmap import Fpmap, load_fpmap
from .hmm import seat_posterior


@dataclass(frozen=True)
class LocatorConfig:
    """판정 설정(맵 밖 값). 시간은 초.

    - `gap_release_s`: 마지막 관측 뒤 이 시간을 넘게 끊기면 광고 멈춤으로 본다(01 §4.7·AlertTracker gap 30 s, 잠정).
    - `min_sensors`: None 이면 맵 값. 최소 센서 수는 팀 미정이라 설정으로 바꿀 수 있게 둔다.
    - `env`: "prod" 이면 `data_status != real` 맵을 거부(UNAVAILABLE).
    - `deadline_confirm_s`: 기본 7 s(1세션 지도·벽시계 15 s 연구실 근거, S15P31B104-237), None 이면 끔. 트랙 첫 관측 뒤 이 시간까지
      임계 미달이면 argmax 로 확정(모듈 설명 4).
    """

    gap_release_s: float = 30.0
    min_sensors: int | None = None
    env: str | None = None
    deadline_confirm_s: float | None = 7.0
    lock_target_patterns: tuple = ()

    def __post_init__(self):
        if not (self.gap_release_s > 0):
            raise ValueError("gap_release_s 는 양수")
        if self.min_sensors is not None and (isinstance(self.min_sensors, bool) or self.min_sensors < 1):
            raise ValueError("min_sensors 는 1 이상")
        if self.deadline_confirm_s is not None and not (self.deadline_confirm_s > 0):
            raise ValueError("deadline_confirm_s 는 양수 또는 None")


@dataclass
class _TrackState:
    seat_idx: int
    posterior: tuple[SeatPosterior, ...]
    confirmed_ms: int


class HmmLocator:
    """고사실 1개용 자리 추정기. 트랙별 마지막 확정 자리를 메모리에 보관한다(`forget` 으로 버림).

    `load` 는 검증 실패를 예외로 올리지 않고 `ready=False`·`not_ready_reason` 으로 남긴다(`load_error` 에 원 예외).
    스레드 안전하지 않다 — 고사실 엔진 하나가 한 스레드에서 부른다.
    """

    def __init__(self, fpmap: Fpmap | None, room: RoomContext, config: LocatorConfig | None = None,
                 not_ready_reason: str | None = None, load_error: Exception | None = None):
        self.room = room
        self.config = config or LocatorConfig()
        self.fpmap = fpmap
        self.load_error = load_error
        reason = not_ready_reason
        if reason is None and fpmap is None:
            reason = "위치 맵 미설정"
        if reason is None:
            reason = fpmap.room_mismatch(room)
        if reason is None and self.config.env == "prod" and fpmap.data_status != "real":
            reason = f"운영 환경에서 실측이 아닌 맵(data_status={fpmap.data_status}) 거부"
        if reason is None and self.config.min_sensors is not None and self.config.min_sensors > len(fpmap.sensors):
            reason = "min_sensors 설정이 맵 센서 수보다 큼"
        self._reason = reason
        self._states: dict[str, _TrackState] = {}
        if fpmap is not None:
            self._mu = np.asarray(fpmap.mu, dtype=float)
            self._sigma = np.asarray(fpmap.sigma, dtype=float)
            self._kidx = fpmap.sensor_index()
            self._min_sensors = self.config.min_sensors or fpmap.hmm.min_sensors

    # ------------------------------------------------------------ 로딩·상태

    @classmethod
    def load(cls, fpmap_path: Path | None, room: RoomContext, *, expected_sha256: str | None = None,
             config: LocatorConfig | None = None) -> "HmmLocator":
        """맵 파일 로드·검증·세션 대조. `expected_sha256` = 맵 파일 바이트 sha256(배포 설정 고정값)."""
        if fpmap_path is None:
            return cls(None, room, config)
        try:
            fm = load_fpmap(Path(fpmap_path), expected_sha256)
        except FpmapValidationError as e:
            return cls(None, room, config, not_ready_reason=f"맵 검증 실패: {e}", load_error=e)
        return cls(fm, room, config)

    @property
    def ready(self) -> bool:
        return self._reason is None

    @property
    def not_ready_reason(self) -> str | None:
        return self._reason

    @property
    def fpmap_id(self) -> str | None:
        return self.fpmap.fpmap_id if self.fpmap is not None else None

    def describe(self) -> dict:
        """health·로그용 요약(토큰·관측 내용 없음)."""
        fm = self.fpmap
        return {"ready": self.ready, "not_ready_reason": self._reason, "room_session_id": self.room.room_session_id,
                "fpmap_id": self.fpmap_id, "data_status": fm.data_status if fm else None,
                "fpmap_sha256": fm.sha256 if fm else None, "n_seats": fm.n_seats if fm else None,
                "sensors": list(fm.sensors) if fm else None,
                "hmm": vars(fm.hmm) if fm else None, "min_sensors": self._min_sensors if fm else None,
                "gap_release_s": self.config.gap_release_s, "deadline_confirm_s": self.config.deadline_confirm_s,
                "lock_target_patterns": list(self.config.lock_target_patterns),
                "tracks": len(self._states)}

    def forget(self, track_id: str) -> None:
        self._states.pop(track_id, None)

    # ------------------------------------------------------------ 판정

    def _posterior_tuple(self, q: np.ndarray) -> tuple[SeatPosterior, ...]:
        return tuple(SeatPosterior(seat=s, p=min(1.0, max(0.0, float(x)))) for s, x in zip(self.fpmap.seats, q))

    def decide(self, track: Track, observations: Sequence[Observation], t_decision_ms: int) -> LocationResult:
        t = int(t_decision_ms)
        rel = [o for o in observations
               if o.src_key == track.src_key
               and (o.room_session_id is None or o.room_session_id == track.room_session_id)
               and o.t_obs_ms < t and o.rssi_dbm is not None
               and (self.fpmap is None or o.receiver_id in self._kidx)]
        last = max(rel, key=lambda o: o.t_obs_ms) if rel else None
        last_obs_ms = last.t_obs_ms if last is not None else (
            track.last_obs_ms if track.last_obs_ms is not None and track.last_obs_ms < t else None)
        clock = last.clock_source if last is not None else None
        if not self.ready:
            return LocationResult(track_id=track.track_id, t_decision_ms=t, state=LocationState.UNAVAILABLE,
                                  last_obs_ms=last_obs_ms, clock_source=clock, fpmap_id=self.fpmap_id)

        fm, h = self.fpmap, self.fpmap.hmm
        lo = t - h.lookback_s * 1000.0
        hz = t - h.horizon_s * 1000.0
        events = sorted((o.t_obs_ms, self._kidx[o.receiver_id], float(o.rssi_dbm)) for o in rel if o.t_obs_ms >= lo)
        n_sens = len({k for te, k, _ in events if te >= hz})
        q = seat_posterior(self._mu, self._sigma, events, t, h.lookback_s, h.tau_s, h.alpha)
        post = self._posterior_tuple(q)
        common = dict(track_id=track.track_id, t_decision_ms=t, last_obs_ms=last_obs_ms, n_sensors_recent=n_sens,
                      n_events_window=len(events), clock_source=clock, fpmap_id=fm.fpmap_id, threshold=h.threshold)

        st = self._states.get(track.track_id)
        if last_obs_ms is None or t - last_obs_ms > self.config.gap_release_s * 1000.0:
            if st is not None:
                return LocationResult(state=LocationState.PRESUMED_CONNECTED, seat=fm.seats[st.seat_idx],
                                      seat_posterior=st.posterior, **common)
            return LocationResult(state=LocationState.HOLD, hold_reason=HoldReason.SIGNAL_LOST_UNCONFIRMED,
                                  seat_posterior=post, **common)
        if st is not None and self.config.lock_target_patterns and any(
                o.name_pattern_id in self.config.lock_target_patterns for o in rel):
            # 대상 안경: 첫 확정 자리를 이 트랙 동안 고정(자리 바뀜·반복 알림 방지)
            return LocationResult(state=LocationState.CONFIRMED, seat=fm.seats[st.seat_idx],
                                  seat_posterior=st.posterior, **common)
        if n_sens < self._min_sensors:
            return LocationResult(state=LocationState.HOLD, hold_reason=HoldReason.FEW_SENSORS, seat_posterior=post,
                                  **common)
        i = int(np.argmax(q))
        if float(q[i]) >= h.threshold:
            self._states[track.track_id] = _TrackState(seat_idx=i, posterior=post, confirmed_ms=t)
            return LocationResult(state=LocationState.CONFIRMED, seat=fm.seats[i], seat_posterior=post, **common)
        dl = self.config.deadline_confirm_s
        if dl is not None:
            first = track.first_obs_ms if track.first_obs_ms is not None else min(o.t_obs_ms for o in rel)
            if t - first >= dl * 1000.0:
                if st is not None:
                    return LocationResult(state=LocationState.CONFIRMED, seat=fm.seats[st.seat_idx],
                                          seat_posterior=st.posterior, **common)
                self._states[track.track_id] = _TrackState(seat_idx=i, posterior=post, confirmed_ms=t)
                return LocationResult(state=LocationState.CONFIRMED, seat=fm.seats[i], seat_posterior=post, **common)
        return LocationResult(state=LocationState.HOLD, hold_reason=HoldReason.BELOW_THRESHOLD, seat_posterior=post,
                              **common)
