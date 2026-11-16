"""정적 설정 파일 세션 문맥 제공자(00-decisions: 명시적으로 설정해야만 동작).

파일 형식(JSON 또는 YAML, 확장자 .yaml/.yml 이면 YAML):

    {"version": 1,
     "rooms": [{"session_id": "101", "room_id": "27",
                "sensor_uids": ["OBS-B01", "OBS-B02"],      # observer_id(node_uid) 목록, 1개 이상
                "gateway_ids": ["gw-room27"],              # 선택. 비면 모든 게이트웨이
                "layout_version": 3, "fpmap_id": "…",      # 선택. 없으면 위치 UNAVAILABLE
                "data_kind": "LIVE"}]}                     # 선택. LIVE|REPLAY|SYNTHETIC

- 파일이 없거나 경로 미설정 → 고사실 0개(처리 대상 없음). not-ready 가 아니며 status 에 표시한다.
- 형식 오류 → 고사실 0개 + status 에 오류 이유(비밀·내용 없음). 이전에 잘 읽은 문맥이 있으면 그것을 유지한다.
- 같은 수신기가 게이트웨이 구분 없이 두 고사실에 배정되면 거부(송신원 혼합 방지).
- 파일 변경(mtime)은 `maybe_reload()` 로 다시 읽는다.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from ..contract.errors import ContextError
from ..contract.types import DataKind, RoomContext

_ALLOWED_ROOM_KEYS = {"session_id", "room_id", "sensor_uids", "gateway_ids", "layout_version", "fpmap_id",
                      "data_kind"}


def _str_list(v: Any, name: str) -> tuple[str, ...]:
    if v is None:
        return ()
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise ContextError(f"{name} 는 비어 있지 않은 문자열 목록")
    if len(set(v)) != len(v):
        raise ContextError(f"{name} 중복")
    return tuple(v)


def _room(d: Any, i: int) -> RoomContext:
    if not isinstance(d, dict):
        raise ContextError(f"rooms[{i}] 는 객체")
    extra = set(d) - _ALLOWED_ROOM_KEYS
    if extra:
        raise ContextError(f"rooms[{i}] 모르는 키: {','.join(sorted(extra))}")
    sid, rid = d.get("session_id"), d.get("room_id")
    # 서비스 ID 는 숫자일 수 있으므로 정수도 문자열로 받는다.
    sid = str(sid) if isinstance(sid, int) and not isinstance(sid, bool) else sid
    rid = str(rid) if isinstance(rid, int) and not isinstance(rid, bool) else rid
    if not isinstance(sid, str) or not sid or "/" in sid:
        raise ContextError(f"rooms[{i}].session_id 형식 오류")
    if not isinstance(rid, str) or not rid or "/" in rid:
        raise ContextError(f"rooms[{i}].room_id 형식 오류")
    sensors = _str_list(d.get("sensor_uids"), f"rooms[{i}].sensor_uids")
    if not sensors:
        raise ContextError(f"rooms[{i}].sensor_uids 는 1개 이상")
    lv = d.get("layout_version")
    if lv is not None and (isinstance(lv, bool) or not isinstance(lv, int)):
        raise ContextError(f"rooms[{i}].layout_version 은 정수")
    fp = d.get("fpmap_id")
    if fp is not None and (not isinstance(fp, str) or not fp):
        raise ContextError(f"rooms[{i}].fpmap_id 는 문자열")
    dk = d.get("data_kind")
    try:
        dk = DataKind(dk) if dk is not None else None
    except ValueError:
        raise ContextError(f"rooms[{i}].data_kind 는 LIVE|REPLAY|SYNTHETIC") from None
    return RoomContext(session_id=sid, room_id=rid, sensor_uids=sensors,
                       gateway_ids=_str_list(d.get("gateway_ids"), f"rooms[{i}].gateway_ids"),
                       layout_version=lv, fpmap_id=fp, data_kind=dk)


def parse_context(doc: Any) -> list[RoomContext]:
    """파싱된 문서 → 고사실 문맥 목록(검증 포함)."""
    if not isinstance(doc, dict):
        raise ContextError("최상위는 객체")
    if doc.get("version", 1) != 1:
        raise ContextError("version 은 1")
    rooms_raw = doc.get("rooms", [])
    if not isinstance(rooms_raw, list):
        raise ContextError("rooms 는 목록")
    rooms = [_room(d, i) for i, d in enumerate(rooms_raw)]
    seen_rs: set[str] = set()
    claims: dict[str, list[RoomContext]] = {}
    for r in rooms:
        if r.room_session_id in seen_rs:
            raise ContextError(f"같은 session/room 중복: {r.room_session_id}")
        seen_rs.add(r.room_session_id)
        for s in r.sensor_uids:
            claims.setdefault(s, []).append(r)
    for s, rs in claims.items():
        for a_i in range(len(rs)):
            for b in rs[a_i + 1:]:
                a = rs[a_i]
                if not a.gateway_ids or not b.gateway_ids or set(a.gateway_ids) & set(b.gateway_ids):
                    raise ContextError(f"수신기 {s} 가 두 고사실에 겹쳐 배정됨({a.room_session_id}, {b.room_session_id})")
    return rooms


def load_context_file(path: Path) -> list[RoomContext]:
    """파일 읽기 + 검증. 실패는 ContextError."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise ContextError(f"문맥 파일을 읽을 수 없습니다: {e.__class__.__name__}") from None
    try:
        if Path(path).suffix.lower() in (".yaml", ".yml"):
            import yaml

            doc = yaml.safe_load(text)
        else:
            doc = json.loads(text)
    except Exception as e:  # noqa: BLE001 - 형식 오류 종류만 남긴다
        raise ContextError(f"문맥 파일 형식 오류: {e.__class__.__name__}") from None
    return parse_context(doc)


class StaticContextProvider:
    """`ContextProvider` 구현. 스레드 안전(수집 스레드가 resolve, 엔진이 rooms 를 부른다)."""

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._rooms: list[RoomContext] = []
        self._index: dict[str, list[RoomContext]] = {}
        self._mtime: float | None = None
        self.error: str | None = None
        self.loaded = False
        self.reloads = 0
        self.maybe_reload(force=True)

    # ------------------------------------------------------------ 로딩

    def _set(self, rooms: list[RoomContext]) -> None:
        idx: dict[str, list[RoomContext]] = {}
        for r in rooms:
            for s in r.sensor_uids:
                idx.setdefault(s, []).append(r)
        with self._lock:
            self._rooms, self._index = list(rooms), idx

    def maybe_reload(self, force: bool = False) -> bool:
        """파일 mtime 이 바뀌었으면 다시 읽는다. 바뀐 것이 반영됐으면 True."""
        if self.path is None:
            self.error = None
            return False
        try:
            mtime = os.stat(self.path).st_mtime
        except OSError:
            if self.loaded or force:
                self._set([])
                self.loaded = False
                self._mtime = None
                self.error = "context_file_missing"
                return True
            return False
        if not force and mtime == self._mtime:
            return False
        self._mtime = mtime
        try:
            rooms = load_context_file(self.path)
        except ContextError as e:
            self.error = str(e)
            if not self.loaded:
                self._set([])
            return False
        self._set(rooms)
        self.loaded = True
        self.error = None
        self.reloads += 1
        return True

    # ------------------------------------------------------------ ContextProvider

    def rooms(self) -> list[RoomContext]:
        with self._lock:
            return list(self._rooms)

    def resolve(self, observer_id: str, gateway_id: str) -> RoomContext | None:
        with self._lock:
            for r in self._index.get(observer_id, ()):
                if not r.gateway_ids or gateway_id in r.gateway_ids:
                    return r
        return None

    def status(self) -> dict:
        with self._lock:
            n = len(self._rooms)
        return {"source": "static_file" if self.path else "none", "path_set": self.path is not None,
                "loaded": self.loaded, "rooms": n, "error": self.error, "reloads": self.reloads}


class EmptyContextProvider(StaticContextProvider):
    """문맥 파일 미설정: 고사실 0개(처리 대상 없음)."""

    def __init__(self):
        super().__init__(None)


def provider_from_config(context_file: Path | None) -> StaticContextProvider:
    return StaticContextProvider(context_file) if context_file else EmptyContextProvider()
