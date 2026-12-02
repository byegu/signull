"""MQTT 수집원: 가짜 클라이언트로 연결·구독·준비 상태, drop_oldest, 수집 스레드 독립성, 설정."""
import threading
import time

import pytest

from glasspipe.contract import ConfigError, IngestStats, ObservationSource
from glasspipe.ingest import DropOldestQueue, IngestConfig, MqttObservationSource


def source(cfg, ctx, s, client):
    return MqttObservationSource(cfg, ctx, client_factory=lambda c: (client, {"clean_start": c.clean_start}))


def test_protocol_and_connect_flow(cfg, ctx, s):
    fc = s.FakeClient()
    src = source(cfg, ctx, s, fc)
    assert isinstance(src, ObservationSource)
    assert not src.ready and src.not_ready_reason == "not started"
    src.start()
    try:
        assert fc.connected_with == ("mosquitto", 1883, 30, {"clean_start": True}) and fc.loop_started
        assert not src.ready
        fc.fire_connect()
        assert [t for t, _ in fc.subscribed] == ["signull/dev/v1/gw/+/up", "signull/dev/v1/gw/+/status"]
        assert not src.ready and src.not_ready_reason == "subscribing"
        fc.fire_suback()
        assert src.ready and src.not_ready_reason is None
        fc.on_disconnect(fc, None, None, "network", None)
        assert not src.ready and "disconnected" in src.not_ready_reason
        fc.fire_connect(ok=False)
        assert not src.ready and "refused" in src.not_ready_reason
    finally:
        src.stop()
    assert fc.disconnected and fc.loop_stopped and src.not_ready_reason == "stopped"


def test_subscribe_refused(cfg, ctx, s):
    fc = s.FakeClient()
    src = source(cfg, ctx, s, fc)
    src.start()
    try:
        fc.fire_connect()
        fc.fire_suback(ok=False)
        assert not src.ready and src.not_ready_reason == "subscribe refused"
    finally:
        src.stop()


def test_worker_processes_messages(cfg, ctx, s):
    fc = s.FakeClient()
    src = source(cfg, ctx, s, fc)
    src.start()
    try:
        fc.fire_connect()
        fc.fire_suback()
        for i in range(5):
            fc.deliver(s.topic(), s.enc(s.up([s.obs_item(t_dev=1000 * (i + 1), t_host=s.T_HOST0 + 1000 * i)],
                                             seq=i, record_from=i)))
        deadline = time.time() + 5
        while src.stats().obs_accepted < 5 and time.time() < deadline:
            time.sleep(0.01)
        st = src.stats()
        assert isinstance(st, IngestStats)
        assert st.obs_accepted == 5 and st.messages_in == 5 and st.connected and st.rooms == 1 and st.sources == 1
        assert st.last_obs_ms is not None and src.rooms() == ["101/27"]
        assert len(src.window("101/27", 0, 2**62)) == 5
        assert src.t0_ms("101/27") is not None and src.watermark_ms("101/27") is not None
        assert s.TOK_A not in str(st.to_dict())
    finally:
        src.stop()


def test_drop_oldest_when_consumer_blocked(ctx, s):
    """수집 작업이 막혀도 네트워크 콜백은 막히지 않고, 오래된 메시지부터 버린다(F12 수집 측)."""
    cfg = IngestConfig(env="dev", queue_max=3)
    fc = s.FakeClient()
    src = source(cfg, ctx, s, fc)  # start 하지 않음 = 소비자 없음
    src._client = fc
    fc.on_message = src._on_message
    t = time.perf_counter()
    for i in range(10):
        fc.deliver(s.topic(), s.enc(s.up([s.obs_item(t_dev=1000 + i, t_host=s.T_HOST0 + i)], seq=i, record_from=i)))
    assert time.perf_counter() - t < 1.0
    st = src.stats()
    assert st.dropped == 7 and st.queue_depth == 3 and st.queue_max == 3
    assert src.process_pending() == 3
    seqs_kept = [o.t_rx_dev_ms for o in src.window("101/27", 0, 2**62)]
    assert seqs_kept == [1007, 1008, 1009]  # 가장 최근 3개만 남음
    assert src.stats().counts.get("missing_batches", 0) == 0  # 첫 seq 7 이 기준


def test_slow_engine_does_not_block_ingest(cfg, ctx, s):
    """엔진이 버퍼 읽기를 오래 붙잡지 않는 한, 소비자 처리 지연이 수집에 영향을 주지 않는다."""
    fc = s.FakeClient()
    src = source(cfg, ctx, s, fc)
    src.start()
    stop = threading.Event()

    def slow_engine():
        while not stop.is_set():
            src.window("101/27", 0, 2**62)
            time.sleep(0.05)  # 추론 지연 흉내

    th = threading.Thread(target=slow_engine)
    th.start()
    try:
        for i in range(200):
            fc.deliver(s.topic(), s.enc(s.up([s.obs_item(t_dev=1000 + i, t_host=s.T_HOST0 + i)], seq=i,
                                             record_from=i)))
        deadline = time.time() + 5
        while src.stats().obs_accepted < 200 and time.time() < deadline:
            time.sleep(0.01)
        assert src.stats().obs_accepted == 200 and src.stats().dropped == 0
    finally:
        stop.set()
        th.join()
        src.stop()


def test_drop_oldest_queue_basic():
    q = DropOldestQueue(2)
    assert q.put(1) == 0 and q.put(2) == 0 and q.put(3) == 1
    assert q.get(0) == 2 and q.get(0) == 3 and q.get(0) is None


def test_config_defaults_and_validation():
    c = IngestConfig(env="dev", mqtt_password="synthetic-test-value", max_lag_s=0)
    assert "synthetic-test-value" not in repr(c) and c.max_lag_ms is None
    assert c.mqtt_client_id == "signull-glasses-analyzer-dev" and c.mqtt_username == "glasses-analyzer"
    d = IngestConfig(env="prod")
    assert d.buffer_ms == 120_000 and d.lateness_ms == 1_000 and d.max_lag_ms == 120_000 and d.queue_max == 2000
    assert not hasattr(IngestConfig, "from_env")
    for bad in (dict(env=""), dict(env="Dev!"), dict(env="dev", queue_max=0), dict(env="dev", buffer_s=0)):
        with pytest.raises(ConfigError):
            IngestConfig(**bad)
