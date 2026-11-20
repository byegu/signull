"""보정 결과 저장소: 버전 맵 파일 + 고사실·배치버전별 활성 기록(S15P31B104-240, 08 문서 §6).

폴더(`GLASSPIPE_CALIB_DIR`, 기본 `<GLASSPIPE_STATE_DIR>/calibration`, 분석기 쓰기 볼륨)
- `fpmap/<fpmap_id>.json`: 서버가 학습한 맵(불변. 같은 ID 로 다시 쓰지 않는다).
- `sessions/<calib_id>/`: 보정 세션 기록(`rows.csv` 관측 — 토큰 없음, `labels.json`, `report.json`).
- `active.json`: `{"schema": "calib-active-1", "rooms": {"<roomId>@<layoutVersion>": {room_id, layout_version,
  active: {fpmap_id, file_sha256, activated_at_ms, calib_id, by} | null, history: [이전 active …(오래된 것 먼저)]}}}`.
  쓰기는 임시 파일 → fsync → `os.replace`(원자적 교체). 읽기 실패·형식 오류는 빈 기록으로 보고 status 에 남긴다.

활성 = 그 (고사실, 배치버전)의 분석기 세션 문맥 `fpmap_id` 를 이 맵으로 바꾼다(엔진이 같은 루프에서 맵을 다시 읽음).
롤백 = history 의 마지막을 다시 활성. history 가 비면 활성 없음(= 기존 설정 GLASSPIPE_FPMAP_ID·매핑 파일로 돌아감).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from glasspipe.contract import FpmapValidationError
from glasspipe.locate.fpmap import dump_doc, file_sha256, load_fpmap

ACTIVE_SCHEMA = "calib-active-1"
_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
HISTORY_MAX = 20


def room_key(room_id: str, layout_version: int) -> str:
    return f"{room_id}@{int(layout_version)}"


def _atomic_write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class StoreError(ValueError):
    """저장소 요청 오류(없는 맵·형식 불일치 등)."""


class CalibrationStore:
    """맵 파일·활성 기록. 스레드 안전(내부 잠금). 엔진은 `lookup` 만 자주 부른다(메모리 사본)."""

    def __init__(self, root: Path, wall_ms=lambda: int(time.time() * 1000)):
        self.root = Path(root)
        self._wall_ms = wall_ms
        self._lock = threading.Lock()
        self.fpmap_dir = self.root / "fpmap"
        self.sessions_dir = self.root / "sessions"
        self.active_path = self.root / "active.json"
        self.load_error: str | None = None
        self._rooms: dict[str, dict] = {}
        self.version = 0     # 활성 기록이 바뀔 때마다 1 증가(엔진 문맥 갱신 판단용)
        self._load()

    # ------------------------------------------------------------ 기록 읽기·쓰기

    def _load(self) -> None:
        if not self.active_path.is_file():
            return
        try:
            doc = json.loads(self.active_path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) or doc.get("schema") != ACTIVE_SCHEMA or not isinstance(doc.get("rooms"), dict):
                raise ValueError("schema")
            self._rooms = doc["rooms"]
        except (OSError, ValueError) as e:
            self.load_error = f"active.json 을 읽지 못함({e.__class__.__name__}) — 활성 보정 없음으로 동작"
            self._rooms = {}

    def _save(self) -> None:
        body = {"schema": ACTIVE_SCHEMA, "updated_at_ms": self._wall_ms(), "rooms": self._rooms}
        _atomic_write(self.active_path, (json.dumps(body, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        self.version += 1

    # ------------------------------------------------------------ 맵 파일

    def fpmap_path(self, fpmap_id: str) -> Path | None:
        if not fpmap_id or not _ID_RE.match(fpmap_id):
            return None
        return self.fpmap_dir / f"{fpmap_id}.json"

    def write_fpmap(self, doc: dict) -> tuple[Path, str]:
        """새 맵 파일(불변). 같은 ID 가 있으면 StoreError. (경로, 파일 sha256)."""
        p = self.fpmap_path(doc["fpmap_id"])
        if p is None:
            raise StoreError("fpmap_id 형식 오류")
        if p.exists():
            raise StoreError(f"이미 있는 맵 ID: {doc['fpmap_id']}")
        _atomic_write(p, dump_doc(doc).encode("utf-8"))
        return p, file_sha256(p)

    # ------------------------------------------------------------ 활성·롤백

    def lookup(self, room_id: str, layout_version: int | None) -> dict | None:
        """활성 맵 `{fpmap_id, file_sha256, …}` 또는 None."""
        if layout_version is None:
            return None
        with self._lock:
            e = self._rooms.get(room_key(room_id, layout_version))
            return dict(e["active"]) if e and e.get("active") else None

    def activate(self, room_id: str, layout_version: int, fpmap_id: str, *, calib_id: str | None = None,
                 by: str = "api") -> dict:
        """맵을 검증(파일·해시·고사실·배치버전)한 뒤 활성. 이전 활성은 history 로."""
        p = self.fpmap_path(fpmap_id)
        if p is None or not p.is_file():
            raise StoreError(f"맵 파일이 없습니다: {fpmap_id}")
        try:
            fm = load_fpmap(p)
        except FpmapValidationError as e:
            raise StoreError(f"맵 검증 실패: {e}") from None
        if fm.room_id != str(room_id) or fm.layout_version != int(layout_version):
            raise StoreError(f"맵의 고사실·배치버전({fm.room_id}@{fm.layout_version})이 요청과 다릅니다")
        entry = {"fpmap_id": fpmap_id, "file_sha256": file_sha256(p), "activated_at_ms": self._wall_ms(),
                 "calib_id": calib_id, "by": by}
        with self._lock:
            k = room_key(room_id, layout_version)
            e = self._rooms.setdefault(k, {"room_id": str(room_id), "layout_version": int(layout_version),
                                           "active": None, "history": []})
            if e.get("active") and e["active"].get("fpmap_id") == fpmap_id:
                return dict(e["active"])
            if e.get("active"):
                e["history"] = (e.get("history") or []) + [e["active"]]
                e["history"] = e["history"][-HISTORY_MAX:]
            e["active"] = entry
            self._save()
        return dict(entry)

    def rollback(self, room_id: str, layout_version: int) -> dict | None:
        """직전 활성으로 되돌린다. 돌아간 활성(없으면 None = 기존 설정 맵 사용)."""
        with self._lock:
            e = self._rooms.get(room_key(room_id, layout_version))
            if e is None or (not e.get("active") and not e.get("history")):
                raise StoreError("되돌릴 활성 기록이 없습니다")
            hist = e.get("history") or []
            prev = hist.pop() if hist else None
            if prev is not None:
                prev = dict(prev, activated_at_ms=self._wall_ms(), by="rollback")
            e["history"], e["active"] = hist, prev
            self._save()
            return dict(prev) if prev else None

    def status(self) -> dict:
        with self._lock:
            return {"root": str(self.root), "load_error": self.load_error, "version": self.version,
                    "rooms": {k: {"active": v.get("active"), "history": [h.get("fpmap_id") for h in v.get("history") or []]}
                              for k, v in self._rooms.items()}}
