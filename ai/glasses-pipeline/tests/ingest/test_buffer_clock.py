"""관측 버퍼(보관·상한·창·격리)와 시계 정렬(bledetect OnlineClock 등가)."""
import random

from glasspipe.contract import ClockSource, DataKind, Observation
from glasspipe.ingest import ClockAligner, ObservationStore

T0 = 1_800_000_000_000


def o(t, tok="aaaaaaaaaaaaaaaa", room="27", rx="OBS-B01", host=None):
    return Observation(receiver_id=rx, src_key=tok, t_host_ms=host if host is not None else t, t_obs_ms=t,
                       t_server_ms=t, clock_source=ClockSource.ENVELOPE, gateway_id="GW1",
                       data_kind=DataKind.SYNTHETIC, session_id="101", room_id=room)


def store(**kw):
    p = dict(buffer_ms=120_000, lateness_ms=3_000, max_sources_per_room=100, max_obs_per_source=1000,
             max_total_obs=10_000)
    p.update(kw)
    return ObservationStore(**p)


def test_retention_prunes_relative_to_latest_obs():
    st = store()
    for t in range(0, 200_001, 1000):
        st.add(o(T0 + t))
    st.prune()
    w = st.source_obs("101/27", "aaaaaaaaaaaaaaaa", 0)
    assert w[0].t_obs_ms == T0 + 81_000 and w[-1].t_obs_ms == T0 + 200_000  # (latest − 120 s, latest]
    assert st.t0_ms("101/27") == T0  # t0 는 만료돼도 유지
    assert st.counts() == (120, 1, 1)


def test_window_bounds_and_sorted_across_sources():
    st = store()
    for t in (1000, 3000, 5000):
        st.add(o(T0 + t))
        st.add(o(T0 + t + 500, tok="bbbbbbbbbbbbbbbb"))
    w = st.window("101/27", T0 + 1000, T0 + 5000)  # (start, end]
    assert [x.t_obs_ms - T0 for x in w] == [1500, 3000, 3500, 5000]
    assert st.window("nope", 0, 2**62) == []


def test_out_of_order_insert_and_source_isolation():
    st = store()
    for t in (5000, 1000, 3000):
        st.add(o(T0 + t))
    st.add(o(T0 + 2000, tok="bbbbbbbbbbbbbbbb"))
    st.add(o(T0 + 2000, room="28"))
    a = st.source_obs("101/27", "aaaaaaaaaaaaaaaa", 0)
    assert [x.t_obs_ms - T0 for x in a] == [1000, 3000, 5000]
    assert all(x.src_key == "aaaaaaaaaaaaaaaa" and x.room_id == "27" for x in a)
    assert [x.t_obs_ms - T0 for x in st.source_obs("101/27", "aaaaaaaaaaaaaaaa", T0 + 1000)] == [3000, 5000]


def test_watermark_and_late():
    st = store()
    st.add(o(T0 + 9000, host=T0 + 10_000))
    assert st.watermark_ms("101/27") == T0 + 7_000
    st.mark_processed("101/27", T0 + 7_000)
    st.mark_processed("101/27", T0 + 6_000)  # 뒤로 가지 않음
    late, _ = st.add(o(T0 + 7_000))
    assert late
    late, _ = st.add(o(T0 + 7_001))
    assert not late


def test_source_cap_evicts_quietest():
    st = store(max_sources_per_room=3)
    for i, tok in enumerate("abcd"):
        _, ev = st.add(o(T0 + 1000 * (i + 1), tok=tok * 16))
    assert ev == 1
    assert st.source_obs("101/27", "a" * 16, 0) == [] and len(st.source_obs("101/27", "d" * 16, 0)) == 1
    assert st.counts()[1] == 3


def test_per_source_and_total_caps():
    st = store(max_obs_per_source=10, max_total_obs=15)
    for t in range(20):
        st.add(o(T0 + t))
    assert len(st.source_obs("101/27", "aaaaaaaaaaaaaaaa", 0)) == 10
    for t in range(10):
        st.add(o(T0 + 100 + t, tok="b" * 16))
    total, sources, _ = st.counts()
    assert total <= 15 and st.evicted_obs > 0


def test_drop_room():
    st = store()
    st.add(o(T0))
    st.drop_room("101/27")
    assert st.rooms() == [] and st.counts() == (0, 0, 0)


def test_clock_matches_bledetect_online_clock():
    from bledetect.stream import OnlineClock
    rnd = random.Random(7)
    ref, mine = OnlineClock(), ClockAligner()
    for i in range(2000):
        rx, boot = rnd.choice(["OBS-B01", "OBS-B02"]), rnd.choice(["1", "2"])
        t_host = T0 + i * 50
        t_dev = 100_000 + i * 50 + rnd.randint(-30, 400) + (7_000 if rx == "OBS-B02" else 0)
        if rnd.random() < 0.01:
            t_ref = t_host - rnd.randint(0, 20)
            ref.add_sync((rx, boot), t_dev, t_ref)
            mine.add_sync(rx, boot, t_dev, t_ref)
        a = ref.aligned((rx, boot), t_dev, t_host)
        b, src = mine.align(rx, boot, t_dev, t_host)
        assert a == b
        assert src in (ClockSource.SYNC, ClockSource.ENVELOPE)


def test_clock_new_boot_restarts_estimate():
    c = ClockAligner()
    assert c.align("R", "1", 10_000, T0) == (T0, ClockSource.ENVELOPE)
    assert c.align("R", "1", 10_500, T0 + 600)[0] == T0 + 500  # 지연 큰 표본은 포락선 유지
    assert c.align("R", "2", 50, T0 + 700)[0] == T0 + 700      # 재부팅: 새 추정
