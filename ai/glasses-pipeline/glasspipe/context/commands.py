"""세션 START/STOP 명령 수신부 자리. **미정**(AGENTS.md: 명령/context API 미확정) — 구현하지 않는다.

정해지면 이 Protocol 을 구현해 `ContextProvider` 로 감싸고, 엔진은 `rooms()` 변화로 고사실 시작·종료를 안다.
정적 파일 제공자와 동시에 쓰는 규칙(우선순위·충돌)도 그때 정한다.
"""
from __future__ import annotations

from typing import Callable, Protocol

from ..contract.types import RoomContext


class SessionCommandSource(Protocol):
    """미구현 자리. on_start/on_stop 콜백으로 고사실 문맥 시작·종료를 알린다(형식 미정)."""

    def start(self, on_start: Callable[[RoomContext], None], on_stop: Callable[[str], None]) -> None: ...

    def stop(self) -> None: ...
