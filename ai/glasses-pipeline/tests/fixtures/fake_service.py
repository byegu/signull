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
            elif sid not in self.sessions:
                status = 404
            elif str(body["roomId"]) != str(self.sessions[sid]["room_id"]):
                status, field_ = 400, "roomId"
            elif self.sessions[sid].get("state", "RUNNING") not in ("STARTING", "RUNNING", "STOPPING"):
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
