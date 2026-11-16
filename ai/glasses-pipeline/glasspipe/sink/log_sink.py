"""개발용 LogSink: 사건을 한 줄 JSON(`{"path":…, "event":…}`)으로 파일 또는 stdout 에 쓴다.

REST sink 와 같은 송신함·빈도 제한을 거치므로 무엇이 언제 전송될지 그대로 볼 수 있다. 운영(prod)에서는 쓰지 않는다.
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import TextIO

from .outbox import SendResult, ThrottledOutbox, _Entry


class LogSink(ThrottledOutbox):
    """`EventSink` 구현(파일/stdout)."""

    def __init__(self, path: Path | None = None, stream: TextIO | None = None, **kw):
        self.path = Path(path) if path else None
        self._stream = stream
        self._wlock = threading.Lock()
        self.lines = 0
        super().__init__(name="log-sink", **kw)

    def _deliver(self, entry: _Entry) -> tuple[str, str | None]:
        line = json.dumps({"path": entry.path, "event": json.loads(entry.body)}, ensure_ascii=False,
                          separators=(",", ":"))
        with self._wlock:
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            else:
                s = self._stream or sys.stdout
                s.write(line + "\n")
                s.flush()
            self.lines += 1
        return SendResult.OK, None
