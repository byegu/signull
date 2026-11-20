"""glasspipe.calibrate — 서버 1세션 보정(S15P31B104-240, docs/glasses-pipeline/08-server-calibration-pipeline.md).

설정으로 켤 때만(`GLASSPIPE_CALIB_ENABLED=true`) 엔진이 `CalibrationManager` 를 만든다. 기본은 꺼짐.
- `train`: 시행 라벨 + 대상 관측 → 맵(`build_fpmap` 과 같은 `build_doc`) + 품질 게이트.
- `store`: 버전 맵 파일·고사실/배치버전별 활성 기록·롤백.
- `manager`: 라벨 입력·관측 기록·학습 스레드·상태.
"""
from .manager import CalibrationManager, CalibrationRequestError
from .store import CalibrationStore, StoreError
from .train import CalibrationError, CalParams, CalRow, Trial, TrainResult, train_fpmap

__all__ = ["CalibrationError", "CalibrationManager", "CalibrationRequestError", "CalibrationStore", "CalParams",
           "CalRow", "StoreError", "Trial", "TrainResult", "train_fpmap"]
