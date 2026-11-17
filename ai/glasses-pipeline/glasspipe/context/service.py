"""서비스 조회 API 세션 문맥 제공자(계약 ar-1, 03-context-linkage §4 안 B).

`GET {base}/internal/v1/analysis/active-rooms` 를 백그라운드 스레드가 `poll_s`(기본 5 s)마다 부른다.
- 응답 `data.version` 이 직전과 같으면 아무것도 바꾸지 않는다.
- rooms → RoomContext(session_id, room_id, sensor_uids = enabled nodeUid, layout_version, data_kind, fpmap_id = 설정).
  fpmap 은 API 가 모르므로 고사실별 매핑(roomId → fpmapId) → 전역 GLASSPIPE_FPMAP_ID 순으로 채운다.
- 라우팅은 observer_id(= nodeUid) 로 정한다. gateway_id 는 보지 않는다(node_uid UNIQUE 전제). 같은 nodeUid 가 두 고사실에
  나오면 그 수신기는 라우팅하지 않고 센다(`ambiguous_sensors`).
- 실패(네트워크·타임아웃·5xx·401·형식 오류)는 직전 목록을 유지하고 센다. 401 은 status `auth_error`.
  연속 실패가 `stale_warn_s` 를 넘으면 status `stale_warning`. 첫 성공 전에는 `context_unsynced: true`. ready 에는 영향 없음.
- 토큰은 Authorization 헤더에만 쓴다(로그·status·repr 에 없음).
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from ..contract.types import DataKind, RoomContext

log = logging.getLogger("glasspipe.context")

ACTIVE_ROOMS_PATH = "/internal/v1/analysis/active-rooms"


class ResponseError(ValueError):
    """응답 형식이 ar-1 과 다르다."""


def _id(v: Any, name: str) -> str:
    if isinstance(v, int) and not isinstance(v, bool):
        v = str(v)
    if not isinstance(v, str) or not v or "/" in v:
        raise ResponseError(f"{name} 형식 오류")
    return v


def parse_active_rooms(doc: Any, fpmap_by_room: dict[str, str] | None = None,
                       default_fpmap: str | None = None) -> tuple[str, list[RoomContext]]:
    """ar-1 응답 본문 → (version, 고사실 문맥 목록)."""
    if not isinstance(doc, dict) or not isinstance(doc.get("data"), dict):
        raise ResponseError("data 객체 없음")
    data = doc["data"]
    version = data.get("version")
    if not isinstance(version, str) or not version:
        raise ResponseError("version 없음")
    rooms_raw = data.get("rooms")
    if not isinstance(rooms_raw, list):
        raise ResponseError("rooms 는 목록")
    out: list[RoomContext] = []
    seen: set[str] = set()
    for i, r in enumerate(rooms_raw):
        if not isinstance(r, dict):
            raise ResponseError(f"rooms[{i}] 는 객체")
        sid, rid = _id(r.get("sessionId"), "sessionId"), _id(r.get("roomId"), "roomId")
        lv = r.get("layoutVersion")
        if lv is not None and (isinstance(lv, bool) or not isinstance(lv, int)):
            raise ResponseError("layoutVersion 은 정수 또는 null")
        try:
            dk = DataKind(r["dataKind"]) if r.get("dataKind") is not None else None
        except ValueError:
            dk = None  # 모르는 값은 미지정으로(관측의 data_kind 를 쓴다)
        sensors = r.get("sensors") or []
        if not isinstance(sensors, list):
            raise ResponseError("sensors 는 목록")
        uids = []
        for s in sensors:
            if isinstance(s, dict) and s.get("enabled") is True and isinstance(s.get("nodeUid"), str) and s["nodeUid"]:
                if s["nodeUid"] not in uids:
                    uids.append(s["nodeUid"])
        ctx = RoomContext(session_id=sid, room_id=rid, sensor_uids=tuple(uids), layout_version=lv,
                          fpmap_id=(fpmap_by_room or {}).get(rid) or default_fpmap, data_kind=dk)
        if ctx.room_session_id in seen:
            raise ResponseError(f"session/room 중복: {ctx.room_session_id}")
        seen.add(ctx.room_session_id)
        out.append(ctx)
    return version, out


class ServiceContextProvider:
    """`ContextProvider` 구현(폴링). `start=False` 로 만들면 `poll_once()` 를 직접 부를 수 있다(시험)."""

    def __init__(self, base_url: str, token: str | None, *, poll_s: float = 5.0, timeout_s: float = 5.0,
                 fpmap_by_room: dict[str, str] | None = None, default_fpmap: str | None = None,
                 stale_warn_s: float = 60.0, start: bool = True):
        self.url = base_url.rstrip("/") + ACTIVE_ROOMS_PATH
        self._token = token
        self.poll_s = poll_s
        self.timeout_s = timeout_s
        self.fpmap_by_room = dict(fpmap_by_room or {})
        self.default_fpmap = default_fpmap
        self.stale_warn_s = stale_warn_s
        self._lock = threading.Lock()
        self._rooms: list[RoomContext] = []
        self._index: dict[str, RoomContext] = {}
        self._ambiguous: set[str] = set()
        self._version: str | None = None
        self._synced = False
        self._auth_error = False
        self._last_error: str | None = None
        self._fail_since: float | None = None
        self._consecutive_failures = 0
        self._last_success_ms: int | None = None
        self._counts: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if start:
            self._thread = threading.Thread(target=self._run, name="glasspipe-context", daemon=True)
            self._thread.start()

    def __repr__(self) -> str:
        return f"ServiceContextProvider(url={self.url!r}, token={'***' if self._token else None})"

    # ------------------------------------------------------------ 폴링

    def _inc(self, k: str) -> None:
        self._counts[k] = self._counts.get(k, 0) + 1

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll_once()
            self._stop.wait(self.poll_s)

    def poll_once(self) -> bool:
        """한 번 조회. 목록이 바뀌었으면 True."""
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = "Bearer " + self._token
        req = urllib.request.Request(self.url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw = resp.read(4 * 1024 * 1024)
            version, rooms = parse_active_rooms(json.loads(raw.decode("utf-8")), self.fpmap_by_room,
                                                self.default_fpmap)
        except urllib.error.HTTPError as e:
            e.close()
            return self._fail(f"http_{e.code}", auth=e.code == 401)
        except (socket.timeout, TimeoutError):
            return self._fail("timeout")
        except (urllib.error.URLError, OSError) as e:
            return self._fail(f"network:{getattr(e, 'reason', e).__class__.__name__}")
        except (ValueError, UnicodeDecodeError) as e:  # JSON·ar-1 형식 오류
            return self._fail("bad_response" if not isinstance(e, ResponseError) else f"bad_response:{e}")
        with self._lock:
            self._inc("polls_ok")
            self._synced = True
            self._auth_error = False
            self._last_error = None
            self._fail_since = None
            self._consecutive_failures = 0
            self._last_success_ms = int(time.time() * 1000)
            if version == self._version:
                self._inc("unchanged")
                return False
            self._set(version, rooms)
            self._inc("changes")
        log.info(json.dumps({"event": "context_changed", "source": "api", "rooms": len(rooms),
                             "room_session_ids": [r.room_session_id for r in rooms]}))
        return True

    def _set(self, version: str, rooms: list[RoomContext]) -> None:
        idx: dict[str, RoomContext] = {}
        amb: set[str] = set()
        for r in rooms:
            for s in r.sensor_uids:
                if s in idx and idx[s] is not r:
                    amb.add(s)
                idx[s] = r
        for s in amb:
            idx.pop(s, None)
        if amb:
            log.warning(json.dumps({"event": "context_ambiguous_sensors", "count": len(amb)}))
        self._rooms, self._index, self._ambiguous, self._version = list(rooms), idx, amb, version

    def _fail(self, reason: str, auth: bool = False) -> bool:
        with self._lock:
            self._inc("polls_failed")
            self._inc("fail_" + reason.split(":", 1)[0])
            self._last_error = reason
            self._consecutive_failures += 1
            if self._fail_since is None:
                self._fail_since = time.monotonic()
            if auth:
                self._auth_error = True
        if self._consecutive_failures in (1, 10) or self._consecutive_failures % 60 == 0:
            log.warning(json.dumps({"event": "context_poll_failed", "reason": reason,
                                    "consecutive": self._consecutive_failures}))
        return False

    # ------------------------------------------------------------ ContextProvider

    def rooms(self) -> list[RoomContext]:
        with self._lock:
            return list(self._rooms)

    def resolve(self, observer_id: str, gateway_id: str) -> RoomContext | None:
        with self._lock:
            return self._index.get(observer_id)

    def maybe_reload(self, force: bool = False) -> bool:  # 엔진 호환(폴링은 스레드가 함)
        return False

    def status(self) -> dict:
        with self._lock:
            failing = round(time.monotonic() - self._fail_since, 1) if self._fail_since is not None else 0.0
            err = None
            if not self._synced:
                err = "context_unsynced" + (f":{self._last_error}" if self._last_error else "")
            elif self._auth_error:
                err = "context_auth_error_401"
            elif failing > self.stale_warn_s:
                err = f"context_stale:{self._last_error}"
            return {"source": "api", "loaded": self._synced, "context_unsynced": not self._synced,
                    "rooms": len(self._rooms), "version": self._version, "error": err,
                    "auth_error": self._auth_error, "last_error": self._last_error,
                    "consecutive_failures": self._consecutive_failures, "failing_for_s": failing,
                    "stale_warning": failing > self.stale_warn_s, "last_success_ms": self._last_success_ms,
                    "ambiguous_sensors": len(self._ambiguous), "poll_s": self.poll_s, "counts": dict(self._counts)}

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.timeout_s + 1)


def load_fpmap_map(path) -> dict[str, str]:
    """GLASSPIPE_FPMAP_MAP_FILE: `{"<roomId>": "<fpmapId>", …}` JSON. 형식 오류는 ConfigError(시작 거부)."""
    from pathlib import Path

    from ..contract.errors import ConfigError

    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ConfigError(f"GLASSPIPE_FPMAP_MAP_FILE 을 읽을 수 없습니다: {e.__class__.__name__}") from None
    if not isinstance(doc, dict) or not all(isinstance(k, str) and k and isinstance(v, str) and v
                                            for k, v in doc.items()):
        raise ConfigError("GLASSPIPE_FPMAP_MAP_FILE 은 {roomId: fpmapId} 문자열 객체")
    return dict(doc)
