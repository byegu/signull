"""Ingestor: 파싱·검증·정규화·중복·지연·라우팅(F3·F6·F7 합성 시나리오)."""
import logging

import pytest

from glasspipe.contract import ClockSource, DataKind, RoomContext
from glasspipe.ingest import IngestConfig, Ingestor


def mk(cfg, ctx):
    return Ingestor(cfg, ctx)


def counts(ing):
    return ing.counters.snapshot()


def test_valid_batch_normalized(cfg, ctx, s):
    ing = mk(cfg, ctx)
    items = [s.obs_item(t_dev=10_000, t_host=s.T_HOST0 + 30),
             s.obs_item(rx="OBS-B02", tok=s.TOK_B, t_dev=20_000, t_host=s.T_HOST0 + 50, rssi=-70),
             {"t_host_ms": s.T_HOST0, "src": "dgram", "observer_id": "OBS-B01", "boot_id": 1, "seq": 1},
             {"t_host_ms": s.T_HOST0, "src": "node", "msg": {"type": "hb", "observer_id": "OBS-B01", "t_dev_ms": 1}}]
    n = ing.handle_message(s.topic(), s.enc(s.up(items)), s.T_HOST0 + 1000)
    assert n == 2
    c = counts(ing)
    assert c["obs_accepted"] == 2 and c["items_in"] == 4 and c.get("parse_errors", 0) == 0
    w = ing.store.window("101/27", 0, 2**62)
    assert len(w) == 2
    o = [x for x in w if x.src_key == s.TOK_A][0]
    assert o.receiver_id == "OBS-B01" and o.rssi_dbm == -60 and o.pdu_type == "ADV_IND" and o.company_id == "0x004c"
    assert o.channel == 37 and o.t_rx_dev_ms == 10_000 and o.boot_id == "3405691582"
    assert o.clock_source is ClockSource.ENVELOPE and o.t_obs_ms == s.T_HOST0 + 30  # 첫 표본: 포락선 = 그 표본
    assert o.t_server_ms == s.T_HOST0 + 1000 and o.data_kind is DataKind.LIVE and o.gateway_id == "GW1"
    assert o.room_session_id == "101/27" and o.adv_len is None  # DETAIL 열은 null
    assert ing.store.t0_ms("101/27") == min(x.t_obs_ms for x in w)


def test_rows_match_bledetect_obs_row(cfg, ctx, s):
    """정규화 열 값이 bledetect SessionContext.obs_row 와 같다."""
    from bledetect.adapter import SessionContext
    item = s.obs_item(ble_tx_power_dbm=-12, ble_service_uuids="fe2c", ble_name_pattern="")
    ref = SessionContext("x", None).obs_row(item)
    ing = mk(cfg, ctx)
    ing.handle_message(s.topic(), s.enc(s.up([item])), s.T_HOST0 + 500)
    o = ing.store.window("101/27", 0, 2**62)[0]
    for k in ("receiver_id", "t_rx_dev_ms", "t_host_ms", "boot_id", "src_key", "rssi_dbm", "pdu_type", "company_id",
              "service_uuids", "tx_power_dbm", "channel", "name_pattern_id", "addr_kind", "adv_len"):
        assert getattr(o, k) == ref[k], k
    assert o.name_pattern_id is None  # 빈 문자열 → null


@pytest.mark.parametrize("topic_kw,payload,reason", [
    ({}, b"not json{", "bad_json"),
    ({}, b"[1,2]", "bad_json"),
    ({}, b"\xff\xfe", "bad_json"),
    ({"env": "prod"}, None, "unknown_topic"),
    ({"gw": "bad gw"}, None, "unknown_topic"),
    ({"gw": "GW2"}, None, "topic_payload_mismatch"),
])
def test_bad_messages(cfg, ctx, s, topic_kw, payload, reason):
    ing = mk(cfg, ctx)
    body = payload if payload is not None else s.enc(s.up([s.obs_item()]))
    assert ing.handle_message(s.topic(**topic_kw), body, s.T_HOST0) == 0
    assert counts(ing)[reason] == 1


@pytest.mark.parametrize("override,reason", [
    (dict(v=2), "bad_version"), (dict(v="1"), "bad_version"), (dict(v=True), "bad_version"),
    (dict(seq=-1), "bad_envelope"), (dict(seq="3"), "bad_envelope"), (dict(gw_boot_id=""), "bad_envelope"),
    (dict(record_file="a/b.jsonl"), "bad_envelope"), (dict(record_from=None), "bad_envelope"),
    (dict(items={"a": 1}), "bad_envelope"), (dict(data_kind="real_modified"), "bad_data_kind"),
])
def test_bad_envelope(cfg, ctx, s, override, reason):
    ing = mk(cfg, ctx)
    body = s.up([s.obs_item()])
    body.update(override)
    ing.handle_message(s.topic(), s.enc(body), s.T_HOST0)
    c = counts(ing)
    assert c[reason] == 1 and c.get("obs_accepted", 0) == 0 and c["parse_errors"] == 1


def test_bad_lines_counted_and_rest_kept(cfg, ctx, s, caplog):
    caplog.set_level(logging.DEBUG)
    ing = mk(cfg, ctx)
    secret_tok = "0123456789ABCDEF"  # 대문자 → bad_token
    items = [
        "not-an-object",                                             # bad_item
        {"src": "node", "msg": "x"},                                 # bad_item
        s.obs_item(t_dev=-1),                                        # bad_time
        s.obs_item(t_host=None),                                     # bad_time
        s.obs_item(tok=secret_tok),                                  # bad_token
        s.obs_item(tok=None),                                        # bad_token
        s.obs_item(rx=""),                                           # bad_receiver
        s.obs_item(mac="11:22:33:44:55:66"),                         # forbidden_key
        s.obs_item(note="aa:bb:cc:dd:ee:ff"),                        # forbidden_key (MAC 값)
        s.obs_item(rx="OBS-Z99"),                                    # unknown_receiver
        s.obs_item(t_dev=11_000, t_host=s.T_HOST0 + 1000),           # 정상
    ]
    assert ing.handle_message(s.topic(), s.enc(s.up(items)), s.T_HOST0 + 2000) == 1
    c = counts(ing)
    assert c["bad_item"] == 2 and c["bad_time"] == 2 and c["bad_token"] == 2 and c["bad_receiver"] == 1
    assert c["forbidden_key"] == 2 and c["unknown_receiver"] == 1 and c["obs_accepted"] == 1
    assert c["parse_errors"] == 9  # unknown_receiver 는 형식 오류가 아님
    assert secret_tok not in caplog.text and s.TOK_A not in caplog.text


def test_duplicate_batch_and_missing_seq(cfg, ctx, s):
    ing = mk(cfg, ctx)
    b0 = s.enc(s.up([s.obs_item(t_dev=1000, t_host=s.T_HOST0)], seq=0, record_from=0))
    ing.handle_message(s.topic(), b0, s.T_HOST0)
    ing.handle_message(s.topic(), b0, s.T_HOST0)  # MQTT 재전송
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item(t_dev=4000, t_host=s.T_HOST0 + 3000)], seq=3,
                                              record_from=3)), s.T_HOST0 + 3000)
    c = counts(ing)
    assert c["duplicate_batch"] == 1 and c["missing_batches"] == 2 and c["obs_accepted"] == 2


def test_reverse_order_batches_and_line_overlap(cfg, ctx, s):
    ing = mk(cfg, ctx)
    b2 = s.up([s.obs_item(t_dev=3000 + i, t_host=s.T_HOST0 + 2000 + i) for i in range(2)], seq=2, record_from=4)
    b1 = s.up([s.obs_item(t_dev=2000 + i, t_host=s.T_HOST0 + 1000 + i) for i in range(2)], seq=1, record_from=2)
    ing.handle_message(s.topic(), s.enc(b2), s.T_HOST0 + 3000)
    ing.handle_message(s.topic(), s.enc(b1), s.T_HOST0 + 3000)  # 역순 도착 → 둘 다 받음
    assert counts(ing)["obs_accepted"] == 4
    # 게이트웨이 재시작: 새 gw_boot_id 로 같은 파일 줄 2..5 재발행 + 새 줄 6
    re = s.up([s.obs_item(t_dev=2000 + i, t_host=s.T_HOST0 + 1000 + i) for i in range(2)]
              + [s.obs_item(t_dev=3000 + i, t_host=s.T_HOST0 + 2000 + i) for i in range(2)]
              + [s.obs_item(t_dev=5000, t_host=s.T_HOST0 + 4000)],
              boot="20261116T000500Z-cd34", seq=0, record_from=2, record_file="20261116T000000Z-ab12.jsonl")
    ing.handle_message(s.topic(), s.enc(re), s.T_HOST0 + 4000)
    c = counts(ing)
    assert c["duplicate_line"] == 4 and c["obs_accepted"] == 5
    times = [o.t_obs_ms for o in ing.store.window("101/27", 0, 2**62)]
    assert times == sorted(times)
    assert c["out_of_order"] >= 1


def test_exact_duplicate_report(cfg, ctx, s):
    ing = mk(cfg, ctx)
    it = s.obs_item(t_dev=1000)
    ing.handle_message(s.topic(), s.enc(s.up([it, dict(it), s.obs_item(t_dev=1000, rssi=-61)])), s.T_HOST0)
    c = counts(ing)
    assert c["exact_dup"] == 1 and c["obs_accepted"] == 2


def test_stale_backlog(s, ctx):
    ing = Ingestor(IngestConfig(env="dev", max_lag_s=120), ctx)
    items = [s.obs_item(t_dev=1000, t_host=s.T_HOST0), s.obs_item(t_dev=200_000, t_host=s.T_HOST0 + 199_000)]
    ing.handle_message(s.topic(), s.enc(s.up(items)), s.T_HOST0 + 200_000)
    c = counts(ing)
    assert c["stale_backlog"] == 1 and c["obs_accepted"] == 1
    off = Ingestor(IngestConfig(env="dev", max_lag_s=0), ctx)  # 재생 시험용으로 끔
    off.handle_message(s.topic(), s.enc(s.up(items)), s.T_HOST0 + 10**9)
    assert counts(off)["obs_accepted"] == 2


def test_two_rooms_same_token_not_mixed(cfg, s):
    r1 = RoomContext("101", "27", ("OBS-B01",), gateway_ids=("GW1",))
    r2 = RoomContext("101", "28", ("OBS-B01",), gateway_ids=("GW2",))  # 같은 수신기 ID, 다른 노트북
    ing = Ingestor(cfg, s.StaticContext([r1, r2]))
    ing.handle_message(s.topic("GW1"), s.enc(s.up([s.obs_item(t_dev=1000)], gw="GW1")), s.T_HOST0)
    ing.handle_message(s.topic("GW2"), s.enc(s.up([s.obs_item(t_dev=1000, rssi=-80)], gw="GW2")), s.T_HOST0)
    a = ing.store.source_obs("101/27", s.TOK_A, 0)
    b = ing.store.source_obs("101/28", s.TOK_A, 0)
    assert len(a) == 1 and len(b) == 1 and a[0].rssi_dbm == -60 and b[0].rssi_dbm == -80
    assert sorted(ing.store.rooms()) == ["101/27", "101/28"]


def test_sync_samples_switch_clock_source(cfg, ctx, s):
    ing = mk(cfg, ctx)
    syncs = [{"t_host_ms": s.T_HOST0 + i, "src": "node", "boot_id": 3405691582,
              "msg": {"type": "sync", "observer_id": "OBS-B01", "t_dev_ms": 1000 + i, "t_ref_ms": s.T_HOST0 - 5 + i}}
             for i in range(3)]
    ing.handle_message(s.topic(), s.enc(s.up(syncs + [s.obs_item(t_dev=2000, t_host=s.T_HOST0 + 1100)])), s.T_HOST0)
    o = ing.store.window("101/27", 0, 2**62)[0]
    assert o.clock_source is ClockSource.SYNC and o.t_obs_ms == 2000 - (1000 - (s.T_HOST0 - 5))
    assert counts(ing)["sync_samples"] == 3


def test_late_observation_counted_but_buffered(cfg, ctx, s):
    ing = mk(cfg, ctx)
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item(t_dev=10_000, t_host=s.T_HOST0 + 10_000)], seq=0)),
                       s.T_HOST0 + 10_000)
    rs = "101/27"
    assert ing.store.watermark_ms(rs) == s.T_HOST0 + 10_000 - cfg.lateness_ms
    ing.store.mark_processed(rs, s.T_HOST0 + 9_000)
    # 같은 수신기 이전 관측이 늦게 도착(t_obs ≤ 처리한 틱)
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item(t_dev=5_000, t_host=s.T_HOST0 + 11_000, rssi=-50)],
                                              seq=1, record_from=1)), s.T_HOST0 + 11_000)
    c = counts(ing)
    assert c["late_obs"] == 1 and c["obs_accepted"] == 2
    assert len(ing.store.window(rs, 0, 2**62)) == 2


def test_internal_error_does_not_crash(cfg, s):
    class Boom:
        def resolve(self, *_):
            raise RuntimeError("boom")

        def rooms(self):
            return []

    ing = Ingestor(cfg, Boom())
    assert ing.handle_message(s.topic(), s.enc(s.up([s.obs_item()])), s.T_HOST0) == 0
    assert counts(ing)["internal_error"] == 1
    ing.handle_message(s.topic(), b"{}", s.T_HOST0)  # 다음 메시지 계속 처리
    assert counts(ing)["messages_in"] == 2


def test_status_topic_counted(cfg, ctx, s):
    ing = mk(cfg, ctx)
    ing.handle_message(s.topic(kind="status"), s.enc({"v": 1, "gateway_id": "GW1", "state": "online"}), s.T_HOST0)
    assert counts(ing)["status_online"] == 1 and ing.gateway_state["GW1"] == "online"


def _events(caplog, name):
    import json as _json
    out = []
    for r in caplog.records:
        m = r.getMessage()
        if m.startswith("{") and _json.loads(m).get("event") == name:
            out.append((r.levelno, _json.loads(m)))
    return out


def test_gateway_log_session_gap_status_and_interval_report(cfg, ctx, s, caplog):
    """실측 진행 확인: 게이트웨이 새 세션·seq 빈칸·online/offline 은 바로, 구간 요약은 report() 로."""
    caplog.set_level(logging.INFO, logger="glasspipe.ingest")
    ing = mk(cfg, ctx)
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item(t_host=s.T_HOST0 + 10)], seq=0)), s.T_HOST0 + 500)
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item(t_dev=11_000, t_host=s.T_HOST0 + 20)], seq=3, record_from=3)),
                       s.T_HOST0 + 600)
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item()], seq=3, record_from=3)), s.T_HOST0 + 700)          # 중복 묶음
    ing.handle_message(s.topic(), s.enc(s.up([s.obs_item(rx="OBS-X9", t_dev=12_000)], seq=4, record_from=4)), s.T_HOST0 + 800)
    sessions = _events(caplog, "gateway_session")
    assert len(sessions) == 1 and sessions[0][1]["gateway_id"] == "GW1" and sessions[0][1]["seq"] == 0
    gaps = _events(caplog, "gateway_seq_gap")
    assert len(gaps) == 1 and gaps[0][0] == logging.WARNING and gaps[0][1]["missing"] == 2
    st = s.topic(kind="status")
    for state in ("online", "online", "offline"):
        ing.handle_message(st, s.enc({"v": 1, "gateway_id": "GW1", "state": state}), s.T_HOST0 + 900)
    assert [e[1]["state"] for e in _events(caplog, "gateway_status")] == ["online", "offline"]   # 바뀔 때만

    row, = ing.gateways.report(s.T_HOST0 + 2_800)
    assert row["gateway_id"] == "GW1" and row["last_seq"] == 4 and row["state"] == "offline"
    assert row["batches"] == 3 and row["obs_accepted"] == 2 and row["missing_batches"] == 2
    assert row["receivers"] == {"OBS-B01": 2}
    assert row["rejected"] == {"duplicate_batch": 1, "unknown_receiver": 1}
    assert row["last_batch_age_s"] == 2.0
    again, = ing.gateways.report(s.T_HOST0 + 3_000)                                       # 구간 값은 비워진다
    assert again["batches"] == 0 and again["rejected"] == {} and again["total_obs"] == 2
    assert s.TOK_A not in str(caplog.text)                                                # 토큰은 로그에 없다
    # offline 뒤 오래 조용하면 요약에서 빠지고, 다시 상태가 오면 돌아온다
    later = s.T_HOST0 + 900 + ing.gateways.IDLE_MS + 1
    assert ing.gateways.report(later) == []
    ing.handle_message(st, s.enc({"v": 1, "gateway_id": "GW1", "state": "online"}), later)
    back, = ing.gateways.report(later + 1)
    assert back["state"] == "online" and back["total_obs"] == 2
