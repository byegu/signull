"""경보(k-of-n)·트랙 수명 관리(I2). 근거: 01 문서 §4.3, §4.6, §4.9, §5, 00-decisions.

규칙
- 키 = (room_session_id, src_key). 키마다 `bledetect.alert.AlertTracker`(공통 경보 규칙, 복제 금지) 하나.
- 생성: 키의 경보가 처음 ACTIVE → `trk-<UUIDv4>` 트랙, revision 1, CREATED.
- 갱신: 같은 키의 결과는 last_obs_ms 를 갱신. 해제 뒤 다시 ACTIVE → 같은 트랙 ALERT_ACTIVE(만료 전까지 병합 간격 제한 없음).
- 해제: AlertTracker 해제(연속 비후보 release_after_n) → ALERT_RELEASED. 결과가 오지 않는 미관측 공백이
  gap_release 를 넘으면 `tick` 이 해제한다(AlertTracker 도 다음 갱신에서 같은 판단을 하므로 상태를 새로 만든다).
- 만료: 마지막 관측 후 ttl(기본 15 분, 잠정) 경과 또는 `end_session` → EXPIRED. 이후 같은 키 = 새 트랙.
  `update` 도 결과 창 끝 − last_obs > ttl 이면 먼저 만료시키므로 `tick` 과 `update` 호출 순서에 결과가 의존하지 않는다.
- 주소(토큰) 변경은 잇지 않는다: 다른 src_key = 다른 트랙(같은 기종 여러 대도 각각 트랙).
- revision: 수명 이벤트(CREATED·ALERT_ACTIVE·ALERT_RELEASED·EXPIRED)와 `bump_revision` 때만 +1, 절대 줄지 않는다.
  수명 이벤트는 SQLite 커밋 뒤에 돌려준다(재시작 후 revision 감소·중복 트랙 방지). last_obs 같은 잦은 갱신은
  `tick`/`flush` 에서 모아 커밋한다.

관측 없는 시간은 음성이 아니다(결과가 없으면 투표하지 않음 — AlertTracker 규칙).
"""
from __future__ import annotations

import dataclasses
import uuid
from pathlib import Path
from typing import Callable, Iterable

from glasspipe.contract import (AlertState, ContractViolation, DetectionResult, PredClass, RoomContext, Track,
                                TrackEvent, TrackEventKind)

from .store import TrackStore

DEFAULT_TTL_MS = 15 * 60 * 1000
"""트랙 TTL 잠정값(근거 없음, 00-decisions). 설정으로 바꾼다."""

Key = tuple[str, str]


def _new_track_id() -> str:
    return "trk-" + str(uuid.uuid4())


def _tracker_state(tr) -> dict:
    return {"votes": list(tr.votes), "active": bool(tr.active), "neg_run": int(tr.neg_run), "last_end": tr.last_end,
            "cur_start": tr.cur_start, "cur_updates": int(tr.cur_updates)}


class TrackManager:
    """트랙 관리자. 엔진 스레드 하나에서 호출한다(스레드 안전 아님, 저장소만 잠금).

    Args:
        alert_params: `bledetect.alert.AlertParams`(탐지기 `alert_params` — 번들 alert.json).
        state_dir: SQLite 상태 폴더(GLASSPIPE_STATE_DIR). None 이면 메모리(재시작 복원 없음).
        ttl_ms: 트랙 만료 시간.
    """

    def __init__(self, alert_params, *, state_dir: Path | None = None, ttl_ms: int = DEFAULT_TTL_MS,
                 id_factory: Callable[[], str] = _new_track_id):
        from bledetect.alert import AlertTracker
        if ttl_ms <= 0:
            raise ContractViolation("ttl_ms 는 양수")
        self._AT = AlertTracker
        self.p = alert_params
        self.ttl_ms = int(ttl_ms)
        self._new_id = id_factory
        self.store = TrackStore(state_dir)
        self._trackers: dict[Key, object] = {}
        self._live: dict[Key, Track] = {}
        self._dirty_tracks: set[Key] = set()
        self._expired_pending: list[Track] = []
        self._pending_deletes: list[Key] = []
        self._counts = {"created": 0, "expired": 0, "released": 0, "reactivated": 0, "restored": 0,
                        "trackers_pruned": 0}
        self._restore()

    # ------------------------------------------------------------ 복원
    def _restore(self) -> None:
        states = self.store.alert_states()
        for t in self.store.live_tracks():
            k = (t.room_session_id, t.src_key)
            self._live[k] = t
            tr = self._AT(self.p)
            st = states.get(k)
            if st:
                tr.votes.extend(st["votes"][-self.p.n:])
                tr.active, tr.neg_run, tr.last_end = bool(st["active"]), int(st["neg_run"]), st["last_end"]
                tr.cur_start, tr.cur_updates = st["cur_start"], int(st["cur_updates"])
            self._trackers[k] = tr
            self._counts["restored"] += 1

    # ------------------------------------------------------------ 조회
    def track_for(self, room_session_id: str, src_key: str) -> Track | None:
        return self._live.get((room_session_id, src_key))

    def live_tracks(self, room_session_id: str | None = None) -> list[Track]:
        return [t for (rs, _), t in self._live.items() if room_session_id is None or rs == room_session_id]

    def stats(self) -> dict:
        """health 용(토큰 없음)."""
        return {"live_tracks": len(self._live), "trackers": len(self._trackers), "ttl_ms": self.ttl_ms,
                "persistent": self.store.path is not None, **self._counts}

    # ------------------------------------------------------------ 갱신
    def update(self, room: RoomContext, result: DetectionResult, *, first_obs_ms: int | None = None,
               last_obs_ms: int | None = None) -> tuple[DetectionResult, list[TrackEvent]]:
        """창 결과 1건 → (alert_state 를 채운 결과, 수명 이벤트). 수명 이벤트가 있으면 커밋 후 반환.

        first_obs_ms: 트랙 생성 시 위치 계산 시작 관측(버퍼 lookback 안 가장 이른 그 송신원 관측). 없으면 창 끝.
        last_obs_ms: 그 송신원의 실제 마지막 관측 t_obs. 없으면 창 끝.
        """
        res, events = self._update(room, result, first_obs_ms, last_obs_ms)
        if events:
            self.flush()
        return res, events

    def update_many(self, room: RoomContext, results: Iterable[DetectionResult],
                    first_obs: dict[str, int] | None = None, last_obs: dict[str, int] | None = None,
                    ) -> tuple[list[DetectionResult], list[TrackEvent]]:
        """한 틱의 결과 묶음(커밋 1회). first_obs/last_obs = src_key → ms."""
        out, evs = [], []
        for r in results:
            rr, e = self._update(room, r, (first_obs or {}).get(r.src_key), (last_obs or {}).get(r.src_key))
            out.append(rr)
            evs.extend(e)
        if evs:
            self.flush()
        return out, evs

    def _update(self, room: RoomContext, r: DetectionResult, first_obs_ms, last_obs_ms):
        if r.room_session_id != room.room_session_id:
            raise ContractViolation("result room_session_id differs from room context")
        k = (r.room_session_id, r.src_key)
        events: list[TrackEvent] = []
        stale = self._live.get(k)
        if stale is not None and int(r.window_end_ms) - stale.last_obs_ms > self.ttl_ms:
            # tick 없이 TTL 을 넘겨 돌아온 토큰: 옛 트랙을 먼저 만료(트래커도 버림) → 이후 경보는 새 트랙
            events.append(self._expire(k, int(r.window_end_ms)))
            self._pending_deletes.append(k)
        tr = self._trackers.get(k)
        if tr is None:
            tr = self._trackers[k] = self._AT(self.p)
        was = tr.active
        now = tr.update(int(r.window_end_ms), r.pred_class.value)
        tr.events.clear()  # 사건 기록은 쓰지 않는다(메모리 상한)
        obs_t = int(last_obs_ms if last_obs_ms is not None else r.window_end_ms)
        t = self._live.get(k)
        hot = now or r.pred_class is PredClass.GLASSES
        if t is None:
            if now:
                t = Track(track_id=self._new_id(), room_session_id=k[0], src_key=k[1], session_id=room.session_id,
                          room_id=room.room_id, created_ms=int(r.window_end_ms),
                          first_obs_ms=int(min(first_obs_ms if first_obs_ms is not None else r.window_end_ms, obs_t)),
                          last_obs_ms=obs_t, alert_state=AlertState.ACTIVE,
                          alert_started_ms=int(tr.cur_start) if tr.cur_start is not None else int(r.window_end_ms),
                          max_raw_score=float(r.raw_score), revision=1)
                self._live[k] = t
                self._counts["created"] += 1
                events.append(TrackEvent(TrackEventKind.CREATED, t, int(r.window_end_ms)))
        else:
            ch = {"last_obs_ms": max(t.last_obs_ms, obs_t)}
            if hot:
                ch["max_raw_score"] = max(t.max_raw_score if t.max_raw_score is not None else float("-inf"),
                                          float(r.raw_score))
            if now and not was:
                ch.update(alert_state=AlertState.ACTIVE, revision=t.revision + 1,
                          alert_started_ms=int(tr.cur_start) if tr.cur_start is not None else int(r.window_end_ms))
                kind = TrackEventKind.ALERT_ACTIVE
                self._counts["reactivated"] += 1
            elif was and not now:
                ch.update(alert_state=AlertState.RELEASED, revision=t.revision + 1)
                kind = TrackEventKind.ALERT_RELEASED
                self._counts["released"] += 1
            else:
                kind = None
            t = dataclasses.replace(t, **ch)
            self._live[k] = t
            if kind is not None:
                events.append(TrackEvent(kind, t, int(r.window_end_ms)))
        if t is not None:
            self._dirty_tracks.add(k)
        if now:
            st = AlertState.ACTIVE
        elif t is not None and t.alert_state is AlertState.RELEASED:
            st = AlertState.RELEASED
        else:
            st = AlertState.NONE
        return dataclasses.replace(r, alert_state=st), events

    # ------------------------------------------------------------ 시간 경과
    def tick(self, now_ms: int, room_session_id: str | None = None) -> list[TrackEvent]:
        """미관측 해제·TTL 만료·유휴 트래커 정리 후 커밋. now_ms = t_obs 기준(엔진 워터마크/창 끝).

        room_session_id 를 주면 그 고사실 키만 본다(고사실마다 워터마크가 다를 때).
        """
        now_ms = int(now_ms)
        events: list[TrackEvent] = []
        deletes: list[Key] = []
        idle_ms = self.p.gap_release_ms + self.p.hop_ms
        for k in list(self._trackers):
            if room_session_id is not None and k[0] != room_session_id:
                continue
            tr = self._trackers[k]
            if tr.last_end is None or now_ms - tr.last_end <= idle_ms:
                continue
            # 공백 > gap_release: AlertTracker 가 다음 갱신에서 닫고 투표를 비우는 것과 같은 상태로 초기화
            t = self._live.get(k)
            if t is None:
                del self._trackers[k]
                self._counts["trackers_pruned"] += 1
                continue
            if tr.active:
                t = dataclasses.replace(t, alert_state=AlertState.RELEASED, revision=t.revision + 1)
                self._live[k] = t
                self._dirty_tracks.add(k)
                self._counts["released"] += 1
                events.append(TrackEvent(TrackEventKind.ALERT_RELEASED, t, now_ms))
            self._trackers[k] = self._AT(self.p)
        for k, t in list(self._live.items()):
            if room_session_id is not None and k[0] != room_session_id:
                continue
            if now_ms - t.last_obs_ms > self.ttl_ms:
                events.append(self._expire(k, now_ms))
                deletes.append(k)
        self.flush(deletes)
        return events

    def end_session(self, room_session_id: str, t_ms: int) -> list[TrackEvent]:
        """세션 STOP/종료: 그 고사실의 트랙을 모두 만료하고 트래커를 버린다."""
        events, deletes = [], []
        for k in [k for k in self._live if k[0] == room_session_id]:
            events.append(self._expire(k, int(t_ms)))
            deletes.append(k)
        for k in [k for k in self._trackers if k[0] == room_session_id]:
            self._trackers.pop(k, None)
            if k not in deletes:
                deletes.append(k)
        self.flush(deletes)
        return events

    def _expire(self, k: Key, t_ms: int) -> TrackEvent:
        old = self._live.pop(k)
        t = dataclasses.replace(old, expired=True, revision=old.revision + 1)
        self._trackers.pop(k, None)
        self._dirty_tracks.discard(k)
        self._expired_pending.append(t)
        self._counts["expired"] += 1
        return TrackEvent(TrackEventKind.EXPIRED, t, t_ms)

    def bump_revision(self, track_id: str) -> Track:
        """사건 내용(위치 등)이 바뀌어 새 revision 으로 보낼 때 I4 가 호출. 커밋 후 새 Track 반환."""
        for k, t in self._live.items():
            if t.track_id == track_id:
                t = dataclasses.replace(t, revision=t.revision + 1)
                self._live[k] = t
                self._dirty_tracks.add(k)
                self.flush()
                return t
        raise KeyError("live track not found")

    # ------------------------------------------------------------ 저장
    def flush(self, deletes: list[Key] | None = None) -> None:
        tracks = [self._live[k] for k in self._dirty_tracks if k in self._live] + self._expired_pending
        ups = {k: _tracker_state(self._trackers[k]) for k in self._dirty_tracks
               if k in self._live and k in self._trackers}
        dels = list(dict.fromkeys(self._pending_deletes + list(deletes or [])))
        self.store.write(tracks, ups, dels)
        self._dirty_tracks.clear()
        self._expired_pending.clear()
        self._pending_deletes.clear()

    def close(self) -> None:
        self.flush()
        self.store.close()
