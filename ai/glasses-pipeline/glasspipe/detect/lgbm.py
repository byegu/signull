"""운영 LightGBM 탐지기(계약 `Detector`, I2). 번들을 검증한 뒤 1 s 틱마다 창 끝에서 송신원별 결과를 낸다.

학습/운영 일치(01 문서 §4.5)
- 특징: `bledetect.features.Featurizer.transform_at`(= `_compute` 단일 경로). 복제하지 않는다.
- 모델 입력·범주 정렬·임계값/기권 분류: `bledetect.models.lgbm.detector.Detector`(`_X`·`predict`) 그대로.
- 버퍼 보관 길이·창 선택은 `bledetect.stream.StreamEngine` 규칙과 같다:
  `end − (max(window, history) + tsl_cap) < t_aligned ≤ end`. stream 모듈은 torch 를 끌어오므로 import 하지 않는다.

1세션 보정 번들(featurizer-1.1.0 + gate.json, S15P31B104-236)
- 특징기 1.1.0 은 광고 주기(번들 P*)·방 안 RSSI 순위·수신기 비율을 더한다. 모델 입력에는 RSSI 가 없고, RSSI 는 gate 에서만 쓴다
  (그래서 1.1.0 + gate.json 일 때만 featurizer use_rssi 를 허용).
- 판정 층: 창 점수 ≥ t_hi **그리고** gate 통과일 때만 GLASSES. gate 에 걸린 GLASSES 창은 OTHER 로 바꾼다(raw_score 는 그대로).
  `DetectionResult` 계약·이벤트는 바꾸지 않는다. 거르기 계산은 `bledetect.oneshot.apply_gate`(보정 도구와 같은 함수).
- 주기 특징은 '바로 앞 관측'만 보므로 버퍼 (E − 창 − cap, E] 로 충분하지만, 수신기 시계와 정렬 시각의 ms 단위 차를 위해 1 s 여유를 더 둔다.

검증 실패(파일 없음·해시 불일치·스키마 해시 불일치·금지 특징·버전·시험 예측 실패)는 예외로 프로세스를 멈추지 않고
`ready=False` + `not_ready_reason` 으로 남긴다. 미준비 탐지기의 `predict` 는 `NotReadyError`.
대체 규칙으로 몰래 넘어가지 않는다(개발용 대체는 `detect/dev.py`, 명시적으로만 생성).
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Sequence

import numpy as np

from glasspipe.contract import (BUF_COLUMNS, SCORE_TYPE_LGBM, BundleValidationError, DetectionResult, NotReadyError,
                                Observation, PredClass)

from . import schema as S

log = logging.getLogger(__name__)

COMPONENT = "detector"


class LgbmBundleDetector:
    """번들 하나로 만든 탐지기. 스레드 하나(엔진)에서 쓴다고 가정한다.

    - `load(bundle_dir, expected_sha256)`: 검증 후 로드. `expected_sha256` = bundle_manifest.json 파일 sha256(운영 `.env`).
      `require_pinned=True` 이면 고정값이 없을 때 미준비(운영 권장).
    - `predict(...)`: k-of-n 을 적용하지 않은 창별 결과(alert_state=NONE). 경보·트랙은 `glasspipe.track`.
    - `alert_params`: 번들 alert.json 으로 만든 `bledetect.alert.AlertParams`(트랙 관리자에 넘긴다).
    """

    def __init__(self, bundle_dir: Path):
        self.bundle_dir = Path(bundle_dir)
        self._ready = False
        self._reason: str | None = "not loaded"
        self._manifest: dict = {}
        self._manifest_sha: str | None = None
        self._pinned = False
        self._featurizer = None
        self._det = None
        self._alert: dict | None = None
        self._keep_ms = 0
        self._hop_ms = 0
        self._gate: dict | None = None
        self._room: dict = {}   # room_session_id → RoomThreshold(방 적응 임계 상태)
        self._room_last: dict = {}
        self.stats = {"predict_calls": 0, "windows": 0, "foreign_obs_skipped": 0, "gate_suppressed": 0}

    # ------------------------------------------------------------ 로딩
    @classmethod
    def load(cls, bundle_dir: Path, expected_sha256: str | None = None, *, require_pinned: bool = False,
             allowed_data_status: Sequence[str] = S.DATA_STATUS_VALUES, n_threads: int | None = None,
             ) -> "LgbmBundleDetector":
        obj = cls(bundle_dir)
        try:
            obj._load(expected_sha256, require_pinned, tuple(allowed_data_status), n_threads)
            obj._ready, obj._reason = True, None
        except BundleValidationError as e:
            obj._fail(str(e))
        except Exception as e:  # noqa: BLE001 — 로딩 중 어떤 오류도 프로세스를 멈추지 않는다
            obj._fail(f"load error: {type(e).__name__}")
            log.exception("detector bundle load failed")
        return obj

    def _fail(self, reason: str) -> None:
        self._ready, self._reason = False, reason
        self._det = None
        log.warning("detector not ready: %s", reason)

    def _load(self, expected: str | None, require_pinned: bool, allowed_status: tuple, n_threads: int | None):
        d = self.bundle_dir
        mpath = d / S.MANIFEST_NAME
        if not d.is_dir():
            raise BundleValidationError("bundle directory missing")
        if not mpath.is_file():
            raise BundleValidationError("bundle_manifest.json missing")
        mbytes = mpath.read_bytes()
        self._manifest_sha = S.sha256_bytes(mbytes)
        if expected:
            if expected.strip().lower() != self._manifest_sha:
                raise BundleValidationError("manifest sha256 mismatch")
            self._pinned = True
        elif require_pinned:
            raise BundleValidationError("manifest sha256 not pinned")
        try:
            m = json.loads(mbytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise BundleValidationError("manifest is not valid JSON") from None
        self._manifest = m
        if m.get("bundle_schema") != S.BUNDLE_SCHEMA:
            raise BundleValidationError("unsupported bundle_schema")
        if m.get("data_status") not in allowed_status:
            raise BundleValidationError("data_status not allowed")
        files = m.get("files") or {}
        for name in S.MODEL_FILES:
            p = d / name
            if not p.is_file():
                raise BundleValidationError(f"{name} missing")
            if name not in files:
                raise BundleValidationError(f"{name} not listed in manifest")
            if S.sha256_file(p) != files[name]:
                raise BundleValidationError(f"{name} sha256 mismatch")

        gate = None
        for name in S.OPTIONAL_FILES:
            if name in files:
                p = d / name
                if not p.is_file():
                    raise BundleValidationError(f"{name} missing")
                if S.sha256_file(p) != files[name]:
                    raise BundleValidationError(f"{name} sha256 mismatch")
        if "gate.json" in files:
            gate = json.loads((d / "gate.json").read_text(encoding="utf-8"))
            if gate.get("gate_schema") != S.GATE_SCHEMA:
                raise BundleValidationError("unsupported gate_schema")
        detj = json.loads((d / "detector.json").read_text(encoding="utf-8"))
        fj = json.loads((d / "featurizer.json").read_text(encoding="utf-8"))
        alert = json.loads((d / "alert.json").read_text(encoding="utf-8"))

        from bledetect.features import FEATURIZER_VERSIONS, NA, UNK, Featurizer
        from bledetect.schema import check_feature_names

        if fj.get("version") not in S.SUPPORTED_FEATURIZER_VERSIONS or fj.get("version") not in FEATURIZER_VERSIONS:
            raise BundleValidationError("unsupported featurizer version")
        if m.get("featurizer_version") != fj.get("version"):
            raise BundleValidationError("featurizer version differs from manifest")
        if S.feature_schema_sha256(detj, fj) != m.get("feature_schema_sha256"):
            raise BundleValidationError("feature_schema_sha256 mismatch")
        if detj.get("model_id") != m.get("model_id") or detj.get("version") != m.get("model_version"):
            raise BundleValidationError("model id/version differs from manifest")
        if detj.get("score_type", SCORE_TYPE_LGBM) != SCORE_TYPE_LGBM:
            raise BundleValidationError("unsupported score_type")
        bad = check_feature_names(detj["features"], use_rssi=bool(detj.get("cfg", {}).get("allow_rssi", False)))
        # RSSI 는 모델 입력 금지. 1.1.0 + gate.json 이면 특징기 RSSI 는 거르기 전용으로 허용한다.
        rssi_for_gate_only = fj.get("version") == "featurizer-1.1.0" and gate is not None
        if bad or (fj.get("use_rssi") and not rssi_for_gate_only):
            raise BundleValidationError("forbidden feature in model")
        missing = [k for k in S.ALERT_KEYS if k not in alert]
        if missing:
            raise BundleValidationError("alert.json missing keys")

        f = Featurizer.load(d / "featurizer.json")
        if not set(detj["features"]) <= set(f.tabular_features):
            raise BundleValidationError("model features not produced by featurizer")
        for c, cats in detj.get("categories", {}).items():
            if c not in f.vocab or list(cats) != list(f.vocab[c]) + [UNK, NA]:
                raise BundleValidationError("categorical vocabulary differs between model and featurizer")
        if abs(float(alert["hop_s"]) * 1000 - f.p.hop_ms) > 0.5:
            raise BundleValidationError("alert hop differs from featurizer hop")
        if f.p.hop_ms != 1000:
            raise BundleValidationError("hop_s must be 1 s (1 s tick)")

        if gate is not None:
            from bledetect.oneshot import gate_required_columns
            if not set(gate_required_columns(gate)) <= set(f.tabular_features):
                raise BundleValidationError("gate columns not produced by featurizer")
        from bledetect.models.lgbm.detector import Detector as BleLgbm
        det = BleLgbm.load(d)
        if n_threads:
            det.n_jobs = int(n_threads)
        self._featurizer, self._det, self._alert, self._gate = f, det, alert, gate
        self._keep_ms = max(f.p.window_ms, getattr(f, "history_ms", 0)) + f.p.cap_ms + \
            (1000 if getattr(f, "period_pstar_ms", None) else 0)
        self._hop_ms = f.p.hop_ms

        # 시험 예측 1회(합성 창 — 정확도와 무관, 경로 동작 확인용)
        self._smoke()

    def _smoke(self) -> None:
        import pandas as pd
        rows = []
        for i in range(20):
            rows.append({c: None for c in BUF_COLUMNS} | {
                "t_aligned_ms": 500 * i, "src_key": "0" * 16, "receiver_id": "SMOKE", "pdu_type": "ADV_IND",
                "rssi_dbm": -60, "is_exact_dup": False, "session_id": "smoke"})
        res = self._predict_frame("smoke", pd.DataFrame(rows, columns=list(BUF_COLUMNS)), 9500, 0)
        if len(res) != 1 or not math.isfinite(res[0].raw_score):
            raise BundleValidationError("smoke prediction failed")

    # ------------------------------------------------------------ 상태
    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def not_ready_reason(self) -> str | None:
        return self._reason

    @property
    def bundle_id(self) -> str | None:
        return self._manifest.get("bundle_id")

    @property
    def manifest_sha256(self) -> str | None:
        return self._manifest_sha

    @property
    def hop_ms(self) -> int:
        return self._hop_ms

    @property
    def threshold(self) -> float | None:
        """번들 판정 임계 t_hi(이 값 이상이면 GLASSES). 미준비면 None. 시연 모드(`detect.demo`)가 기준으로 쓴다."""
        t = getattr(self._det, "t_hi", None) if self._ready else None
        return float(t) if t is not None else None

    @property
    def keep_ms(self) -> int:
        """창 계산에 필요한 관측 길이(ms). 엔진이 `window(E − keep_ms, E)` 로 넘기면 된다."""
        return self._keep_ms

    @property
    def alert_params(self):
        """번들 alert.json → `bledetect.alert.AlertParams`. 미준비면 NotReadyError."""
        if not self._ready or self._alert is None:
            raise NotReadyError(COMPONENT, self._reason or "not ready")
        from bledetect.alert import AlertParams
        return AlertParams.from_cfg(self._alert, float(self._alert["hop_s"]))

    def describe(self) -> dict:
        m = self._manifest
        out = {"ready": self._ready, "not_ready_reason": self._reason, "bundle_id": m.get("bundle_id"),
               "bundle_schema": m.get("bundle_schema"), "model_id": m.get("model_id"),
               "model_version": m.get("model_version"), "featurizer_version": m.get("featurizer_version"),
               "feature_schema_sha256": m.get("feature_schema_sha256"), "data_version": m.get("data_version"),
               "data_status": m.get("data_status"), "manifest_sha256": self._manifest_sha,
               "manifest_sha256_pinned": self._pinned, "thresholds": m.get("thresholds"),
               "score_type": SCORE_TYPE_LGBM, "alert": self._alert, "dev": False,
               "gate": None if self._gate is None else {"pstar_ms": self._gate.get("pstar_ms"),
                                                         "n_ranges": len(self._gate.get("ranges", {})),
                                                         "rssi": self._gate.get("rssi"),
                                                         "evidence": self._gate.get("evidence")}}
        if self._featurizer is not None:
            out["window_cfg"] = dict(self._featurizer.window_cfg)
            out["keep_ms"] = self._keep_ms
            out["n_features"] = len(self._det.features) if self._det is not None else None
        out["stats"] = dict(self.stats)
        return out

    # ------------------------------------------------------------ 예측
    def predict(self, room_session_id: str, observations: Sequence[Observation], window_end_ms: int,
                t0_ms: int) -> list[DetectionResult]:
        """창 끝 window_end_ms(UTC, t0 + k·hop 격자 권장)의 송신원별 결과. 관측 없는 송신원은 결과 없음(음성 아님)."""
        if not self._ready:
            raise NotReadyError(COMPONENT, self._reason or "not ready")
        import pandas as pd
        end_rel = int(window_end_ms) - int(t0_ms)
        lo = end_rel - self._keep_ms
        rows = []
        for o in observations:
            if o.room_session_id != room_session_id:
                self.stats["foreign_obs_skipped"] += 1
                continue
            t = o.t_obs_ms - t0_ms
            if lo < t <= end_rel:
                rows.append(o.buf_row(t0_ms))
        self.stats["predict_calls"] += 1
        if not rows:
            return []
        res = self._predict_frame(room_session_id, pd.DataFrame(rows, columns=list(BUF_COLUMNS)), end_rel, t0_ms)
        self.stats["windows"] += len(res)
        return res

    def _apply_gate(self, preds, tab, df=None, src=None, ends=None, room_session_id: str | None = None):
        """판정 층: gate 를 통과하지 못한 GLASSES 창을 OTHER 로(점수·다른 판정은 그대로).

        gate.json 에 `rotation` 이 있으면 주소 바뀜 이어짐(새 토큰이 같은 서명의 막 사라진 토큰을 잇는 경우)도 거른다 —
        버퍼 관측(df)이 필요하다(`bledetect.oneshot.rotation_flags`, 오프라인 평가와 같은 함수).
        `room` 이 있으면 방 적응 임계(`bledetect.oneshot.RoomThreshold`, 고사실별 상태): 거르기 뒤 점수가 직전 30 s 다른
        토큰 최댓값보다 커야 GLASSES. 틱(창 끝)은 순서대로 들어온다고 가정한다(엔진 catch-up 으로 건너뛴 틱은 이력에 없다).
        """
        import dataclasses
        from bledetect.oneshot import apply_gate, rotation_flags
        from bledetect.schema import GLASSES, OTHER
        ok = apply_gate(tab, self._gate)
        rot = self._gate.get("rotation")
        if rot and df is not None:
            cand = np.array([p.pred_class == GLASSES for p in preds], bool) & ok
            if cand.any():
                flags = np.zeros(len(preds), bool)
                ci = np.flatnonzero(cand)
                flags[ci] = rotation_flags(df, np.asarray(src)[ci], np.asarray(ends)[ci], rot)
                ok &= ~flags
        room = self._gate.get("room")
        if room and room_session_id is not None and len(preds):
            from bledetect.oneshot import RoomThreshold
            rt = self._room.get(room_session_id)
            if rt is None:
                rt = self._room[room_session_id] = RoomThreshold(int(room["horizon_ms"]))
            # 끝난 고사실 상태 정리: 10 분 넘게 갱신이 없는 다른 방 상태는 버린다(방마다 창 끝 기준이 달라 단조 시계로 잰다)
            import time as _time
            now = _time.monotonic()
            self._room_last[room_session_id] = now
            for k in [k for k, v in self._room_last.items() if k != room_session_id and v < now - 600.0]:
                self._room.pop(k, None)
                self._room_last.pop(k, None)
            gated = np.array([p.raw_score for p in preds], np.float64) * ok
            blocked = rt.suppress(int(np.asarray(ends)[0]), np.asarray(src).astype(str), gated)
            ok &= ~blocked
        out = []
        for p, g in zip(preds, ok):
            if p.pred_class == GLASSES and not g:
                p = dataclasses.replace(p, pred_class=OTHER)
                self.stats["gate_suppressed"] += 1
            out.append(p)
        return out

    def _predict_frame(self, room_session_id: str, df, end_rel: int, t0_ms: int) -> list[DetectionResult]:
        import pandas as pd
        from bledetect.interface import WindowBatch

        f = self._featurizer
        out = f.transform_at(df, end_rel)
        n = len(out["window_end"])
        if n == 0:
            return []
        meta = pd.DataFrame({"session_id": room_session_id, "src_key": out["src_key"].astype(str),
                             "window_start": out["window_end"] - f.p.window_ms, "window_end": out["window_end"],
                             "n_obs": out["n_obs"], "n_receivers": out["n_receivers"]})
        batch = WindowBatch(meta, out["tabular"], out["seq"], out["mask"], out["tsl"], out["pad"], f.seq_features)
        preds = self._det.predict(batch)
        if self._gate is not None:
            preds = self._apply_gate(preds, out["tabular"], df, out["src_key"], out["window_end"], room_session_id)
        m = self._manifest
        res = []
        for i, p in enumerate(preds):
            res.append(DetectionResult(
                room_session_id=room_session_id, src_key=p.src_key, window_end_ms=int(p.window_end) + int(t0_ms),
                n_obs=int(p.n_obs_used), n_receivers=int(out["n_receivers"][i]), pred_class=PredClass(p.pred_class),
                raw_score=float(p.raw_score), model_id=str(m["model_id"]), model_version=str(m["model_version"]),
                bundle_id=str(m["bundle_id"]), score_type=p.score_type))
        return res
