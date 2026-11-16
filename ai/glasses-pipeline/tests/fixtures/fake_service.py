"""가짜 서비스 api: `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}` 만 받는다.

백엔드 AnalysisEventCallbackService 의 결과 규칙을 흉내 낸다(사본: backend_dto.py).
- 400: 본문 검증 실패(필드 이름을 `field` 로), 401: Bearer 토큰 불일치, 404: 모르는 세션, 409: 진행 중 아님.
- 200 outcome: CREATED / UPDATED / DUPLICATE / REVISION_CONFLICT_IGNORED / STALE_IGNORED.
- `fail_next(n, status)` 로 다음 n 건을 일부러 실패시킨다(F14 REST 장애).
요청 기록에는 Authorization 값을 남기지 않는다.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

from .backend_dto import backend_reject_field

PATH_RE = re.compile(r"^/internal/v1/sessions/([^/]+)/events/([^/]+)$")
ACTIVE_ROOMS_PATH = "/internal/v1/analysis/active-rooms"
ACTIVE_STATES = ("STARTING", "RUNNING", "STOPPING")


@dataclass
class SessionRow:
    """exam_room_session 한 행(가짜 DB). snapshot = config_snapshot(JSON dict 또는 None)."""

    session_id: int
    room_id: int
    state: str = "RUNNING"
    data_kind: str = "LIVE"
    snapshot: dict | None = None
    started_at: str | None = "2027-01-15T08:00:00Z"


def active_rooms_doc(rows: list[SessionRow], sensor_nodes: dict[int, list[tuple[str, dict | None]]],
                     now_iso: str = "2027-01-15T08:00:00Z") -> dict:
    """백엔드 ActiveRoomsService.list() + ApiResponse.of 와 같은 모양의 응답(계약 ar-1).

    규칙 사본(ActiveRoomsService.java):
    - 대상 state IN (STARTING, RUNNING, STOPPING), session_id 오름차순. ID 는 문자열.
    - layoutVersion = snapshot.layoutVersion 이 정수면 그 값, 아니면 null(키는 남음, Jackson 기본 null 포함).
    - sensors: snapshot.sensors 가 배열이면 그것(nodeUid 문자열·비어 있지 않은 것만, enabled = enabled 불리언 →
      없으면 placement.enabled 불리언 → 둘 다 없으면 true), 아니면 sensor_node(exam_room_id)의
      placement_json.enabled == true 만 true. nodeUid 오름차순.
    - version = 정렬된 rooms 의 JSON sha256(내용이 같으면 같은 값, generatedAt 미포함).
    """
    import hashlib

    rooms = []
    for r in sorted((r for r in rows if r.state in ACTIVE_STATES), key=lambda r: r.session_id):
        snap = r.snapshot or {}
        lv = snap.get("layoutVersion")
        lv = lv if isinstance(lv, int) and not isinstance(lv, bool) and -2**31 <= lv < 2**31 else None
        ss = snap.get("sensors")
        sensors = []
        if isinstance(ss, list):
            for n in ss:
                n = n if isinstance(n, dict) else {}
                uid = n.get("nodeUid")
                if not isinstance(uid, str) or not uid.strip():
                    continue
                en = n.get("enabled") if isinstance(n.get("enabled"), bool) else \
                    (n.get("placement") or {}).get("enabled") if isinstance(n.get("placement"), dict) else None
                sensors.append({"nodeUid": uid, "enabled": en if isinstance(en, bool) else True})
        else:
            for uid, placement in sensor_nodes.get(r.room_id, []):
                sensors.append({"nodeUid": uid, "enabled": (placement or {}).get("enabled") is True})
        sensors.sort(key=lambda x: x["nodeUid"])
        rooms.append({"sessionId": str(r.session_id), "roomId": str(r.room_id), "state": r.state,
                      "dataKind": r.data_kind, "layoutVersion": lv, "sensors": sensors, "startedAt": r.started_at})
    version = hashlib.sha256(json.dumps(rooms, separators=(",", ":")).encode()).hexdigest()
    return {"data": {"version": version, "generatedAt": now_iso, "rooms": rooms},
            "meta": {"requestId": "req-v1", "serverTime": now_iso}}


@dataclass
class Req:
    t: float
    method: str
    path: str
    session_id: str | None
    source_event_id: str | None
    auth_ok: bool
    body_text: str
    body: object
    status: int
    outcome: str | None
    reject_field: str | None = None


@dataclass
class FakeService:
    token: str = "test-token"
    sessions: dict = field(default_factory=dict)  # session_id(str) -> {"room_id": str, "state": "RUNNING"}
    host: str = "127.0.0.1"

    def __post_init__(self):
        self.requests: list[Req] = []
        self.store: dict[tuple[str, str], tuple[int, str]] = {}  # (sid, seid) -> (revision, canonical body)
        self._fail: list[int] = []
        self.rows: list[SessionRow] = []
        self.sensor_nodes: dict[int, list[tuple[str, dict | None]]] = {}
        self.active_rooms_status: int | None = None  # None = 정상, 그 밖 = 그 HTTP 상태로 실패
        self.active_rooms_raw: bytes | None = None   # 형식 오류 응답 주입
        self.active_rooms_gets = 0
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        svc = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_PUT(self):
                svc._handle(self)

            def do_POST(self):
                svc._handle(self)

            def do_GET(self):
                svc._handle(self)

        self._srv = ThreadingHTTPServer((self.host, 0), H)
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.base_url = f"http://{self.host}:{self.port}"
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._srv.shutdown()
        self._srv.server_close()

    def fail_next(self, n: int, status: int = 503) -> None:
        with self._lock:
            self._fail.extend([status] * n)

    def _reply(self, h, status: int, obj: dict) -> None:
        data = json.dumps(obj).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def _handle(self, h) -> None:
        n = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(n) if n else b""
        text = raw.decode("utf-8", "replace")
        try:
            body = json.loads(text) if text else None
        except ValueError:
            body = None
        m = PATH_RE.match(h.path)
        sid = unquote(m.group(1)) if m else None
        seid = unquote(m.group(2)) if m else None
        auth_ok = h.headers.get("Authorization") == f"Bearer {self.token}"
        if h.command == "GET" and h.path.split("?")[0] == ACTIVE_ROOMS_PATH:
            self._active_rooms(h, auth_ok)
            return
        status, outcome, field_ = 200, None, None
        with self._lock:
            forced = self._fail.pop(0) if self._fail else None
        if h.command != "PUT" or not m:
            status = 404
        elif forced is not None:
            status = forced
        elif not auth_ok:
            status = 401
        else:
            field_ = backend_reject_field(sid, seid, body)
            if field_ is not None:
                status = 400
            elif self._session(sid) is None:
                status = 404
            elif str(body["roomId"]) != str(self._session(sid)["room_id"]):
                status, field_ = 400, "roomId"
            elif self._session(sid).get("state", "RUNNING") not in ACTIVE_STATES:
                status = 409
            else:
                canon = json.dumps({k: body[k] for k in body if k != "revision"}, sort_keys=True)
                key = (sid, seid)
                with self._lock:
                    cur = self.store.get(key)
                    rev = body["revision"]
                    if cur is None:
                        self.store[key] = (rev, canon)
                        outcome = "CREATED"
                    elif rev < cur[0]:
                        outcome = "STALE_IGNORED"
                    elif rev == cur[0]:
                        outcome = "DUPLICATE" if canon == cur[1] else "REVISION_CONFLICT_IGNORED"
                    else:
                        self.store[key] = (rev, canon)
                        outcome = "UPDATED"
        rec = Req(time.time(), h.command, h.path, sid, seid, auth_ok, text, body, status, outcome, field_)
        with self._cond:
            self.requests.append(rec)
            self._cond.notify_all()
        if status == 200:
            self._reply(h, 200, {"data": {"outcome": outcome, "applied": outcome in ("CREATED", "UPDATED"),
                                          "revision": self.store[(sid, seid)][0]}})
        elif status == 400:
            self._reply(h, 400, {"code": "INVALID_REQUEST", "details": {"field": field_}})
        else:
            self._reply(h, status, {"code": "ERR"})

    def _session(self, sid: str):
        if sid in self.sessions:
            return self.sessions[sid]
        for r in self.rows:
            if str(r.session_id) == sid:
                return {"room_id": str(r.room_id), "state": r.state}
        return None

    def _active_rooms(self, h, auth_ok: bool) -> None:
        with self._lock:
            self.active_rooms_gets += 1
            st, raw = self.active_rooms_status, self.active_rooms_raw
            doc = active_rooms_doc(list(self.rows), dict(self.sensor_nodes))
        if not auth_ok:
            return self._reply(h, 401, {"code": "UNAUTHORIZED"})
        if st is not None:
            return self._reply(h, st, {"code": "ERR"})
        if raw is not None:
            h.send_response(200)
            h.send_header("Content-Type", "application/json")
            h.send_header("Content-Length", str(len(raw)))
            h.end_headers()
            h.wfile.write(raw)
            return
        self._reply(h, 200, doc)

    def set_rows(self, rows: list[SessionRow]) -> str:
        """활성 목록 교체. 반환 = 새 version."""
        with self._lock:
            self.rows = list(rows)
            return active_rooms_doc(self.rows, self.sensor_nodes)["data"]["version"]

    # -------- 조회 도우미
    def ok_requests(self) -> list[Req]:
        with self._lock:
            return [r for r in self.requests if r.status == 200]

    def wait_for(self, pred, timeout: float = 30.0) -> bool:
        end = time.monotonic() + timeout
        with self._cond:
            while not pred(list(self.requests)):
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(left)
            return True

    def events_by_source(self) -> dict[str, list[Req]]:
        out: dict[str, list[Req]] = {}
        for r in self.ok_requests():
            out.setdefault(r.source_event_id, []).append(r)
        return out
