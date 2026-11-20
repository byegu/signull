"""엔진 시험용 가짜 구성요소(계약 Protocol 모양). 토큰은 시험용 고정 hex."""
from __future__ import annotations

import bisect
import dataclasses
import threading
import time
import uuid

from glasspipe.contract import (AlertState, ClockSource, DataKind, DetectionResult, IngestStats, LocationResult,
                                LocationState, Observation, PredClass, RoomContext, SeatPosterior, SeatRef, Track,
                                TrackEvent, TrackEventKind)

GLASS = "aaaaaaaaaaaaaaaa"
OTHER = "bbbbbbbbbbbbbbbb"
T0 = 1_790_000_000_000


def obs(src: str, t: int, rx="OBS-B01", room=("101", "27"), rssi=-60) -> Observation:
    return Observation(receiver_id=rx, src_key=src, t_host_ms=t, t_obs_ms=t, t_server_ms=t,
                       clock_source=ClockSource.ENVELOPE, gateway_id="gw-1", data_kind=DataKind.SYNTHETIC,
                       rssi_dbm=rssi, session_id=room[0], room_id=room[1])


class FakeSource:
    """메모리 버퍼 ObservationSource. `feed()` 는 수집 스레드처럼 다른 스레드에서 불러도 된다."""

    def __init__(self, ready=True):
        self._ready = ready
        self._lock = threading.Lock()
        self._obs: dict[str, list[Observation]] = {}
        self.processed: dict[str, int] = {}
        self.started = self.stopped = False
        self.fed = 0

    def feed(self, o: Observation) -> None:
        with self._lock:
            lst = self._obs.setdefault(o.room_session_id, [])
            bisect.insort(lst, o, key=lambda x: x.t_obs_ms)
            self.fed += 1

    def start(self):
        self.started = True

    def stop(self, timeout=None):
        self.stopped = True

    ready = property(lambda self: self._ready)
    not_ready_reason = property(lambda self: None if self._ready else "mqtt_disconnected")

    def rooms(self):
        return list(self._obs)

    def t0_ms(self, rs):
        with self._lock:
            lst = self._obs.get(rs)
            return lst[0].t_obs_ms if lst else None

    def watermark_ms(self, rs):
        with self._lock:
            lst = self._obs.get(rs)
            return max(o.t_host_ms for o in lst) if lst else None

    def drop_room(self, rs):
        with self._lock:
            self._obs.pop(rs, None)
        self.dropped_rooms = getattr(self, "dropped_rooms", []) + [rs]

    def mark_processed(self, rs, end_ms):
        self.processed[rs] = end_ms

    def window(self, rs, start_ms, end_ms):
        with self._lock:
            return [o for o in self._obs.get(rs, []) if start_ms < o.t_obs_ms <= end_ms]

    def source_obs(self, rs, src, since_ms):
        with self._lock:
            return [o for o in self._obs.get(rs, []) if o.src_key == src and o.t_obs_ms > since_ms]

    def stats(self):
        with self._lock:
            n = sum(len(v) for v in self._obs.values())
            last = max((v[-1].t_obs_ms for v in self._obs.values() if v), default=None)
        return IngestStats(connected=self._ready, messages_in=self.fed, items_in=self.fed, obs_accepted=self.fed,
                           dropped=0, parse_errors=0, late_obs=0, queue_depth=0, queue_max=10, buffered_obs=n,
                           sources=0, rooms=len(self._obs), last_obs_ms=last, last_message_server_ms=last)


class FakeDetector:
    """GLASS 토큰은 GLASSES(0.99), 나머지는 OTHER. `delay_s` 로 추론 지연을 흉내낸다."""

    hop_ms = 1000
    keep_ms = 10_000

    def __init__(self, ready=True, delay_s=0.0):
        self._ready = ready
        self.delay_s = delay_s
        self.calls = 0

    ready = property(lambda self: self._ready)
    not_ready_reason = property(lambda self: None if self._ready else "bundle sha256 mismatch")
    bundle_id = property(lambda self: "b-test")

    def describe(self):
        return {"bundle_id": "b-test", "model_id": "lgbm", "model_version": "1", "score_type": "uncalibrated_lgbm_prob"}

    def predict(self, rs, observations, end_ms, t0_ms):
        self.calls += 1
        if self.delay_s:
            time.sleep(self.delay_s)
        srcs = sorted({o.src_key for o in observations if end_ms - self.keep_ms < o.t_obs_ms <= end_ms})
        return [DetectionResult(rs, s, end_ms, 1, 1, PredClass.GLASSES if s == GLASS else PredClass.OTHER,
                                0.99 if s == GLASS else 0.01, "lgbm", "1", "b-test") for s in srcs]


class FakeTracker:
    """TrackManager 모양: GLASSES 첫 결과에서 트랙 생성(k-of-n 생략), revision 은 메모리."""

    def __init__(self):
        self.tracks: dict[tuple[str, str], Track] = {}
        self.ended: list[str] = []

    def update_many(self, room: RoomContext, results, first_obs=None, last_obs=None, run_start=None):
        evs = []
        for r in results:
            k = (r.room_session_id, r.src_key)
            t = self.tracks.get(k)
            lo = (last_obs or {}).get(r.src_key, r.window_end_ms)
            if t is None and r.pred_class is PredClass.GLASSES:
                t = Track("trk-" + uuid.uuid4().hex, k[0], k[1], room.session_id, room.room_id, r.window_end_ms,
                          (first_obs or {}).get(r.src_key, lo), lo, AlertState.ACTIVE, r.window_end_ms, r.raw_score, 1)
                self.tracks[k] = t
                evs.append(TrackEvent(TrackEventKind.CREATED, t, r.window_end_ms))
            elif t is not None:
                self.tracks[k] = dataclasses.replace(t, last_obs_ms=max(t.last_obs_ms, lo))
        return results, evs

    def tick(self, now_ms, rs=None):
        return []

    def end_session(self, rs, t_ms):
        self.ended.append(rs)
        evs = [TrackEvent(TrackEventKind.EXPIRED, dataclasses.replace(t, expired=True), t_ms)
               for k, t in self.tracks.items() if k[0] == rs]
        self.tracks = {k: t for k, t in self.tracks.items() if k[0] != rs}
        return evs

    def bump_revision(self, track_id):
        for k, t in self.tracks.items():
            if t.track_id == track_id:
                t = self.tracks[k] = dataclasses.replace(t, revision=t.revision + 1)
                return t
        raise KeyError(track_id)

    def live_tracks(self, rs=None):
        return [t for k, t in self.tracks.items() if rs is None or k[0] == rs]


class FakeLocator:
    """항상 seat-1 CONFIRMED. 관측이 다른 송신원 것이면 실패시켜 섞임을 잡는다."""

    def __init__(self, room):
        self.room = room
        self.forgotten = []

    ready = property(lambda self: True)
    not_ready_reason = property(lambda self: None)

    def decide(self, track, observations, t_ms):
        assert all(o.src_key == track.src_key for o in observations)
        seat = SeatRef("P1", "seat-1", "1")
        return LocationResult(track.track_id, t_ms, LocationState.CONFIRMED, last_obs_ms=track.last_obs_ms, seat=seat,
                              seat_posterior=(SeatPosterior(seat, 0.9), SeatPosterior(SeatRef("P2", "seat-2", "2"), 0.1)),
                              n_sensors_recent=2, fpmap_id="fp-1", threshold=0.85)

    def forget(self, track_id):
        self.forgotten.append(track_id)


class CaptureSink:
    def __init__(self, ready=True):
        self._ready = ready
        self.events = []
        self.closed = False
        self.lock = threading.Lock()

    ready = property(lambda self: self._ready)
    not_ready_reason = property(lambda self: None if self._ready else "sink_auth_failed_401")

    def submit(self, ev):
        with self.lock:
            self.events.append(ev)

    def stats(self):
        return {"pending": 0, "submitted": len(self.events)}

    def close(self, timeout=None):
        self.closed = True


class StaticCtx:
    def __init__(self, rooms):
        self._rooms = list(rooms)

    def rooms(self):
        return list(self._rooms)

    def resolve(self, observer_id, gateway_id):
        return next((r for r in self._rooms if observer_id in r.sensor_uids), None)

    def status(self):
        return {"source": "test", "rooms": len(self._rooms), "error": None}


ROOM = RoomContext("101", "27", ("OBS-B01", "OBS-B02"), data_kind=DataKind.SYNTHETIC)
