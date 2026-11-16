"""HMM 자리 필터와 맵 학습(원 구현과 수치 등가, 자리 수 S 일반화).

원 구현(읽기 전용 근거)
- 필터: `~/aiglass/tools/aiglass/live_classify.py:hmm_probs`(W5b 실시간) =
  `results/EXP-020-wknn-map/hmm_threshold/hmm_threshold.py:hmm_probs`(W5a 기준, 자리 4 고정).
- 학습: `live_classify.hmm_fit` = `hmm_threshold.HMM.fit` = `shuffle8020/seq_eval.py HMM.fit`.

필터 규칙(판정 시각 t 마다 처음부터 다시 계산 → 늦게 온 관측도 다음 판정에 반영)
- p = 균등(1/S) 에서 시작, 구간 [t − L, t) 관측을 (시각, 센서 번호, rssi) 오름차순으로 처리.
- 관측마다 p ← λp + (1−λ)/S, λ = exp(−Δt/τ) (Δt = 직전 관측과의 간격 s, 처음은 t − L 부터) — 미관측 시간 동안
  사전분포(균등)로 서서히 돌아간다.
- p ← p · exp(α(ℓ − max ℓ)), ℓ_s = −½((r − μ[s,k])/σ[k])², 정규화. 마지막에 t 까지 같은 감쇠.
- 각 관측은 자기 센서 k 의 우도만 쓴다 → 일부 수신기 결측은 그 센서 근거가 없을 뿐 따로 채우지 않는다.

출력은 모델 내부 확률이다(보정 안 됨, `POSTERIOR_TYPE_HMM`). 탐지 점수와 섞지 않는다.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np


def seat_posterior(mu: np.ndarray, sigma: np.ndarray, events: Sequence[tuple[float, int, float]], t_ms: float,
                   lookback_s: float, tau_s: float, alpha: float) -> np.ndarray:
    """판정 시각 t_ms 의 자리 사후확률(길이 S, 맵 seats 순서).

    mu: (S, K) 배열, sigma: (K,) 배열. events: [(t_ms, 센서 번호 k, rssi)] — (t, k, rssi) 오름차순.
    구간 밖 관측은 여기서 거른다(`lo ≤ t_e < t_ms`, lo = t_ms − lookback_s·1000).
    """
    S = mu.shape[0]
    uni = 1.0 / S
    p = np.full(S, uni)
    lo = t_ms - lookback_s * 1000.0
    tl = lo
    for te, k, r in events:
        if te < lo or te >= t_ms:
            continue
        lam = math.exp(-((te - tl) / 1000.0) / tau_s)
        ll = -0.5 * ((r - mu[:, k]) / sigma[k]) ** 2
        p = (lam * p + (1.0 - lam) * uni) * np.exp(alpha * (ll - ll.max()))
        p = p / p.sum()
        tl = te
    lam = math.exp(-((t_ms - tl) / 1000.0) / tau_s)
    return lam * p + (1.0 - lam) * uni


def fit_hmm(samples: Iterable[tuple[int, int, float]], n_seats: int, n_sensors: int) -> tuple[np.ndarray, np.ndarray, int]:
    """보정 녹화 관측 → (μ (S×K), σ (K), 관측 수). `hmm_fit` 과 같은 계산.

    samples: [(자리 번호 s, 센서 번호 k, rssi)] — 자리별 착용 시행 안 관측(정렬 시각 기준 구간 선택은 호출자).
    μ[s][k] = 자리 s·센서 k 의 RSSI 평균(없으면 센서 k 전체 평균, 그것도 없으면 −80).
    σ[k] = max(2, 센서 k 잔차(관측이 있는 자리만) 표준편차), 잔차 1개 이하면 6.
    원 구현과 같은 합산 순서를 위해 값은 입력 순서대로 모은다.
    """
    vals: dict[tuple[int, int], list[float]] = {}
    for s, k, r in samples:
        if not (0 <= s < n_seats and 0 <= k < n_sensors):
            raise ValueError("자리·센서 번호 범위 밖")
        vals.setdefault((s, k), []).append(r)
    allk = {k: [r for (si, kk), v in vals.items() if kk == k for r in v] for k in range(n_sensors)}
    mu = np.zeros((n_seats, n_sensors))
    for s in range(n_seats):
        for k in range(n_sensors):
            v = vals.get((s, k)) or allk[k] or [-80.0]
            mu[s, k] = float(np.mean(v))
    sig = np.zeros(n_sensors)
    for k in range(n_sensors):
        res = [r - mu[s, k] for s in range(n_seats) for r in vals.get((s, k), [])]
        sig[k] = max(2.0, float(np.std(res)) if len(res) > 1 else 6.0)
    return mu, sig, sum(len(v) for v in vals.values())
