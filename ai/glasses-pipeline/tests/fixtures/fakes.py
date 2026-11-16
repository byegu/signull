"""계약(`glasspipe.contract.interfaces.Detector`)만 따르는 시험용 탐지기.

실제 모델이 아니다(정확도 근거 아님). 토큰 앞 글자로 안경/기타를 정해 파이프라인 배선(트랙·위치·사건)을 확인한다.
- `ScriptedDetector(glasses_prefixes=("a",))`: 창 안에 관측이 있는 송신원마다 1건. prefix 가 맞으면 GLASSES(0.999), 아니면 OTHER(0.01).
- `sleep_s` > 0 이면 predict 마다 잠든다(F12 추론 지연).
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from glasspipe.contract import DetectionResult, PredClass


class ScriptedDetector:
    window_ms = 10_000

    def __init__(self, glasses_prefixes=("a",), sleep_s: float = 0.0, model_id: str = "v1-scripted"):
        self.glasses_prefixes = tuple(glasses_prefixes)
        self.sleep_s = sleep_s
        self.model_id = model_id
        self.calls = 0
        self.seen_rooms: set[str] = set()
        self.seen_pairs: list[tuple[str, str]] = []  # (room_session_id, src_key)
        self._lock = threading.Lock()

    @classmethod
    def load(cls, bundle_dir: Path, expected_sha256: str | None = None) -> "ScriptedDetector":
        return cls()

    @property
    def ready(self) -> bool:
        return True

    @property
    def not_ready_reason(self):
        return None

    @property
    def bundle_id(self):
        return "v1-scripted-bundle"

    @property
    def alert_params(self):
        """계약 Protocol 에는 없지만 app 의 기본 트랙 관리자 생성이 요구한다(05-verification 에 기록).
        bledetect 기본값(3/5, 해제 5, 공백 30 s)."""
        from bledetect.alert import AlertParams
        return AlertParams()

    def describe(self) -> dict:
        return {"bundle_id": self.bundle_id, "model_id": self.model_id, "model_version": "0.0.0",
                "data_status": "synthetic", "window_cfg": {"bin_s": 1, "window_s": 10, "hop_s": 1}}

    def predict(self, room_session_id, observations, window_end_ms, t0_ms):
        if self.sleep_s:
            time.sleep(self.sleep_s)
        lo = window_end_ms - self.window_ms
        per: dict[str, list] = {}
        for o in observations:
            if lo < o.t_obs_ms <= window_end_ms:
                if o.room_session_id not in (None, room_session_id):
                    raise AssertionError("다른 고사실 관측이 탐지 입력에 섞임")
                per.setdefault(o.src_key, []).append(o)
        out = []
        with self._lock:
            self.calls += 1
            self.seen_rooms.add(room_session_id)
            for k in per:
                self.seen_pairs.append((room_session_id, k))
        for k, obs in sorted(per.items()):
            g = k.startswith(self.glasses_prefixes)
            out.append(DetectionResult(
                room_session_id=room_session_id, src_key=k, window_end_ms=int(window_end_ms), n_obs=len(obs),
                n_receivers=len({o.receiver_id for o in obs}),
                pred_class=PredClass.GLASSES if g else PredClass.OTHER, raw_score=0.999 if g else 0.01,
                model_id=self.model_id, model_version="0.0.0", bundle_id=self.bundle_id))
        return out
