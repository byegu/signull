"""원 구현 복사본(등가 시험 기준, 수정 금지). 출처: ~/aiglass/tools/aiglass/live_classify.py (2026-11-15 W5b)
`hmm_fit`·`hmm_probs` 를 그대로 옮겼다(학습 단위 대신 (자리 번호, 센서 번호, rssi) 목록을 받도록 입력부만 바꿈).
CI 에는 ~/aiglass 가 없으므로 이 복사본과 비교하고, 원본 직접 비교는 aiglass_equivalence.py 가 한다.
"""
import math

import numpy as np


def hmm_fit(samples, n_seats, nk):
    vals: dict = {}
    for si, k, r in samples:
        vals.setdefault((si, k), []).append(r)
    allk = {k: [r for (si, kk), v in vals.items() if kk == k for r in v] for k in range(nk)}
    mu = np.zeros((n_seats, nk))
    for si in range(n_seats):
        for k in range(nk):
            v = vals.get((si, k)) or allk[k] or [-80.0]
            mu[si, k] = float(np.mean(v))
    sig = np.zeros(nk)
    for k in range(nk):
        res = [r - mu[si, k] for si in range(n_seats) for r in vals.get((si, k), [])]
        sig[k] = max(2.0, float(np.std(res)) if len(res) > 1 else 6.0)
    return {"mu": mu.tolist(), "sig": sig.tolist(), "n_obs": sum(len(v) for v in vals.values())}


def hmm_probs(model: dict, events, t_ms: float, lookback_s: float, tau_s: float, alpha: float) -> list[float]:
    mu, sig = model["mu"], model["sig"]
    S = len(mu)
    uni = 1.0 / S
    p = [uni] * S
    t0 = t_ms - lookback_s * 1000.0
    tl = t0
    rs = range(S)
    for te, k, r in events:
        if te < t0 or te >= t_ms:
            continue
        lam = math.exp(-((te - tl) / 1000) / tau_s)
        sk = sig[k]
        ll = [-0.5 * ((r - mu[s][k]) / sk) ** 2 for s in rs]
        mx = max(ll)
        p = [(lam * p[s] + (1 - lam) * uni) * math.exp(alpha * (ll[s] - mx)) for s in rs]
        z = sum(p)
        p = [x / z for x in p]
        tl = te
    lam = math.exp(-((t_ms - tl) / 1000) / tau_s)
    return [lam * x + (1 - lam) * uni for x in p]
