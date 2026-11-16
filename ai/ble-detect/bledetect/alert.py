"""공통 경보 후처리(모든 모델 같은 규칙). docs/CONTRACT.md §9.

토큰(session_id, src_key)마다 창 갱신을 window_end 순으로 본다.
- 후보(candidate) = pred_class == GLASSES-X01ULTRA. 최근 n 갱신 중 k 개 이상 후보면 경보 시작.
- 해제: 연속 비후보 갱신 release_after_n 개, 또는 수신 공백(다음 창까지 시간 − hop) > gap_release_s.
- ABSTAIN: k-of-n 칸에서는 비후보로 들어가지만, 해제용 연속 비후보 수를 늘리지도 0 으로 되돌리지도 않는다.
- 수신 공백(창이 나오지 않은 시간)은 음성 증거가 아니다 — 투표에 넣지 않고 gap 으로 따로 센다.
  gap_release_s 를 넘으면 경보를 닫고(관측이 없어 유지 근거가 없음) 투표 칸을 비운다.
- 경보 사건: 시작~해제. 같은 토큰의 사건 사이가 merge_gap_s 보다 가까우면 하나로 합친다. 기록 끝까지 열린 사건은 censored.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .schema import ABSTAIN, GLASSES


@dataclass(frozen=True)
class AlertParams:
    k: int = 3
    n: int = 5
    release_after_n: int = 5
    gap_release_ms: int = 30_000
    merge_gap_ms: int = 10_000
    hop_ms: int = 1000

    @classmethod
    def from_cfg(cls, a: dict, hop_s: float) -> "AlertParams":
        return cls(int(a["k"]), int(a["n"]), int(a["release_after_n"]), int(round(a["gap_release_s"] * 1000)),
                   int(round(a["merge_gap_s"] * 1000)), int(round(hop_s * 1000)))


class AlertTracker:
    """한 토큰 스트림의 경보 상태(실시간·오프라인 공용)."""

    def __init__(self, p: AlertParams):
        self.p = p
        self.votes: deque = deque(maxlen=p.n)
        self.active = False
        self.neg_run = 0
        self.last_end: int | None = None
        self.cur_start: int | None = None
        self.cur_updates = 0
        self.events: list[dict] = []
        self.gap_ms_total = 0
        self.n_gaps = 0

    def _close(self, end: int, censored: bool = False):
        self.events.append({"start_ms": self.cur_start, "end_ms": end, "n_updates": self.cur_updates,
                            "censored": censored})
        self.active = False
        self.cur_start = None
        self.cur_updates = 0
        self.neg_run = 0

    def update(self, end: int, pred_class: str) -> bool:
        """갱신 하나를 넣고 이 시점 경보 활성 여부를 돌려준다."""
        p = self.p
        if self.last_end is not None:
            gap = end - self.last_end - p.hop_ms
            if gap > 0:
                self.gap_ms_total += gap
                self.n_gaps += 1
            if gap > p.gap_release_ms:
                if self.active:
                    self._close(self.last_end)
                self.votes.clear()
        cand = pred_class == GLASSES
        abst = pred_class == ABSTAIN
        self.votes.append(1 if cand else 0)
        if not self.active:
            if sum(self.votes) >= p.k:
                self.active = True
                self.cur_start = end
                self.cur_updates = 0
                self.neg_run = 0
        else:
            if cand:
                self.neg_run = 0
            elif not abst:
                self.neg_run += 1
                if self.neg_run >= p.release_after_n:
                    self.cur_updates += 1
                    self._close(end)
                    self.last_end = end
                    return False
        if self.active:
            self.cur_updates += 1
        self.last_end = end
        return self.active

    def finish(self) -> list[dict]:
        if self.active and self.last_end is not None:
            self._close(self.last_end, censored=True)
        return merge_events(self.events, self.p.merge_gap_ms)


def merge_events(ev: list[dict], merge_gap_ms: int) -> list[dict]:
    out: list[dict] = []
    for e in sorted(ev, key=lambda x: x["start_ms"]):
        if out and e["start_ms"] - out[-1]["end_ms"] < merge_gap_ms:
            out[-1]["end_ms"] = max(out[-1]["end_ms"], e["end_ms"])
            out[-1]["n_updates"] += e["n_updates"]
            out[-1]["censored"] = out[-1]["censored"] or e["censored"]
        else:
            out.append(dict(e))
    return out


def run_alerts(preds: pd.DataFrame, p: AlertParams, pred_col: str = "pred_class") -> tuple[np.ndarray, pd.DataFrame]:
    """예측 표(session_id, src_key, window_end, pred_col) → (행별 alert_active, 사건 표).

    preds 의 행 순서와 같은 순서로 alert_active 를 돌려준다.
    """
    if len(preds) == 0:
        return np.zeros(0, bool), pd.DataFrame(columns=["session_id", "src_key", "start_ms", "end_ms", "n_updates", "censored"])
    order = np.lexsort((preds["window_end"].to_numpy(), preds["src_key"].astype(str).to_numpy(),
                        preds["session_id"].astype(str).to_numpy()))
    sess = preds["session_id"].astype(str).to_numpy()[order]
    src = preds["src_key"].astype(str).to_numpy()[order]
    ends = preds["window_end"].to_numpy()[order].tolist()
    cls_ = preds[pred_col].to_numpy()[order].tolist()
    active = np.zeros(len(order), dtype=bool)
    events = []
    newg = np.ones(len(order), dtype=bool)
    newg[1:] = (sess[1:] != sess[:-1]) | (src[1:] != src[:-1])
    starts = np.flatnonzero(newg).tolist() + [len(order)]
    for a, b in zip(starts[:-1], starts[1:]):
        tr = AlertTracker(p)
        for i in range(a, b):
            active[i] = tr.update(ends[i], cls_[i])
        for e in tr.finish():
            events.append({"session_id": sess[a], "src_key": src[a], **e})
    out = np.zeros(len(order), dtype=bool)
    out[order] = active
    ev = pd.DataFrame(events, columns=["session_id", "src_key", "start_ms", "end_ms", "n_updates", "censored"])
    return out, ev
