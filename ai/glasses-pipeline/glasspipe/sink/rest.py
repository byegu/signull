"""사건 REST 전송(I4): `PUT {base}/internal/v1/sessions/{sessionId}/events/{sourceEventId}`.

응답 처리(01 §4.11 + I4-BE 구현 응답):
- 2xx → 완료. 본문 `data.outcome`(CREATED|UPDATED|DUPLICATE|REVISION_CONFLICT_IGNORED|STALE_IGNORED|SUPPRESSED_MANUAL)을 센다.
- 400(INVALID_REQUEST)·409(SESSION_STATE_CONFLICT)·기타 4xx → 재시도 안 함, 이유 코드만 로그.
- 401 → 재시도 안 함, sink 미준비(`sink_auth_failed_401`) — 다음 성공 전까지 /readyz 503.
- 404(세션 없음) → 제한 횟수(기본 5)만 백오프 재시도.
- 408·429·5xx·연결 실패·타임아웃 → 1 s→60 s 지수 백오프 재시도(키마다 최신 1건만 유지).
토큰은 Authorization 헤더에만 쓰고 로그·통계·예외 메시지에 넣지 않는다.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from pathlib import Path

from .outbox import SendResult, ThrottledOutbox, _Entry

_RETRY_4XX = {408, 429}


class RestEventSink(ThrottledOutbox):
    """`EventSink` 구현(REST)."""

    def __init__(self, base_url: str, token: str | None, *, timeout_s: float = 10.0, state_dir: Path | None = None,
                 **kw):
        if not base_url:
            raise ValueError("base_url 필요")
        self.base_url = base_url.rstrip("/")
        self._token = token
        self.timeout_s = timeout_s
        super().__init__(state_dir=state_dir, name="rest-sink", **kw)

    def __repr__(self) -> str:
        return f"RestEventSink(base_url={self.base_url!r}, token={'***' if self._token else None})"

    def _status(self, code: int) -> None:
        k = str(code)
        self._http_status[k] = self._http_status.get(k, 0) + 1

    def _deliver(self, entry: _Entry) -> tuple[str, str | None]:
        headers = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        req = urllib.request.Request(self.base_url + entry.path, data=entry.body.encode("utf-8"), headers=headers,
                                     method="PUT")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                code = resp.status
                raw = resp.read(65536)
        except urllib.error.HTTPError as e:
            code = e.code
            try:
                raw = e.read(4096)
            except Exception:  # noqa: BLE001
                raw = b""
            finally:
                e.close()
        except (socket.timeout, TimeoutError):
            with self._cv:
                self._inc("timeouts")
            return SendResult.RETRY, "timeout"
        except (urllib.error.URLError, OSError) as e:
            with self._cv:
                self._inc("network_errors")
            reason = getattr(e, "reason", e)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                with self._cv:
                    self._inc("timeouts")
                return SendResult.RETRY, "timeout"
            return SendResult.RETRY, f"network:{reason.__class__.__name__}"
        with self._cv:
            self._status(code)
        code_txt = _error_code(raw)
        if 200 <= code < 300:
            outcome = _outcome(raw)
            if outcome:
                with self._cv:
                    self._outcomes[outcome] = self._outcomes.get(outcome, 0) + 1
            return SendResult.OK, None
        detail = f"http_{code}" + (f":{code_txt}" if code_txt else "")
        if code == 401:
            return SendResult.AUTH, detail
        if code == 404:
            return SendResult.RETRY_404, detail
        if code >= 500 or code in _RETRY_4XX:
            return SendResult.RETRY, detail
        return SendResult.DROP, detail


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError):
        return None


def _outcome(raw: bytes) -> str | None:
    d = _json(raw)
    if isinstance(d, dict) and isinstance(d.get("data"), dict):
        o = d["data"].get("outcome")
        if isinstance(o, str) and o.isupper() and len(o) <= 64:
            return o
    return None


def _error_code(raw: bytes) -> str | None:
    """오류 본문에서 짧은 코드(예: INVALID_REQUEST)만 뽑는다. 본문 원문은 남기지 않는다."""
    d = _json(raw)
    if not isinstance(d, dict):
        return None
    for c in (d.get("code"), (d.get("error") or {}).get("code") if isinstance(d.get("error"), dict) else None,
              d.get("error") if isinstance(d.get("error"), str) else None):
        if isinstance(c, str) and c.replace("_", "").isalnum() and len(c) <= 64:
            return c
    return None
