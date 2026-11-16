"""트랙 관리자 시험(I2): k-of-n 경계, 다중 송신원 분리, 해제·재활성, 미관측 해제, TTL 만료, 재시작 복원, revision 단조."""
from __future__ import annotations

import pytest
from bledetect.alert import AlertParams

from glasspipe.contract import AlertState, DetectionResult, PredClass, RoomContext, TrackEventKind
from glasspipe.track import TrackManager

G, O, A = PredClass.GLASSES, PredClass.OTHER, PredClass.ABSTAIN
ROOM = RoomContext("S1", "R1", ("OBS-B01",))
ROOM2 = RoomContext("S1", "R2", ("OBS-B05",))
T0 = 1_790_000_000_000
KA, KB = "a1b2c3d4e5f60718", "0f1e2d3c4b5a6978"
P = AlertParams()  # k3 n5 release5 gap30s hop1s


def res(src, sec, cls, room=ROOM, score=None):
    return DetectionResult(room_session_id=room.room_session_id, src_key=src, window_end_ms=T0 + sec * 1000,
                           n_obs=5, n_receivers=2, pred_class=cls,
                           raw_score=score if score is not None else (0.999 if cls is G else 0.1),
                           model_id="lgbm", model_version="0.1.0", bundle_id="t")


def feed(m, src, seq, start=0, room=ROOM):
    evs, out = [], []
    for i, c in enumerate(seq):
        r, e = m.update(room, res(src, start + i, c, room))
        out.append(r)
        evs.extend(e)
    return out, evs


@pytest.fixture()
def mgr():
    m = TrackManager(P)
    yield m
    m.close()


def test_k_of_n_boundary(mgr):
    _, evs = feed(mgr, KA, [G, O, G, O, O])  # 2/5
    assert evs == [] and mgr.track_for(ROOM.room_session_id, KA) is None
    _, evs = feed(mgr, KA, [G], start=5)      # 최근 5 = O,G,O,O,G → 2/5
    assert evs == []
    out, evs = feed(mgr, KA, [G], start=6)    # G,O,O,G,G → 3/5
    assert [e.kind for e in evs] == [TrackEventKind.CREATED]
    t = evs[0].track
    assert t.track_id.startswith("trk-") and t.revision == 1 and t.alert_state is AlertState.ACTIVE
    assert t.created_ms == T0 + 6000 and t.session_id == "S1" and t.room_id == "R1"
    assert out[0].alert_state is AlertState.ACTIVE


def test_abstain_is_not_candidate(mgr):
    _, evs = feed(mgr, KA, [A, A, A, G, G])   # ABSTAIN 이 후보로 세지면 여기서 경보
    assert evs == []
    _, evs = feed(mgr, KA, [G], start=5)
    assert [e.kind for e in evs] == [TrackEventKind.CREATED]


def test_multiple_sources_and_rooms_separate(mgr):
    _, e1 = feed(mgr, KA, [G, G, G])
    _, e2 = feed(mgr, KB, [G, G, G])                 # 같은 기종 다른 송신원
    _, e3 = feed(mgr, KA, [G, G, G], room=ROOM2)     # 같은 토큰 다른 고사실
    ids = {e1[0].track.track_id, e2[0].track.track_id, e3[0].track.track_id}
    assert len(ids) == 3
    assert len(mgr.live_tracks(ROOM.room_session_id)) == 2 and len(mgr.live_tracks()) == 3
    # 송신원 B 의 해제는 A 에 영향 없음
    feed(mgr, KB, [O] * 5, start=3)
    assert mgr.track_for(ROOM.room_session_id, KA).alert_state is AlertState.ACTIVE
    assert mgr.track_for(ROOM.room_session_id, KB).alert_state is AlertState.RELEASED


def test_release_and_reactivate_same_track(mgr):
    _, evs = feed(mgr, KA, [G, G, G])
    tid = evs[0].track.track_id
    out, evs = feed(mgr, KA, [O] * 5, start=3)
    assert [e.kind for e in evs] == [TrackEventKind.ALERT_RELEASED]
    assert evs[0].track.revision == 2 and out[-1].alert_state is AlertState.RELEASED
    _, evs = feed(mgr, KA, [G, G, G], start=8)
    assert [e.kind for e in evs] == [TrackEventKind.ALERT_ACTIVE]
    assert evs[0].track.track_id == tid and evs[0].track.revision == 3
    assert evs[0].track.alert_started_ms == T0 + 10_000


def test_unobserved_gap_releases_via_tick(mgr):
    feed(mgr, KA, [G, G, G])
    assert mgr.tick(T0 + 2000 + 31_000) == []          # 공백 30 s 이하(hop 포함)
    evs = mgr.tick(T0 + 2000 + 31_001)
    assert [e.kind for e in evs] == [TrackEventKind.ALERT_RELEASED] and evs[0].track.revision == 2
    assert mgr.tick(T0 + 2000 + 40_000) == []          # 중복 해제 없음
    _, evs = feed(mgr, KA, [G, G, G], start=60)
    assert [e.kind for e in evs] == [TrackEventKind.ALERT_ACTIVE]


def test_idle_untracked_trackers_pruned(mgr):
    feed(mgr, KB, [O, O])
    assert mgr.stats()["trackers"] == 1
    mgr.tick(T0 + 1000 + 31_001)
    assert mgr.stats()["trackers"] == 0


def test_ttl_expiry_then_new_track():
    m = TrackManager(P, ttl_ms=60_000)
    _, evs = feed(m, KA, [G, G, G])
    tid = evs[0].track.track_id
    m.update(ROOM, res(KA, 3, O))
    assert all(e.kind is not TrackEventKind.EXPIRED for e in m.tick(T0 + 3000 + 60_000))
    evs = m.tick(T0 + 3000 + 60_001)
    assert [e.kind for e in evs] == [TrackEventKind.EXPIRED]
    assert evs[0].track.expired and evs[0].track.revision >= 2
    assert m.track_for(ROOM.room_session_id, KA) is None
    _, evs = feed(m, KA, [G, G, G], start=100)
    assert [e.kind for e in evs] == [TrackEventKind.CREATED] and evs[0].track.track_id != tid
    m.close()


def test_end_session_expires_room_only(mgr):
    feed(mgr, KA, [G, G, G])
    feed(mgr, KA, [G, G, G], room=ROOM2)
    evs = mgr.end_session(ROOM.room_session_id, T0 + 5000)
    assert [e.kind for e in evs] == [TrackEventKind.EXPIRED]
    assert mgr.track_for(ROOM2.room_session_id, KA) is not None


def test_restart_restores_tracks(tmp_path):
    m = TrackManager(P, state_dir=tmp_path)
    _, evs = feed(m, KA, [G, G, G, G])
    tid = evs[0].track.track_id
    feed(m, KB, [G, G])                  # 트랙 없는 송신원(투표 2개)
    m.update(ROOM, res(KA, 10, O))       # last_obs 갱신(커밋은 flush/close)
    m.close()

    m2 = TrackManager(P, state_dir=tmp_path)
    t = m2.track_for(ROOM.room_session_id, KA)
    assert t is not None and t.track_id == tid and t.revision == 1 and t.last_obs_ms == T0 + 10_000
    assert m2.stats()["restored"] == 1
    _, evs = feed(m2, KA, [G], start=11)  # 복원된 경보 활성 상태 → 새 CREATED/ACTIVE 없음
    assert evs == []
    _, evs = feed(m2, KA, [O] * 5, start=12)
    assert [e.kind for e in evs] == [TrackEventKind.ALERT_RELEASED] and evs[0].track.revision == 2
    m2.close()

    m3 = TrackManager(P, state_dir=tmp_path)
    t = m3.track_for(ROOM.room_session_id, KA)
    assert t.track_id == tid and t.revision == 2 and t.alert_state is AlertState.RELEASED
    _, evs = feed(m3, KA, [G, G, G], start=20)
    assert [e.kind for e in evs] == [TrackEventKind.ALERT_ACTIVE]
    assert evs[0].track.track_id == tid and evs[0].track.revision == 3
    assert len(m3.live_tracks()) == 1
    m3.close()


def test_restart_does_not_resurrect_expired(tmp_path):
    m = TrackManager(P, state_dir=tmp_path, ttl_ms=10_000)
    feed(m, KA, [G, G, G])
    m.tick(T0 + 2000 + 10_001)
    m.close()
    m2 = TrackManager(P, state_dir=tmp_path, ttl_ms=10_000)
    assert m2.live_tracks() == []
    m2.close()


def test_revision_monotonic_sequence(tmp_path):
    m = TrackManager(P, state_dir=tmp_path)
    revs = []
    seq = [G, G, G, O, O, O, O, O, G, G, G, O, O, O, O, O, G, G, G]
    for i, c in enumerate(seq):
        _, evs = m.update(ROOM, res(KA, i, c))
        revs += [e.track.revision for e in evs]
    t = m.track_for(ROOM.room_session_id, KA)
    revs.append(m.bump_revision(t.track_id).revision)
    revs += [e.track.revision for e in m.end_session(ROOM.room_session_id, T0 + 100_000)]
    assert revs == sorted(revs) and len(set(revs)) == len(revs) and revs[0] == 1
    m.close()


def test_store_rejects_revision_decrease(tmp_path):
    import dataclasses
    m = TrackManager(P, state_dir=tmp_path)
    _, evs = feed(m, KA, [G, G, G])
    t2 = m.bump_revision(evs[0].track.track_id)
    with pytest.raises(RuntimeError):
        m.store.write([dataclasses.replace(t2, revision=1)], {}, [])
    assert m.store.get(t2.track_id).revision == 2
    m.close()


def test_room_mismatch_rejected(mgr):
    from glasspipe.contract import ContractViolation
    with pytest.raises(ContractViolation):
        mgr.update(ROOM2, res(KA, 0, G))


@pytest.mark.parametrize("persist", [False, True])
def test_token_returns_after_ttl_without_tick_gets_new_track(tmp_path, persist):
    m = TrackManager(P, state_dir=tmp_path if persist else None, ttl_ms=60_000)
    _, evs = feed(m, KA, [G, G, G])
    old = evs[0].track
    # tick 없이 TTL(60 s) 넘겨 같은 토큰 재등장
    out, evs = feed(m, KA, [G, G, G], start=2 + 61)
    kinds = [e.kind for e in evs]
    assert kinds == [TrackEventKind.EXPIRED, TrackEventKind.CREATED], kinds
    assert evs[0].track.track_id == old.track_id and evs[0].track.expired and evs[0].track.revision == 2
    new = evs[1].track
    assert new.track_id != old.track_id and new.revision == 1 and not new.expired
    assert out[0].alert_state is AlertState.NONE  # 옛 트랙의 투표·상태를 이어받지 않음(1/5)
    assert m.tick(T0 + 66_000) == []              # 뒤늦은 tick 이 중복 만료를 내지 않음
    m.close()
    if persist:
        m2 = TrackManager(P, state_dir=tmp_path, ttl_ms=60_000)
        assert [t.track_id for t in m2.live_tracks()] == [new.track_id]
        assert m2.store.get(old.track_id).expired
        m2.close()


def test_tick_then_update_order_equivalent():
    """I4 순서(tick → update)와 반대 순서의 트랙 이벤트 종류가 같다."""
    def run(tick_first):
        m = TrackManager(P, ttl_ms=60_000, id_factory=iter(f"trk-{i}" for i in range(10)).__next__)
        kinds = []
        for sec, c in [(0, G), (1, G), (2, G), (70, G), (71, G), (72, G)]:
            if tick_first:
                kinds += [e.kind for e in m.tick(T0 + sec * 1000, ROOM.room_session_id)]
            kinds += [e.kind for e in m.update(ROOM, res(KA, sec, c))[1]]
            if not tick_first:
                kinds += [e.kind for e in m.tick(T0 + sec * 1000, ROOM.room_session_id)]
        ids = [t.track_id for t in m.live_tracks()]
        m.close()
        return [k for k in kinds if k is not TrackEventKind.ALERT_RELEASED], ids
    assert run(True) == run(False)
