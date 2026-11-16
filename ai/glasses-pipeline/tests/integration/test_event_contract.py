"""사건 JSON 이 01 §4.8 계약·백엔드 콜백 DTO 와 맞는지(계약 타입만 사용, 구현 세션 코드 무관).

data_status=synthetic: 값은 임의 합성.
"""
from __future__ import annotations

import json
import uuid

import pytest

from fixtures.backend_dto import backend_reject_field, check_backend_source, check_contract_48
from glasspipe.contract import (ClockSource, ContractViolation, DataKind, EventDetection, EventLocation, HoldReason,
                                LocationState, OutboundEvent, SeatCandidate, Severity)

T0 = 1_794_538_981_679


def _event(state: LocationState, seats, hold=None, revision=1, session="101", room="27"):
    tid = f"trk-{uuid.uuid4()}"
    return OutboundEvent(
        session_id=session, source_event_id=tid, revision=revision, room_id=room, severity=Severity.SUSPICIOUS,
        signal_key="ble:" + tid, first_observed_ms=T0, last_observed_ms=T0 + 31_000, seat_candidates=seats,
        detection=EventDetection(model_id="lgbm", bundle_id="lab-v0", max_raw_score=0.9995,
                                 alert_started_ms=T0 + 5_000, model_version="0.1.0"),
        location=EventLocation(state=state, threshold=0.85, n_sensors_recent=3, clock_source=ClockSource.ENVELOPE,
                               fpmap_id="lab-grid4-20261113" if state is not LocationState.UNAVAILABLE else None,
                               hold_reason=hold),
        data_kind=DataKind.SYNTHETIC)


CASES = [
    (LocationState.CONFIRMED, (SeatCandidate("aaf4", "12", 0.91),), None),
    (LocationState.PRESUMED_CONNECTED, (SeatCandidate("aaf4", "12", 0.91),), None),
    (LocationState.HOLD, (), HoldReason.FEW_SENSORS),
    (LocationState.UNAVAILABLE, None, None),
]


@pytest.mark.parametrize("state,seats,hold", CASES, ids=[c[0].value for c in CASES])
def test_event_json_matches_contract_and_backend(state, seats, hold):
    ev = _event(state, seats, hold)
    body = json.loads(ev.to_json())
    sid, seid = ev.path().split("/")[4], ev.path().split("/")[6]
    assert ev.path() == f"/internal/v1/sessions/101/events/{ev.source_event_id}"
    assert check_contract_48(sid, seid, body) == []
    assert backend_reject_field(sid, seid, body) is None
    if state is LocationState.UNAVAILABLE:
        assert body["seatCandidates"] is None and "seatCandidates" in body
    if state is LocationState.HOLD:
        assert body["seatCandidates"] == []
    assert "status" not in body and "fieldResult" not in body


def test_event_bytes_deterministic_for_same_revision():
    ev = _event(*CASES[0])
    assert ev.to_json() == ev.to_json()
    assert json.loads(ev.to_json())["revision"] == 1


@pytest.mark.parametrize("state,seats,hold", [
    (LocationState.UNAVAILABLE, (), None),
    (LocationState.HOLD, None, HoldReason.FEW_SENSORS),
    (LocationState.CONFIRMED, (), None),
    (LocationState.PRESUMED_CONNECTED, None, None),
])
def test_contract_rejects_wrong_seat_candidate_shape(state, seats, hold):
    with pytest.raises(ContractViolation):
        _event(state, seats, hold)


def test_contract_rejects_revision_out_of_db_range():
    with pytest.raises(ContractViolation):
        _event(*CASES[0], revision=0)
    with pytest.raises(ContractViolation):
        _event(*CASES[0], revision=2**31)


def test_backend_copy_is_not_stale():
    """backend_dto 사본이 백엔드 원본 규칙과 어긋나지 않았는지(문자열 존재 확인)."""
    assert check_backend_source() == []


def test_non_numeric_session_room_would_be_rejected_by_backend():
    """백엔드는 sessionId·roomId 를 숫자 ID 로만 받는다. 정적 문맥에 숫자가 아닌 ID 를 쓰면 전송이 400 이 된다."""
    ev = _event(*CASES[0], session="sess-a", room="room-27")
    body = json.loads(ev.to_json())
    assert backend_reject_field("sess-a", ev.source_event_id, body) == "sessionId"
    assert backend_reject_field("101", ev.source_event_id, body) == "roomId"
