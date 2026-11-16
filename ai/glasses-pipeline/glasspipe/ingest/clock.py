"""수신기 시계 → 노트북 UTC 정렬(01 문서 §4.1). 규칙은 `bledetect.stream.OnlineClock` 과 같다(시험으로 대조).

- (receiver_id, boot_id) 마다 오프셋을 따로 추정한다. 부팅이 바뀌면 새 키 → 새로 추정.
- sync 표본 ≥ 3 이면 off = min(t_dev − t_ref) → `ClockSource.SYNC`.
- 아니면 off = 지금까지의 max(t_dev − t_host)(상향 지연이 가장 짧은 표본의 상한 포락선) → `ClockSource.ENVELOPE`.
  운영 노트북은 SYNC 를 보내지 않으므로 포락선이 기본이며, 누적 추정이라 초반 값이 오프라인 정렬과 다를 수 있다.
- t_obs_ms = round(t_dev − off). (bledetect.stream 은 서비스에서 import 하지 않으므로 같은 규칙을 여기 둔다.)
"""
from __future__ import annotations

from collections import OrderedDict

from ..contract.types import ClockSource

SYNC_MIN_SAMPLES = 3


class ClockAligner:
    """온라인 누적 시계 정렬기. 단일 스레드(수집 작업 스레드)에서만 쓴다. 키 수는 `max_keys` 로 제한(LRU)."""

    def __init__(self, max_keys: int = 4096):
        self.max_keys = max_keys
        self._sync: OrderedDict = OrderedDict()   # key → [min_d, n]
        self._env: OrderedDict = OrderedDict()    # key → max_d

    def _touch(self, od: OrderedDict, key) -> None:
        od.move_to_end(key)
        while len(od) > self.max_keys:
            od.popitem(last=False)

    def add_sync(self, receiver_id: str, boot_id: str | None, t_dev_ms: int, t_ref_ms: int) -> None:
        key = (receiver_id, boot_id)
        d = t_dev_ms - t_ref_ms
        cur = self._sync.get(key)
        self._sync[key] = [d, 1] if cur is None else [min(cur[0], d), cur[1] + 1]
        self._touch(self._sync, key)

    def align(self, receiver_id: str, boot_id: str | None, t_dev_ms: int, t_host_ms: int) -> tuple[int, ClockSource]:
        """관측 1건의 (t_obs_ms, 근거). 포락선은 이 관측으로 먼저 갱신한다(OnlineClock.aligned 와 같음)."""
        key = (receiver_id, boot_id)
        d = t_dev_ms - t_host_ms
        prev = self._env.get(key)
        self._env[key] = d if prev is None else max(prev, d)
        self._touch(self._env, key)
        s = self._sync.get(key)
        if s is not None and s[1] >= SYNC_MIN_SAMPLES:
            return int(round(t_dev_ms - s[0])), ClockSource.SYNC
        return int(round(t_dev_ms - self._env[key])), ClockSource.ENVELOPE
