"""중복·유실 판정(01 문서 §4.9, sensor-mqtt-contract §7). 수집 작업 스레드 전용(잠금 없음), 모든 상태는 LRU 로 제한.

- 묶음 키 `(gateway_id, gw_boot_id, seq)`: MQTT 재전송·같은 묶음 재수신 무시. seq 건너뜀은 `missing` 으로 센다(채우지 않음).
- 줄 키 `(gateway_id, record_file, 줄 번호)`: 재발행 겹침 무시. 역순 묶음도 처리하도록 구간 목록으로 기억한다.
- 정확한 반복 보고: 같은 수신기의 직전 보고와 (토큰, t_dev_ms, RSSI, pdu_type, company_id, service_uuids) 가 같으면 버림
  (bledetect `run_live` 의 dup_last 규칙).
"""
from __future__ import annotations

from collections import OrderedDict, deque


class BatchDedup:
    """묶음 단위 중복과 seq 틈."""

    def __init__(self, max_keys: int = 256, recent_per_key: int = 4096):
        self.max_keys = max_keys
        self.recent_per_key = recent_per_key
        self._keys: OrderedDict = OrderedDict()  # (gw, boot) → [max_seq, set, deque]

    def check(self, gateway_id: str, gw_boot_id: str, seq: int) -> tuple[bool, int]:
        """(새 묶음인가, 이번에 새로 확인된 빠진 묶음 수)."""
        key = (gateway_id, gw_boot_id)
        st = self._keys.get(key)
        if st is None:
            st = [seq, {seq}, deque([seq])]
            self._keys[key] = st
            self._keys.move_to_end(key)
            while len(self._keys) > self.max_keys:
                self._keys.popitem(last=False)
            return True, 0
        self._keys.move_to_end(key)
        if seq in st[1]:
            return False, 0
        missing = 0
        if seq > st[0]:
            missing = seq - st[0] - 1
            st[0] = seq
        st[1].add(seq)
        st[2].append(seq)
        while len(st[2]) > self.recent_per_key:
            st[1].discard(st[2].popleft())
        return True, missing


class LineDedup:
    """(gateway_id, record_file) 마다 이미 처리한 줄 번호 구간 [a, b) 목록."""

    def __init__(self, max_files: int = 256, max_intervals: int = 64):
        self.max_files = max_files
        self.max_intervals = max_intervals
        self._files: OrderedDict = OrderedDict()  # key → list[[a, b)]

    def seen(self, gateway_id: str, record_file: str, line: int) -> bool:
        for a, b in self._files.get((gateway_id, record_file), ()):
            if a <= line < b:
                return True
        return False

    def mark(self, gateway_id: str, record_file: str, start: int, end: int) -> None:
        """[start, end) 줄을 처리했다고 기록(구간 병합)."""
        if end <= start:
            return
        key = (gateway_id, record_file)
        iv = self._files.get(key, [])
        iv.append([start, end])
        iv.sort()
        merged: list[list[int]] = []
        for a, b in iv:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        if len(merged) > self.max_intervals:
            merged = merged[-self.max_intervals:]  # 가장 앞(오래된) 구간부터 잊는다
        self._files[key] = merged
        self._files.move_to_end(key)
        while len(self._files) > self.max_files:
            self._files.popitem(last=False)


class ExactDup:
    """수신기별 직전 보고와 완전히 같은 보고를 거른다."""

    def __init__(self, max_receivers: int = 4096):
        self.max_receivers = max_receivers
        self._last: OrderedDict = OrderedDict()

    def is_dup(self, row: dict) -> bool:
        rx = row["receiver_id"]
        full = (row["src_key"], row["t_rx_dev_ms"], row["rssi_dbm"], row["pdu_type"], row["company_id"],
                row["service_uuids"])
        if self._last.get(rx) == full:
            return True
        self._last[rx] = full
        self._last.move_to_end(rx)
        while len(self._last) > self.max_receivers:
            self._last.popitem(last=False)
        return False
