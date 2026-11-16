"""인과(causal) TCN 신경망과 수용 영역(receptive field) 계산.

구조: 입력 [N, T, C] → (잔차 블록 × L) → 1×1 머리 → 각 시점 로짓 [N, T]. 탐지기는 **마지막 시점** 로짓만 쓴다.
- 합성곱은 모두 왼쪽에만 (k−1)·d 만큼 0 을 덧대는 인과 합성곱이다 → 시점 t 출력은 입력 0..t 만 본다.
- 잔차 블록 = [인과 conv(d) → ReLU → dropout] × 2 + 잔차(채널이 다르면 1×1 conv) → ReLU.
- 팽창(dilation)은 i 번째 블록에서 2^i. 블록 수 L 은 T 에서 정한다: 수용 영역 RF ≥ T 를 만족하는 가장 작은 L.

수용 영역(마지막 시점 출력이 볼 수 있는 입력 시점 수):
    RF = 1 + convs_per_block · (k − 1) · Σ_{i<L} d_i,  d_i = 2^i
예) T=10(window_s=10, bin_s=1), k=3, 블록당 conv 2개 → L=1 이면 RF=5(<10), L=2 이면 RF=1+2·2·(1+2)=13 ≥ 10
    → 팽창 [1, 2], RF=13. RF > T 인 초과분(3칸)은 창 시작 이전 위치라 합성곱의 왼쪽 0 덧대기만 본다
    (특징기의 pad 채널과는 다른 것 — 그건 '세션 시작 전' bin 을 창 안에서 표시하는 입력 채널이다).
"""

from __future__ import annotations

import torch
import torch.nn.functional as F
from torch import nn

CONVS_PER_BLOCK = 2


def receptive_field(kernel_size: int, dilations: list[int], convs_per_block: int = CONVS_PER_BLOCK) -> int:
    """마지막 시점 출력의 수용 영역(입력 시점 수)."""
    return 1 + convs_per_block * (kernel_size - 1) * sum(dilations)


def dilations_for(T: int, kernel_size: int, convs_per_block: int = CONVS_PER_BLOCK) -> list[int]:
    """RF ≥ T 를 만족하는 가장 짧은 팽창 목록 [1, 2, 4, …]. window_s 가 바뀌어도 T 에 맞게 다시 계산된다."""
    if T < 1 or kernel_size < 2:
        raise ValueError(f"T≥1, kernel_size≥2 여야 합니다 (T={T}, k={kernel_size})")
    d: list[int] = [1]
    while receptive_field(kernel_size, d, convs_per_block) < T:
        d.append(2 ** len(d))
    return d


class CausalConv1d(nn.Conv1d):
    """왼쪽에만 (k−1)·d 만큼 0 을 덧대는 1D 합성곱(출력 길이 = 입력 길이, 미래 시점을 보지 않음)."""

    def __init__(self, cin: int, cout: int, kernel_size: int, dilation: int):
        super().__init__(cin, cout, kernel_size, dilation=dilation, padding=0)
        self.left = (kernel_size - 1) * dilation

    def forward(self, x: torch.Tensor) -> torch.Tensor:  # x [N, C, T]
        return super().forward(F.pad(x, (self.left, 0)))


class TemporalBlock(nn.Module):
    def __init__(self, cin: int, cout: int, kernel_size: int, dilation: int, dropout: float):
        super().__init__()
        self.c1 = CausalConv1d(cin, cout, kernel_size, dilation)
        self.c2 = CausalConv1d(cout, cout, kernel_size, dilation)
        self.drop = nn.Dropout(dropout)
        self.res = nn.Conv1d(cin, cout, 1) if cin != cout else nn.Identity()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.drop(F.relu(self.c1(x)))
        h = self.drop(F.relu(self.c2(h)))
        return F.relu(h + self.res(x))


class TCNNet(nn.Module):
    """인과 TCN. forward(x [N,T,C]) → 각 시점 로짓 [N,T]; forward_last → 마지막 시점 로짓 [N]."""

    def __init__(self, in_ch: int, T: int, channels: int = 32, kernel_size: int = 3, dropout: float = 0.1):
        super().__init__()
        self.T = int(T)
        self.kernel_size = int(kernel_size)
        self.dilations = dilations_for(self.T, self.kernel_size)
        self.rf = receptive_field(self.kernel_size, self.dilations)
        assert self.rf >= self.T, f"수용 영역 {self.rf} < T {self.T}"
        blocks = []
        c = in_ch
        for d in self.dilations:
            blocks.append(TemporalBlock(c, channels, self.kernel_size, d, dropout))
            c = channels
        self.blocks = nn.Sequential(*blocks)
        self.head = nn.Conv1d(channels, 1, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.blocks(x.transpose(1, 2))      # [N, C, T]
        return self.head(h).squeeze(1)          # [N, T]

    def forward_last(self, x: torch.Tensor) -> torch.Tensor:
        return self.forward(x)[:, -1]


def param_count(m: nn.Module) -> int:
    return int(sum(p.numel() for p in m.parameters() if p.requires_grad))
