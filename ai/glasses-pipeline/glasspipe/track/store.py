"""트랙 상태 SQLite 저장소. 재시작 뒤 같은 (room_session_id, src_key) 는 같은 track_id·revision 을 이어 쓴다(01 문서 §4.9, §5).

- 파일: `<GLASSPIPE_STATE_DIR>/tracks.sqlite3`(WAL). 경로 None 이면 메모리(시험·개발용, 재시작 복원 없음).
- `tracks`: 만료되지 않은 트랙은 키당 1개(부분 UNIQUE). 만료 행은 기록으로 남긴다(같은 키 재등장 = 새 행).
- `alert_state`: 트랙이 있는 키의 AlertTracker 상태(JSON). 트랙 없는 송신원의 투표는 저장하지 않는다(재시작 시 초기화).
- src_key 는 이 로컬 파일에만 저장하고 로그·사건에 내보내지 않는다.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from glasspipe.contract import AlertState, Track

DB_NAME = "tracks.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
  track_id TEXT PRIMARY KEY,
  room_session_id TEXT NOT NULL,
  src_key TEXT NOT NULL,
  session_id TEXT NOT NULL,
  room_id TEXT NOT NULL,
  created_ms INTEGER NOT NULL,
  first_obs_ms INTEGER NOT NULL,
  last_obs_ms INTEGER NOT NULL,
  alert_state TEXT NOT NULL,
  alert_started_ms INTEGER,
  max_raw_score REAL,
  revision INTEGER NOT NULL,
  expired INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS tracks_live_key ON tracks(room_session_id, src_key) WHERE expired = 0;
CREATE TABLE IF NOT EXISTS alert_state (
  room_session_id TEXT NOT NULL,
  src_key TEXT NOT NULL,
  state TEXT NOT NULL,
  PRIMARY KEY (room_session_id, src_key)
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

_COLS = ("track_id", "room_session_id", "src_key", "session_id", "room_id", "created_ms", "first_obs_ms",
         "last_obs_ms", "alert_state", "alert_started_ms", "max_raw_score", "revision", "expired")


class TrackStore:
    """단일 프로세스 전용. 엔진 스레드에서 쓰되 health 조회 등을 위해 잠금으로 보호한다."""

    def __init__(self, state_dir: Path | None):
        self.path = None if state_dir is None else Path(state_dir) / DB_NAME
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(":memory:" if self.path is None else str(self.path), check_same_thread=False,
                                   isolation_level=None)
        if self.path is not None:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ------------------------------------------------------------ 읽기
    def live_tracks(self) -> list[Track]:
        with self._lock:
            rows = self._db.execute(f"SELECT {','.join(_COLS)} FROM tracks WHERE expired = 0").fetchall()
        return [_row_to_track(r) for r in rows]

    def alert_states(self) -> dict[tuple[str, str], dict]:
        with self._lock:
            rows = self._db.execute("SELECT room_session_id, src_key, state FROM alert_state").fetchall()
        return {(a, b): json.loads(s) for a, b, s in rows}

    def get(self, track_id: str) -> Track | None:
        with self._lock:
            r = self._db.execute(f"SELECT {','.join(_COLS)} FROM tracks WHERE track_id = ?", (track_id,)).fetchone()
        return None if r is None else _row_to_track(r)

    # ------------------------------------------------------------ 쓰기(한 트랜잭션)
    def write(self, tracks: list[Track], alert_upserts: dict[tuple[str, str], dict],
              alert_deletes: list[tuple[str, str]]) -> None:
        if not tracks and not alert_upserts and not alert_deletes:
            return
        with self._lock:
            c = self._db
            c.execute("BEGIN IMMEDIATE")
            try:
                for t in tracks:
                    old = c.execute("SELECT revision FROM tracks WHERE track_id = ?", (t.track_id,)).fetchone()
                    if old is not None and int(old[0]) > t.revision:
                        raise RuntimeError("revision must not decrease")
                    c.execute(f"INSERT OR REPLACE INTO tracks ({','.join(_COLS)}) VALUES ({','.join('?' * len(_COLS))})",
                              _track_to_row(t))
                for (rs, sk), st in alert_upserts.items():
                    c.execute("INSERT OR REPLACE INTO alert_state VALUES (?,?,?)", (rs, sk, json.dumps(st)))
                for rs, sk in alert_deletes:
                    c.execute("DELETE FROM alert_state WHERE room_session_id = ? AND src_key = ?", (rs, sk))
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise


def _track_to_row(t: Track) -> tuple:
    return (t.track_id, t.room_session_id, t.src_key, t.session_id, t.room_id, t.created_ms, t.first_obs_ms,
            t.last_obs_ms, t.alert_state.value, t.alert_started_ms, t.max_raw_score, t.revision, int(t.expired))


def _row_to_track(r) -> Track:
    d = dict(zip(_COLS, r))
    d["alert_state"] = AlertState(d["alert_state"])
    d["expired"] = bool(d["expired"])
    return Track(**d)
