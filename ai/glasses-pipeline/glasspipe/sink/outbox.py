"""사건 송신함(outbox) + 갱신 빈도 제한 + 전송 워커 공통부(I4).

- 키 = (session_id, source_event_id). 키마다 **최신 revision 1건**만 유지한다(이전 미전송분은 대체).
- `submit` 은 막히지 않는다: 잠금 안에서 dict 를 고치고 바로 반환. 실제 전송은 워커 스레드.
- 빈도 제한: 같은 "상태"(`state_fingerprint`)의 갱신은 키마다 `update_interval_s`(기본 10 s)에 1번.
  상태가 바뀌면(위치 상태·자리·severity·경보 시작 등) 즉시 보낸다. 미뤄진 갱신은 버리지 않고 기한이 되면 최신 것을 보낸다.
- 상한: 키 수가 `max_entries` 를 넘으면 가장 오래 기다린 항목을 버리고 센다.
- 낮거나 같은 revision 은 무시(`stale_revision`).
- 종료(`close`): 빈도 제한·백오프를 무시하고 남은 항목을 제한 시간 안에 한 번씩 보내고, 남은 것은 상태 디렉터리에 저장해
  다음 시작 때 다시 읽는다(본문 그대로 저장 — 비밀 없음, 토큰 원문 없음).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..contract.events import OutboundEvent

log = logging.getLogger("glasspipe.sink")

OUTBOX_FILE = "outbox.json"


def state_fingerprint(event: OutboundEvent) -> str:
    """"같은 상태" 판정 키. lastObservedAt·revision·점수·센서 수처럼 매 틱 바뀌는 값은 넣지 않는다."""
    d = event.to_dict()
    det, loc = d["analysis"]["detection"], d["analysis"]["location"]
    seats = None if d["seatCandidates"] is None else [c["seatId"] for c in d["seatCandidates"][:1]]
    return json.dumps([d["severity"], d["roomId"], seats, d["message"], d["analysis"]["dataKind"],
                       det["bundleId"], det["alertStartedAt"], loc["state"], loc["holdReason"], loc["fpmapId"]],
                      ensure_ascii=False, separators=(",", ":"))


@dataclass
class _Entry:
    key: tuple[str, str]
    revision: int
    path: str
    body: str
    fingerprint: str
    not_before: float
    next_attempt: float = 0.0
    attempts: int = 0
    attempts_404: int = 0
    enqueued_at: float = 0.0

    def due(self) -> float:
        return max(self.not_before, self.next_attempt)


@dataclass
class _Sent:
    revision: int
    fingerprint: str
    at: float


class SendResult:
    """전송 1회 결과 분류."""

    OK = "ok"
    DROP = "drop"          # 재시도하지 않고 버림(400·409·기타 4xx)
    AUTH = "auth"          # 401: 버림 + 미준비 표시
    RETRY = "retry"        # 5xx·408·429·네트워크·타임아웃
    RETRY_404 = "retry_404"  # 404: 제한 횟수만 재시도


class ThrottledOutbox:
    """송신함 + 워커 스레드. 하위 클래스가 `_deliver(entry) -> (SendResult, detail)` 를 구현한다."""

    _sent_cap = 20_000

    def __init__(self, *, max_entries: int = 1000, update_interval_s: float = 10.0,
                 backoff_initial_s: float = 1.0, backoff_max_s: float = 60.0, max_404_attempts: int = 5,
                 unready_after_failures: int = 5, state_dir: Path | None = None,
                 clock: Callable[[], float] = time.monotonic, name: str = "sink"):
        self.max_entries = max_entries
        self.update_interval_s = update_interval_s
        self.backoff_initial_s = backoff_initial_s
        self.backoff_max_s = backoff_max_s
        self.max_404_attempts = max_404_attempts
        self.unready_after_failures = unready_after_failures
        self.state_dir = Path(state_dir) if state_dir else None
        self.clock = clock
        self._cv = threading.Condition()
        self._q: dict[tuple[str, str], _Entry] = {}
        self._in_flight: tuple[str, str] | None = None
        self._sent: dict[tuple[str, str], _Sent] = {}
        self._closing = False
        self._stopped = False
        self._auth_failed = False
        self._consecutive_failures = 0
        self._counts: dict[str, int] = {}
        self._http_status: dict[str, int] = {}
        self._outcomes: dict[str, int] = {}
        self._last_success_wall_ms: int | None = None
        self._last_error: str | None = None
        self._restore()
        self._thread = threading.Thread(target=self._run, name=f"glasspipe-{name}", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ 계수

    def _inc(self, k: str, n: int = 1) -> None:
        self._counts[k] = self._counts.get(k, 0) + n

    # ------------------------------------------------------------ EventSink

    @property
    def ready(self) -> bool:
        return self.not_ready_reason is None

    @property
    def not_ready_reason(self) -> str | None:
        if self._stopped or not self._thread.is_alive():
            return "sink_worker_stopped"
        if self._auth_failed:
            return "sink_auth_failed_401"
        if self._consecutive_failures >= self.unready_after_failures:
            return f"sink_consecutive_failures:{self._consecutive_failures}"
        return None

    def submit(self, event: OutboundEvent) -> None:
        """비차단. 같은 키의 대기 항목은 최신 revision 으로 합친다."""
        key = (event.session_id, event.source_event_id)
        body = event.to_json()
        fp = state_fingerprint(event)
        path = event.path()
        now = self.clock()
        with self._cv:
            self._inc("submitted")
            if self._closing:
                self._inc("rejected_closing")
                return
            queued = self._q.get(key)
            last = self._sent.get(key)
            floor = max(queued.revision if queued else 0, last.revision if last else 0)
            if event.revision <= floor:
                self._inc("stale_revision")
                return
            ref_fp = queued.fingerprint if queued else (last.fingerprint if last else None)
            changed = fp != ref_fp
            if changed or last is None:
                not_before = now
            elif queued is not None:
                not_before = queued.not_before
            else:
                not_before = last.at + self.update_interval_s
            if not changed and not_before > now:
                self._inc("throttled")
            if queued is not None:
                self._inc("merged")
                queued.revision, queued.body, queued.fingerprint, queued.path = event.revision, body, fp, path
                queued.not_before = min(not_before, queued.not_before) if changed else not_before
            else:
                if len(self._q) >= self.max_entries:
                    oldest = min(self._q.values(), key=lambda e: e.enqueued_at)
                    del self._q[oldest.key]
                    self._inc("dropped_overflow")
                self._q[key] = _Entry(key, event.revision, path, body, fp, not_before, enqueued_at=now)
            self._cv.notify()

    def forget(self, session_id: str, source_event_id: str) -> None:
        """만료된 트랙의 빈도 제한 기록을 버린다(대기 중 항목은 그대로 보낸다)."""
        with self._cv:
            self._sent.pop((session_id, source_event_id), None)

    def stats(self) -> dict:
        with self._cv:
            return {"pending": len(self._q), "in_flight": self._in_flight is not None,
                    "consecutive_failures": self._consecutive_failures, "auth_failed": self._auth_failed,
                    "last_success_ms": self._last_success_wall_ms, "last_error": self._last_error,
                    "counts": dict(self._counts), "http_status": dict(self._http_status),
                    "outcomes": dict(self._outcomes), "ready": self.ready, "not_ready_reason": self.not_ready_reason}

    def close(self, timeout: float | None = None) -> None:
        """남은 항목을 제한 시간 안에 즉시 보내고(빈도 제한·백오프 무시), 못 보낸 것은 상태 디렉터리에 저장."""
        deadline = time.monotonic() + (5.0 if timeout is None else timeout)
        with self._cv:
            self._closing = True
            for e in self._q.values():
                e.not_before = 0.0
                e.next_attempt = 0.0
            self._cv.notify_all()
            while (self._q or self._in_flight) and time.monotonic() < deadline:
                self._cv.wait(timeout=max(0.0, min(0.1, deadline - time.monotonic())))
            self._stopped = True
            self._cv.notify_all()
        self._thread.join(timeout=max(0.0, deadline - time.monotonic()) + 0.5)
        self._persist()

    # ------------------------------------------------------------ 워커

    def _deliver(self, entry: _Entry) -> tuple[str, str | None]:  # pragma: no cover - 하위 클래스
        raise NotImplementedError

    def _backoff(self, attempts: int) -> float:
        return min(self.backoff_max_s, self.backoff_initial_s * (2 ** max(0, attempts - 1)))

    def _run(self) -> None:
        while True:
            with self._cv:
                entry = None
                while entry is None:
                    if self._stopped:
                        return
                    if self._q:
                        now = self.clock()
                        cand = min(self._q.values(), key=_Entry.due)
                        wait = cand.due() - now
                        if wait <= 0:
                            entry = self._q.pop(cand.key)
                            self._in_flight = entry.key
                            break
                        self._cv.wait(timeout=min(wait, 1.0))
                    else:
                        self._cv.wait(timeout=1.0)
            try:
                result, detail = self._deliver(entry)
            except Exception as e:  # noqa: BLE001 - 워커는 죽지 않는다
                result, detail = SendResult.RETRY, f"internal:{e.__class__.__name__}"
            self._finish(entry, result, detail)

    def _finish(self, entry: _Entry, result: str, detail: str | None) -> None:
        now = self.clock()
        with self._cv:
            self._in_flight = None
            if result == SendResult.OK:
                self._consecutive_failures = 0
                self._auth_failed = False
                self._last_success_wall_ms = int(time.time() * 1000)
                self._inc("sent_ok")
                prev = self._sent.get(entry.key)
                if prev is None or entry.revision > prev.revision:
                    self._sent[entry.key] = _Sent(entry.revision, entry.fingerprint, now)
                if len(self._sent) > self._sent_cap:
                    for k in list(self._sent)[: len(self._sent) - self._sent_cap]:
                        del self._sent[k]
            else:
                self._last_error = detail
                retry = result == SendResult.RETRY or (
                    result == SendResult.RETRY_404 and entry.attempts_404 + 1 < self.max_404_attempts)
                if result == SendResult.AUTH:
                    self._auth_failed = True
                    self._inc("dropped_auth")
                    log.error(json.dumps({"event": "sink_auth_failed", "reason": detail}))
                elif result == SendResult.DROP:
                    self._inc("dropped_4xx")
                    log.warning(json.dumps({"event": "sink_event_dropped", "reason": detail,
                                            "source_event_id": entry.key[1], "revision": entry.revision}))
                elif result == SendResult.RETRY_404 and not retry:
                    self._inc("dropped_404_exhausted")
                    log.warning(json.dumps({"event": "sink_event_dropped", "reason": "404_exhausted",
                                            "source_event_id": entry.key[1]}))
                if result in (SendResult.RETRY, SendResult.RETRY_404):
                    self._consecutive_failures += 1
                if retry and not self._stopped:
                    self._inc("retries")
                    entry.attempts += 1
                    if result == SendResult.RETRY_404:
                        entry.attempts_404 += 1
                    newer = self._q.get(entry.key)
                    if newer is None:
                        entry.next_attempt = 0.0 if self._closing else now + self._backoff(entry.attempts)
                        self._q[entry.key] = entry
                    else:  # 그 사이 더 새 revision 이 들어왔으면 그것만 남기되 백오프는 물려받는다
                        newer.attempts, newer.attempts_404 = entry.attempts, entry.attempts_404
                        newer.next_attempt = 0.0 if self._closing else now + self._backoff(entry.attempts)
                elif retry and self._stopped:
                    if entry.key not in self._q:
                        self._q[entry.key] = entry
            self._cv.notify_all()

    # ------------------------------------------------------------ 상태 저장

    def _state_file(self) -> Path | None:
        return self.state_dir / OUTBOX_FILE if self.state_dir else None

    def _persist(self) -> None:
        f = self._state_file()
        with self._cv:
            entries = [{"session_id": e.key[0], "source_event_id": e.key[1], "revision": e.revision,
                        "path": e.path, "body": e.body, "fingerprint": e.fingerprint} for e in self._q.values()]
        if f is None:
            if entries:
                self._inc("lost_on_close")
            return
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            if not entries:
                if f.exists():
                    f.unlink()
                return
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": 1, "entries": entries}, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, f)
            self._inc("persisted_saved", len(entries))
        except OSError as e:
            self._inc("lost_on_close", len(entries))
            log.error(json.dumps({"event": "sink_persist_failed", "reason": e.__class__.__name__}))

    def _restore(self) -> None:
        f = self._state_file()
        if f is None or not f.exists():
            return
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
            now = self.clock()
            for d in doc.get("entries", [])[: self.max_entries]:
                key = (d["session_id"], d["source_event_id"])
                self._q[key] = _Entry(key, int(d["revision"]), d["path"], d["body"], d["fingerprint"], now,
                                      enqueued_at=now)
            self._inc("persisted_restored", len(self._q))
            f.unlink()
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error(json.dumps({"event": "sink_restore_failed", "reason": e.__class__.__name__}))
