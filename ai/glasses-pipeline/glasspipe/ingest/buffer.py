"""고사실별·송신원별 관측 버퍼(01 문서 §2, §4.4). 수집 스레드가 쓰고 엔진 스레드가 읽으므로 잠금 하나로 보호한다.

- 묶음 키 = (room_session_id, src_key). 다른 고사실 관측은 같은 토큰이어도 섞지 않는다.
- 보관: 그 고사실 최신 t_obs 기준 `buffer_ms`(기본 120 s) 이내. 시간축은 t_obs 이므로 재생 입력에도 같게 동작한다.
- 상한: 고사실별 송신원 수, 송신원별 관측 수, 전체 관측 수. 넘치면 가장 오래 조용한 송신원부터 버리고 센다.
- t0(엔진 시간축 원점) = 그 고사실 첫 관측 t_obs. `drop_room` 전까지 바뀌지 않는다(관측이 모두 만료돼도 유지).
- 역순 도착은 시각 순서대로 끼워 넣는다(HMM 은 매 틱 lookback 을 다시 계산하므로 순서대로 넣은 것과 같은 결과).
"""
from __future__ import annotations

import bisect
import threading
from dataclasses import dataclass, field

from ..contract.types import Observation


@dataclass
class _Source:
    times: list = field(default_factory=list)
    obs: list = field(default_factory=list)
    last_obs_ms: int = 0


@dataclass
class _Room:
    t0_ms: int
    max_host_ms: int
    max_obs_ms: int
    processed_until_ms: int | None = None
    sources: dict = field(default_factory=dict)  # src_key → _Source


class ObservationStore:
    """스레드 안전 관측 버퍼. `add` 의 반환값으로 늦음·버림을 알려 수집부가 센다."""

    def __init__(self, buffer_ms: int, lateness_ms: int, max_sources_per_room: int, max_obs_per_source: int,
                 max_total_obs: int):
        self.buffer_ms = buffer_ms
        self.lateness_ms = lateness_ms
        self.max_sources_per_room = max_sources_per_room
        self.max_obs_per_source = max_obs_per_source
        self.max_total_obs = max_total_obs
        self._rooms: dict[str, _Room] = {}
        self._total = 0
        self._lock = threading.RLock()
        self.evicted_obs = 0

    # ------------------------------------------------------------ 쓰기(수집 스레드)

    def add(self, o: Observation) -> tuple[bool, int]:
        """관측 1건 추가 → (늦은 관측인가, 상한 때문에 버린 관측 수). o.room_session_id 는 반드시 있어야 한다."""
        rsid = o.room_session_id
        if rsid is None:
            raise ValueError("라우팅되지 않은 관측")
        evicted = 0
        with self._lock:
            room = self._rooms.get(rsid)
            if room is None:
                room = self._rooms[rsid] = _Room(o.t_obs_ms, o.t_host_ms, o.t_obs_ms)
            late = room.processed_until_ms is not None and o.t_obs_ms <= room.processed_until_ms
            room.max_host_ms = max(room.max_host_ms, o.t_host_ms)
            room.max_obs_ms = max(room.max_obs_ms, o.t_obs_ms)
            src = room.sources.get(o.src_key)
            if src is None:
                if len(room.sources) >= self.max_sources_per_room:
                    self._prune_room(room)
                    if len(room.sources) >= self.max_sources_per_room:
                        evicted += self._evict_quietest(room)
                src = room.sources[o.src_key] = _Source()
            if not src.times or o.t_obs_ms >= src.times[-1]:
                src.times.append(o.t_obs_ms)
                src.obs.append(o)
            else:
                i = bisect.bisect_right(src.times, o.t_obs_ms)
                src.times.insert(i, o.t_obs_ms)
                src.obs.insert(i, o)
            src.last_obs_ms = max(src.last_obs_ms, o.t_obs_ms)
            self._total += 1
            if len(src.times) > self.max_obs_per_source:
                k = len(src.times) - self.max_obs_per_source
                del src.times[:k], src.obs[:k]
                self._total -= k
                evicted += k
            while self._total > self.max_total_obs:
                n = self._evict_global()
                if n == 0:
                    break
                evicted += n
            self.evicted_obs += evicted
        return late, evicted

    def prune(self) -> int:
        """모든 고사실에서 보관 기간이 지난 관측을 버린다 → 버린 수."""
        with self._lock:
            return sum(self._prune_room(r) for r in self._rooms.values())

    def _prune_room(self, room: _Room) -> int:
        lo = room.max_obs_ms - self.buffer_ms
        n = 0
        for key in list(room.sources):
            s = room.sources[key]
            k = bisect.bisect_right(s.times, lo)
            if k:
                del s.times[:k], s.obs[:k]
                n += k
            if not s.times:
                del room.sources[key]
        self._total -= n
        return n

    def _evict_quietest(self, room: _Room) -> int:
        return self._evict_key(room, min(room.sources, key=lambda k: room.sources[k].last_obs_ms))

    def _evict_global(self) -> int:
        best = None
        for room in self._rooms.values():
            for key, s in room.sources.items():
                if best is None or s.last_obs_ms < best[2]:
                    best = (room, key, s.last_obs_ms)
        if best is None:
            return 0
        return self._evict_key(best[0], best[1])

    def _evict_key(self, room: _Room, key: str) -> int:
        n = len(room.sources.pop(key).times)
        self._total -= n
        return n

    def drop_room(self, room_session_id: str) -> None:
        """세션 종료 등으로 고사실 상태 전체를 버린다(다음 관측이 오면 새 t0)."""
        with self._lock:
            room = self._rooms.pop(room_session_id, None)
            if room:
                self._total -= sum(len(s.times) for s in room.sources.values())

    # ------------------------------------------------------------ 읽기(엔진 스레드)

    def rooms(self) -> list[str]:
        with self._lock:
            return list(self._rooms)

    def t0_ms(self, room_session_id: str) -> int | None:
        with self._lock:
            r = self._rooms.get(room_session_id)
            return r.t0_ms if r else None

    def watermark_ms(self, room_session_id: str) -> int | None:
        with self._lock:
            r = self._rooms.get(room_session_id)
            return r.max_host_ms - self.lateness_ms if r else None

    def mark_processed(self, room_session_id: str, end_ms: int) -> None:
        with self._lock:
            r = self._rooms.get(room_session_id)
            if r and (r.processed_until_ms is None or end_ms > r.processed_until_ms):
                r.processed_until_ms = end_ms

    def window(self, room_session_id: str, start_ms: int, end_ms: int) -> list[Observation]:
        with self._lock:
            r = self._rooms.get(room_session_id)
            if r is None:
                return []
            out: list[Observation] = []
            for s in r.sources.values():
                a = bisect.bisect_right(s.times, start_ms)
                b = bisect.bisect_right(s.times, end_ms)
                out.extend(s.obs[a:b])
        out.sort(key=lambda o: o.t_obs_ms)
        return out

    def source_obs(self, room_session_id: str, src_key: str, since_ms: int) -> list[Observation]:
        with self._lock:
            r = self._rooms.get(room_session_id)
            s = r.sources.get(src_key) if r else None
            if s is None:
                return []
            return s.obs[bisect.bisect_right(s.times, since_ms):]

    def counts(self) -> tuple[int, int, int]:
        """(전체 관측 수, 송신원 수, 고사실 수)."""
        with self._lock:
            return self._total, sum(len(r.sources) for r in self._rooms.values()), len(self._rooms)
