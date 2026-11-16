"""자원 제어: 학습 잠금(runs/.train.lock), 스레드 상한, 장치 선택, 최대 메모리 측정."""

from __future__ import annotations

import contextlib
import fcntl
import os
import resource
import time
from pathlib import Path


def peak_rss_mb() -> float:
    """이 프로세스의 최대 RSS(MB). Linux ru_maxrss 는 kB."""
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def peak_rss_children_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1)


@contextlib.contextmanager
def train_lock(runs_dir: str | Path, owner: str, wait: bool = True, poll_s: float = 5.0):
    """무거운 학습은 한 번에 하나. 잠금 파일에 소유자·PID·시각을 적는다.

    wait=False 면 이미 잠겨 있을 때 RuntimeError. 프로세스가 죽으면 커널이 잠금을 푼다(flock).
    """
    p = Path(runs_dir) / ".train.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    fh = open(p, "a+")
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if not wait:
                fh.close()
                raise RuntimeError(f"학습 잠금 사용 중: {p}")
            print(f"[lock] 다른 학습이 끝나기를 기다립니다 ({p})", flush=True)
            time.sleep(poll_s)
    fh.seek(0)
    fh.truncate()
    fh.write(f"{owner} pid={os.getpid()} since={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
    fh.flush()
    try:
        yield p
    finally:
        fh.seek(0)
        fh.truncate()
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def apply_thread_caps(res: dict) -> dict:
    """torch 스레드 상한을 적용하고, 실제 값을 돌려준다(run manifest 기록용)."""
    out = {"lgbm_n_jobs": res.get("lgbm_n_jobs"), "torch_threads": res.get("torch_threads")}
    try:
        import torch
        torch.set_num_threads(int(res.get("torch_threads", 4)))
        out["torch_threads_actual"] = torch.get_num_threads()
    except Exception:  # noqa: BLE001
        pass
    return out


def torch_device(res: dict) -> str:
    want = res.get("torch_device", "auto")
    try:
        import torch
        if want == "auto":
            return "cuda" if torch.cuda.is_available() else "cpu"
        return want
    except Exception:  # noqa: BLE001
        return "cpu"
