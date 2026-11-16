"""백엔드 사건 콜백 본문 검증 규칙의 파이썬 사본(비교용).

원본: backend/src/main/java/com/signull/service/event/internal/AnalysisEventCallbackService.java `parse()`·`apply()`.
원본이 바뀌면 `check_backend_source()` 가 핵심 문자열이 사라졌는지 알려 준다(사본이 낡았는지 확인용).
01 §4.8 계약 확인(`check_contract_48`)은 백엔드보다 엄격하다(analysis 하위 키까지 본다).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

BACKEND_SERVICE = (Path(__file__).resolve().parents[4] / "backend/src/main/java/com/signull/service/event/internal"
                   / "AnalysisEventCallbackService.java")
SEVERITY = {"INFO", "SUSPICIOUS", "HIGH"}
ISO_MS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
TRACK_RE = re.compile(r"^trk-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
TOKEN_RE = re.compile(r"\b[0-9a-f]{16}\b")


def _id(text) -> int | None:
    """ListQuery.id 등가: 양의 10진 정수 문자열."""
    if not isinstance(text, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", text):
        return None
    return int(text)


def _text(body: dict, field: str, mx: int) -> str | None:
    v = body.get(field)
    if not isinstance(v, str) or not v.strip() or len(v) > mx or "\x00" in v:
        return None
    return v


def _instant(body: dict, field: str):
    v = _text(body, field, 64)
    if v is None:
        return None
    try:
        return dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


def backend_reject_field(session_id: str, source_event_id: str, body) -> str | None:
    """백엔드가 400 으로 거부할 필드 이름(통과면 None). 404/409(세션 상태)는 여기서 보지 않는다."""
    if _id(session_id) is None:
        return "sessionId"
    if not source_event_id or not source_event_id.strip() or len(source_event_id) > 100 \
            or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in source_event_id):
        return "sourceEventId"
    if not isinstance(body, dict):
        return "body"
    if "status" in body:
        return "status"
    if "fieldResult" in body:
        return "fieldResult"
    v = body.get("schemaVersion")
    if not isinstance(v, int) or isinstance(v, bool) or v != 1:
        return "schemaVersion"
    r = body.get("revision")
    if not isinstance(r, int) or isinstance(r, bool) or not (1 <= r <= 2**31 - 1):
        return "revision"
    if _id(_text(body, "roomId", 20)) is None:
        return "roomId"
    if _text(body, "severity", 20) not in SEVERITY:
        return "severity"
    if _text(body, "signalKey", 128) is None:
        return "signalKey"
    first, last = _instant(body, "firstObservedAt"), _instant(body, "lastObservedAt")
    if first is None:
        return "firstObservedAt"
    if last is None or last < first:
        return "lastObservedAt"
    if "seatCandidates" not in body:
        return "seatCandidates"
    seats = body["seatCandidates"]
    if seats is not None and not (isinstance(seats, list) and all(isinstance(s, dict) for s in seats)):
        return "seatCandidates"
    m = body.get("message")
    if m is not None and not isinstance(m, str):
        return "message"
    if not isinstance(body.get("analysis"), dict):
        return "analysis"
    return None


def check_contract_48(path_session: str, path_source: str, body: dict) -> list[str]:
    """01 §4.8 + gp-1 events.py 규칙 위반 목록(빈 목록 = 일치)."""
    errs: list[str] = []
    want_top = {"schemaVersion", "revision", "roomId", "severity", "signalKey", "firstObservedAt", "lastObservedAt",
                "seatCandidates", "message", "analysis"}
    if set(body) != want_top:
        errs.append(f"최상위 키 차이: 추가 {sorted(set(body) - want_top)} 누락 {sorted(want_top - set(body))}")
    if body.get("schemaVersion") != 1:
        errs.append("schemaVersion != 1")
    if "status" in body:
        errs.append("status 를 보내면 안 됨")
    if not TRACK_RE.match(path_source or ""):
        errs.append("sourceEventId 가 trk-<UUIDv4> 형식이 아님")
    if body.get("signalKey") != "ble:" + (path_source or ""):
        errs.append("signalKey != 'ble:'+sourceEventId")
    for f in ("firstObservedAt", "lastObservedAt"):
        if not isinstance(body.get(f), str) or not ISO_MS_RE.match(body[f]):
            errs.append(f"{f} 가 ISO8601 UTC 밀리초(...Z)가 아님")
    if body.get("severity") not in SEVERITY:
        errs.append("severity 허용값 밖")
    a = body.get("analysis") or {}
    if a.get("pipeline") != "gp-1":
        errs.append("analysis.pipeline != gp-1")
    if a.get("dataKind") not in ("LIVE", "REPLAY", "SYNTHETIC"):
        errs.append("analysis.dataKind 허용값 밖")
    if not isinstance(a.get("claims"), str) or "부정행위" not in a.get("claims", ""):
        errs.append("analysis.claims 주장 범위 문구 없음")
    d = a.get("detection") or {}
    if d.get("scoreType") != "uncalibrated_lgbm_prob" and d.get("modelId") not in ("dev-fake",):
        errs.append("analysis.detection.scoreType != uncalibrated_lgbm_prob")
    for k in ("modelId", "bundleId"):
        if not isinstance(d.get(k), str) or not d.get(k):
            errs.append(f"analysis.detection.{k} 없음")
    loc = a.get("location") or {}
    st = loc.get("state")
    if st not in ("CONFIRMED", "HOLD", "PRESUMED_CONNECTED", "UNAVAILABLE"):
        errs.append("analysis.location.state 허용값 밖")
    if loc.get("posteriorType") != "hmm_seat_posterior_uncalibrated":
        errs.append("analysis.location.posteriorType 다름")
    sc = body.get("seatCandidates", "missing")
    if st == "UNAVAILABLE" and sc is not None:
        errs.append("UNAVAILABLE 인데 seatCandidates != null")
    if st == "HOLD" and sc != []:
        errs.append("HOLD 인데 seatCandidates != []")
    if st in ("CONFIRMED", "PRESUMED_CONNECTED") and not (isinstance(sc, list) and len(sc) >= 1):
        errs.append(f"{st} 인데 seatCandidates 비어 있음")
    if st == "HOLD" and not loc.get("holdReason"):
        errs.append("HOLD 인데 holdReason 없음")
    if isinstance(sc, list):
        for c in sc:
            if set(c) != {"seatId", "seatLabel", "score"} or not isinstance(c.get("score"), (int, float)):
                errs.append("seatCandidates 원소 형식 다름")
                break
    return errs


def check_backend_source() -> list[str]:
    """백엔드 원본에 이 사본이 기대하는 규칙 문자열이 그대로 있는지(낡은 사본 경고)."""
    if not BACKEND_SERVICE.exists():
        return [f"백엔드 원본 없음: {BACKEND_SERVICE}"]
    src = BACKEND_SERVICE.read_text(encoding="utf-8")
    want = ['body.has("status")', 'body.has("fieldResult")', 'asLong() != 1', 'text(body, "roomId", 20)',
            'text(body, "severity", 20)', 'text(body, "signalKey", 128)', 'if (!body.has("seatCandidates"))',
            'sourceEventId.length() > 100', 'Set.of("INFO", "SUSPICIOUS", "HIGH")']
    return [f"백엔드 원본에서 규칙 문자열을 찾지 못함: {w}" for w in want if w not in src]
