"""대상 안경 재등장 = 새 트랙(S15P31B104-242): 끊김 뒤 새 track_id·CREATED, 비대상 병합 유지, 재시작 복원, 구간 시작 계산."""
from __future__ import annotations

import pytest
from bledetect.alert import AlertParams

from glasspipe.config import GlasspipeConfig
from glasspipe.contract import (AlertState, ClockSource, DataKind, DetectionResult, Observation, PredClass,
                                RoomContext, TrackEventKind)
from glasspipe.track import TrackManager
from glasspipe.track.manager import target_run_starts

G, O = PredClass.GLASSES, PredClass.OTHER
ROOM = RoomContext("S1", "R1", ("OBS-B01",))
RS = ROOM.room_session_id
T0 = 1_790_000_000_000
KA, KB = "a1b2c3d4e5f60718", "0f1e2d3c4b5a6978"
P = AlertParams()  # k3 n5 release5 gap30s hop1s
GAP = 30_000


def res(src, sec, cls=G):
    return DetectionResult(room_session_id=RS, src_key=src, window_end_ms=T0 + sec * 1000, n_obs=5, n_receivers=2,
                           pred_class=cls, raw_score=0.999 if cls is G else 0.1, model_id="lgbm",
                           model_version="0.1.0", bundle_id="t")


def step(m, src, sec, *, last_sec=None, run_sec=None, first_sec=None, cls=G):
    """창 끝 sec 의 결과 1건. last_sec = 실제 마지막 관측(창 꼬리면 과거), run_sec = 대상 안경 관측 구간 시작."""
    _, evs = m.update(ROOM, res(src, sec, cls),
                      first_obs_ms=None if first_sec is None else T0 + first_sec * 1000,
                      last_obs_ms=T0 + (sec if last_sec is None else last_sec) * 1000,
                      run_start_ms=None if run_sec is None else T0 + run_sec * 1000)
    return evs


def present_then_tail(m, src, target, *, on=(0, 3), tail_to=12):
    """안경이 on 구간 동안 광고 → 끔. 창(10 s) 꼬리 동안 결과는 계속 오지만 last_obs 는 멈춘다."""
    evs = []
    for s in range(*on):
        evs += step(m, src, s, run_sec=on[0] if target else None)
    last = on[1] - 1
    for s in range(on[1], tail_to + 1):
        evs += step(m, src, s, last_sec=last, run_sec=on[0] if target else None)
    return evs


@pytest.mark.parametrize("tick_release", [False, True])
def test_target_returns_after_gap_gets_new_track(tick_release):
    m = TrackManager(P, target_gap_ms=GAP)
    evs = present_then_tail(m, KA, True)
    assert [e.kind for e in evs] == [TrackEventKind.CREATED]
    old = evs[0].track
    if tick_release:   # 결과 공백이 gap_release 를 넘은 경우(tick 이 먼저 해제)
        rel = m.tick(T0 + 44_000, RS)
        assert [e.kind for e in rel] == [TrackEventKind.ALERT_RELEASED]
        back = 44
    else:              # 관측 공백 35 s 지만 결과 공백 25 s → 경보가 아직 켜져 있음(시연 상황)
        back = 37
    evs = step(m, KA, back, run_sec=back, first_sec=0)   # 버퍼 lookback 에 끊기기 전 관측이 남아 있어도
    assert [e.kind for e in evs] == [TrackEventKind.EXPIRED]
    assert evs[0].track.track_id == old.track_id and evs[0].track.expired
    evs = step(m, KA, back + 1, run_sec=back, first_sec=0) + step(m, KA, back + 2, run_sec=back, first_sec=0)
    assert [e.kind for e in evs] == [TrackEventKind.CREATED]   # 옛 투표를 이어받지 않음(새 k-of-n)
    new = evs[0].track
    assert new.track_id != old.track_id and new.revision == 1 and new.alert_state is AlertState.ACTIVE
    assert new.first_obs_ms == T0 + back * 1000        # 끊기기 전 자리 관측을 위치 시작에 넣지 않음
    assert [t.track_id for t in m.live_tracks()] == [new.track_id]
    assert m.stats()["target_reborn"] == 1
    # 다음 결과들은 같은 새 트랙(구간 시작이 새 트랙 last_obs 보다 앞)
    assert step(m, KA, back + 3, run_sec=back) == []
    m.close()


def test_target_short_gap_keeps_track():
    m = TrackManager(P, target_gap_ms=GAP)
    old = present_then_tail(m, KA, True)[0].track
    evs = step(m, KA, 20, run_sec=20)        # 공백 18 s < 30 s
    assert evs == [] and m.track_for(RS, KA).track_id == old.track_id
    m.close()


@pytest.mark.parametrize("tick_release", [False, True])
def test_non_target_keeps_merging(tick_release):
    m = TrackManager(P, target_gap_ms=GAP)
    old = present_then_tail(m, KB, False)[0].track
    back = 44 if tick_release else 37
    if tick_release:
        m.tick(T0 + 44_000, RS)
    evs = []
    for s in range(back, back + 3):
        evs += step(m, KB, s)                # run_start 없음 = 비대상
    assert TrackEventKind.EXPIRED not in [e.kind for e in evs]
    assert TrackEventKind.CREATED not in [e.kind for e in evs]
    assert m.track_for(RS, KB).track_id == old.track_id
    assert m.stats()["target_reborn"] == 0
    m.close()


def test_feature_off_keeps_old_behaviour_for_target():
    m = TrackManager(P)                      # target_gap_ms=None
    old = present_then_tail(m, KA, True)[0].track
    for s in range(37, 40):
        step(m, KA, s, run_sec=37, first_sec=0)
    t = m.track_for(RS, KA)
    assert t.track_id == old.track_id and t.first_obs_ms == old.first_obs_ms
    m.close()


def test_restart_after_rebirth_restores_new_track(tmp_path):
    m = TrackManager(P, state_dir=tmp_path, target_gap_ms=GAP)
    old = present_then_tail(m, KA, True)[0].track
    evs = []
    for s in range(37, 40):
        evs += step(m, KA, s, run_sec=37, first_sec=0)
    new = [e.track for e in evs if e.kind is TrackEventKind.CREATED][0]
    assert (RS, KA) in m.store.alert_states()  # 옛 트랙 만료의 삭제가 새 트랙 경보 상태를 지우지 않음
    m.close()

    m2 = TrackManager(P, state_dir=tmp_path, target_gap_ms=GAP)
    assert [t.track_id for t in m2.live_tracks()] == [new.track_id]
    assert m2.store.get(old.track_id).expired
    t = m2.track_for(RS, KA)
    assert t.revision == 1 and t.first_obs_ms == T0 + 37_000
    assert step(m2, KA, 40, run_sec=37) == []     # 복원된 경보 활성 → 중복 CREATED·재탄생 없음
    m2.close()


def _o(src, t_s, pat=None):
    return Observation(receiver_id="OBS-B01", src_key=src, t_host_ms=T0 + int(t_s * 1000), t_obs_ms=T0 + int(t_s * 1000),
                       t_server_ms=T0, clock_source=ClockSource.ENVELOPE, gateway_id="gw-1", data_kind=DataKind.LIVE,
                       rssi_dbm=-60, name_pattern_id=pat, session_id="S1", room_id="R1")


def test_target_run_starts():
    obs = ([_o(KA, s, "?P1") for s in (0, 0.5, 1)] + [_o(KA, s, "?P1") for s in (40, 40.4, 41)]
           + [_o(KB, s) for s in (0, 40)] + [_o(KA, 99, "?P1")])
    assert target_run_starts(obs, T0 + 50_000, ("?P1",), GAP) == {KA: T0 + 40_000}   # KB 비대상, 99 s 는 창 밖
    assert target_run_starts(obs, T0 + 50_000, ("?P1",), 60_000) == {KA: T0}
    assert target_run_starts(obs, T0 + 50_000, ("?P2",), GAP) == {}


def test_config_target_new_track_env():
    base = {"GLASSPIPE_ENV": "dev"}
    c = GlasspipeConfig.from_env(base)
    assert c.target_episode_gap_s == 30.0 and c.target_name_patterns == ("?P1",)
    c = GlasspipeConfig.from_env(base | {"GLASSPIPE_TARGET_EPISODE_GAP_S": "off",
                                         "GLASSPIPE_TARGET_NAME_PATTERNS": "?P1, P1"})
    assert c.target_episode_gap_s is None and c.target_name_patterns == ("?P1", "P1")
