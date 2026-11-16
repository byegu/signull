"""gp-1 계약 타입 시험(합성 값만)."""
import dataclasses
import json

import pytest

from glasspipe.contract import (BUF_COLUMNS, SCHEMA_VERSION, AlertState, ClockSource, ContractViolation, DataKind,
                                DetectionResult, EventDetection, EventLocation, HoldReason, LocationResult,
                                LocationState, Observation, OutboundEvent, PredClass, RoomContext, SeatCandidate,
                                SeatPosterior, SeatRef, Severity, Track, to_buf_frame)
from glasspipe.contract import interfaces

TOK = "0123456789abcdef"


def obs(**kw):
    base = dict(receiver_id="OBS-B01", src_key=TOK, t_host_ms=1_800_000_001_000, t_obs_ms=1_800_000_000_900,
                t_server_ms=1_800_000_001_500, clock_source=ClockSource.ENVELOPE, gateway_id="GW1",
                data_kind=DataKind.SYNTHETIC, boot_id="7", t_rx_dev_ms=5000, rssi_dbm=-60, pdu_type="ADV_IND",
                session_id="101", room_id="27")
    base.update(kw)
    return Observation(**base)


def test_buf_columns_match_bledetect_stream():
    from bledetect.stream import BUF_COLUMNS as REF
    assert tuple(REF) == BUF_COLUMNS


def test_buf_columns_cover_featurizer_inputs():
    from bledetect.features import OBS_INPUT_COLUMNS
    assert set(OBS_INPUT_COLUMNS) <= set(BUF_COLUMNS)


def test_observation_buf_row_and_frame():
    o = obs()
    row = o.buf_row(t0_ms=1_800_000_000_000)
    assert tuple(row) == BUF_COLUMNS
    assert row["t_aligned_ms"] == 900 and row["session_id"] == "101/27" and row["is_exact_dup"] is False
    df = to_buf_frame([o, obs(t_obs_ms=1_800_000_001_900)], 1_800_000_000_000)
    assert list(df.columns) == list(BUF_COLUMNS) and df["t_aligned_ms"].tolist() == [900, 1900]
    with pytest.raises(dataclasses.FrozenInstanceError):
        o.rssi_dbm = 1


def test_room_context_key():
    r = RoomContext("101", "27", ["OBS-B01"])
    assert r.room_session_id == "101/27" and r.sensor_uids == ("OBS-B01",)
    with pytest.raises(ContractViolation):
        RoomContext("", "27", ())


def test_detection_result_rules():
    d = DetectionResult("101/27", TOK, 1000, 12, 3, PredClass.ABSTAIN, 0.8, "lgbm", "0.1.0", "b1")
    assert d.alert_state is AlertState.NONE and d.score_type == "uncalibrated_lgbm_prob"
    assert PredClass.GLASSES.value == "GLASSES-X01ULTRA"
    with pytest.raises(ContractViolation):
        DetectionResult("101/27", TOK, 1000, 1, 1, PredClass.OTHER, float("nan"), "lgbm", "0.1.0", "b1")
    with pytest.raises(ContractViolation):
        DetectionResult("101/27", TOK, 1000, 1, 1, "OTHER", 0.1, "lgbm", "0.1.0", "b1")


def test_track_rules():
    t = Track("trk-1", "101/27", TOK, "101", "27", 1, 1, 2, AlertState.ACTIVE)
    assert t.signal_key == "ble:trk-1"
    with pytest.raises(ContractViolation):
        Track("x", "101/27", TOK, "101", "27", 1, 1, 2, AlertState.ACTIVE)


SEAT = SeatRef("P1", "aaf4", "12")


@pytest.mark.parametrize("kw", [
    dict(state=LocationState.CONFIRMED),                                       # seat 없음
    dict(state=LocationState.CONFIRMED, seat=SEAT, hold_reason=HoldReason.FEW_SENSORS),
    dict(state=LocationState.PRESUMED_CONNECTED),
    dict(state=LocationState.HOLD),                                            # 사유 없음
    dict(state=LocationState.HOLD, seat=SEAT, hold_reason=HoldReason.FEW_SENSORS),
    dict(state=LocationState.UNAVAILABLE, seat_posterior=[SeatPosterior(SEAT, 0.5)]),
])
def test_location_state_rules_reject(kw):
    with pytest.raises(ContractViolation):
        LocationResult("trk-1", 1000, **kw)


def test_location_state_rules_accept():
    LocationResult("trk-1", 1000, LocationState.CONFIRMED, seat=SEAT, seat_posterior=[SeatPosterior(SEAT, 0.9)])
    LocationResult("trk-1", 1000, LocationState.PRESUMED_CONNECTED, seat=SEAT)
    LocationResult("trk-1", 1000, LocationState.HOLD, hold_reason=HoldReason.SIGNAL_LOST_UNCONFIRMED)
    r = LocationResult("trk-1", 1000, LocationState.UNAVAILABLE)
    assert r.posterior_type == "hmm_seat_posterior_uncalibrated"
    with pytest.raises(ContractViolation):
        SeatPosterior(SEAT, 1.2)


def event(state=LocationState.CONFIRMED, seats=(SeatCandidate("aaf4", "12", 0.91),), **kw):
    loc = EventLocation(state, threshold=0.85, n_sensors_recent=3, clock_source=ClockSource.ENVELOPE, fpmap_id="m1",
                        hold_reason=HoldReason.FEW_SENSORS if state is LocationState.HOLD else None)
    base = dict(session_id="101", source_event_id="trk-3b1e", revision=7, room_id="27", severity=Severity.SUSPICIOUS,
                signal_key="ble:trk-3b1e", first_observed_ms=1_794_286_860_000, last_observed_ms=1_794_286_891_000,
                seat_candidates=seats, detection=EventDetection("lgbm", "lab-v0", 0.9995, 1_794_286_860_000, "0.1.0"),
                location=loc, data_kind=DataKind.LIVE)
    base.update(kw)
    return OutboundEvent(**base)


def test_outbound_event_json_shape():
    e = event()
    d = json.loads(e.to_json())
    assert d["schemaVersion"] == 1 and d["revision"] == 7 and d["severity"] == "SUSPICIOUS"
    assert d["signalKey"] == "ble:trk-3b1e" and "status" not in d
    assert d["firstObservedAt"] == "2026-11-10T05:01:00.000Z"
    assert d["seatCandidates"] == [{"seatId": "aaf4", "seatLabel": "12", "score": 0.91}]
    a = d["analysis"]
    assert a["pipeline"] == SCHEMA_VERSION == "gp-1" and a["dataKind"] == "LIVE"
    assert a["detection"]["scoreType"] == "uncalibrated_lgbm_prob"
    assert a["location"]["posteriorType"] == "hmm_seat_posterior_uncalibrated" and a["location"]["state"] == "CONFIRMED"
    assert TOK not in e.to_json()
    assert e.to_json() == event().to_json()  # 같은 revision·내용 → 같은 바이트
    assert e.path() == "/internal/v1/sessions/101/events/trk-3b1e"
    assert event(session_id="a/b").path().startswith("/internal/v1/sessions/a%2Fb/")


def test_outbound_event_seat_rules():
    assert json.loads(event(LocationState.UNAVAILABLE, None).to_json())["seatCandidates"] is None
    assert json.loads(event(LocationState.HOLD, ()).to_json())["seatCandidates"] == []
    for st, seats in [(LocationState.UNAVAILABLE, ()), (LocationState.HOLD, None), (LocationState.CONFIRMED, ()),
                      (LocationState.PRESUMED_CONNECTED, None)]:
        with pytest.raises(ContractViolation):
            event(st, seats)


@pytest.mark.parametrize("kw", [dict(revision=0), dict(revision=2**31), dict(revision=True), dict(session_id=""),
                                dict(last_observed_ms=1)])
def test_outbound_event_rejects(kw):
    with pytest.raises(ContractViolation):
        event(**kw)


def test_protocols_are_runtime_checkable():
    for p in (interfaces.ObservationSource, interfaces.Detector, interfaces.Locator, interfaces.ContextProvider,
              interfaces.EventSink):
        assert getattr(p, "_is_runtime_protocol", False)


def test_detector_protocol_declares_alert_params():
    from glasspipe.contract import CONTRACT_VERSION
    assert CONTRACT_VERSION == "gp-1.1" and SCHEMA_VERSION == "gp-1"
    assert isinstance(interfaces.Detector.__dict__["alert_params"], property)
