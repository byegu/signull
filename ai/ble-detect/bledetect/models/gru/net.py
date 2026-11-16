"""GRU 탐지기의 신경망·입력 구성(인과, 단방향).

입력 칸(step) 하나 = 시퀀스 특징(F) ‖ mask ‖ 정규화 tsl ‖ pad  → 채널 F+3.
- pad=1(세션 시작 전 칸): 특징·mask·tsl 을 모두 0 으로 채우고 pad 채널만 1 → '패딩'.
- mask=0, pad=0(실제 비관측): 특징 0, mask 0, tsl 은 그대로(표준화), pad 0 → 패딩과 구별된다.
- 특징 표준화 통계(평균/표준편차)는 TRAIN 의 관측 칸(mask=1, pad=0)에서만 맞추고 모델과 함께 저장한다.
  (공통 특징기가 이미 TRAIN 척도로 표준화하지만, 모델 입력 척도를 모델 쪽에서도 고정해 두기 위함.)

출력은 마지막 칸(window_end 가 속한 bin)의 은닉 상태만 쓴다. 단방향 GRU 라 칸 t 의 은닉 상태는 1..t 칸에만 의존한다.
"""

from __future__ import annotations

import numpy as np
import torch
from torch import nn


def fit_norm_stats(seq: np.ndarray, mask: np.ndarray, tsl: np.ndarray, pad: np.ndarray, chunk: int = 65536) -> dict:
    """TRAIN 관측 칸으로 채널별 평균·표준편차를 구한다(덩어리 단위, mmap 대응)."""
    F = seq.shape[2]
    s1 = np.zeros(F, np.float64)
    s2 = np.zeros(F, np.float64)
    n = 0.0
    t1 = t2 = tn = 0.0
    for a in range(0, len(seq), chunk):
        x = np.asarray(seq[a:a + chunk], np.float64)
        m = (np.asarray(mask[a:a + chunk]) > 0) & (np.asarray(pad[a:a + chunk]) == 0)
        xs = x[m]
        s1 += xs.sum(0)
        s2 += (xs ** 2).sum(0)
        n += len(xs)
        tv = np.asarray(tsl[a:a + chunk], np.float64)[np.asarray(pad[a:a + chunk]) == 0]
        t1 += tv.sum()
        t2 += (tv ** 2).sum()
        tn += len(tv)
    mean = s1 / max(n, 1.0)
    std = np.sqrt(np.maximum(s2 / max(n, 1.0) - mean ** 2, 0.0))
    std = np.where(std < 1e-6, 1.0, std)
    tm = t1 / max(tn, 1.0)
    ts = float(np.sqrt(max(t2 / max(tn, 1.0) - tm ** 2, 0.0))) or 1.0
    return {"seq_mean": mean.tolist(), "seq_std": std.tolist(), "tsl_mean": float(tm), "tsl_std": max(ts, 1e-6),
            "n_obs_cells": int(n), "n_nonpad_cells": int(tn)}


def build_inputs(seq, mask, tsl, pad, stats: dict) -> np.ndarray:
    """[N,T,F],[N,T]x3 → [N,T,F+3] float32. 패딩 칸은 pad 채널 외 전부 0."""
    seq = np.asarray(seq, np.float32)
    mask = np.asarray(mask, np.float32)
    tsl = np.asarray(tsl, np.float32)
    pad = np.asarray(pad, np.float32)
    mu = np.asarray(stats["seq_mean"], np.float32)
    sd = np.asarray(stats["seq_std"], np.float32)
    obs = ((mask > 0) & (pad == 0)).astype(np.float32)[..., None]
    x = ((seq - mu) / sd) * obs                               # 관측 칸만 값, 나머지 0
    real = (pad == 0).astype(np.float32)
    t = ((tsl - stats["tsl_mean"]) / stats["tsl_std"]) * real  # 패딩 칸 tsl → 0
    m = mask * real
    return np.concatenate([x, m[..., None], t[..., None], pad[..., None]], axis=2).astype(np.float32)


class GRUNet(nn.Module):
    """단방향 1층 GRU → 마지막 칸 은닉 상태 → dropout → 2-클래스 로짓(OTHER, GLASSES)."""

    def __init__(self, n_in: int, hidden: int, num_layers: int = 1, dropout: float = 0.0):
        super().__init__()
        self.gru = nn.GRU(n_in, hidden, num_layers=num_layers, batch_first=True, bidirectional=False)
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(hidden, 2)

    def hidden_states(self, x: torch.Tensor) -> torch.Tensor:
        """칸별 은닉 상태 [N,T,H] (인과성 시험용)."""
        out, _ = self.gru(x)
        return out

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out, _ = self.gru(x)
        return self.head(self.drop(out[:, -1, :]))


def param_count(model: nn.Module) -> int:
    return int(sum(p.numel() for p in model.parameters() if p.requires_grad))
