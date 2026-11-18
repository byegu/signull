"""glasspipe.detect (I2) — 탐지 모델 번들 로딩·검증과 창별 예측(k-of-n 미적용).

- `LgbmBundleDetector.load(bundle_dir, expected_sha256)`: 운영 탐지기(계약 `Detector`).
- `create_dev_detector(allow_dev=, env=)`: 개발용 대체(dev-fake), prod 거부. 모듈 `glasspipe.detect.dev`.
- `DemoBoost`: 시연 모드 판정 보정(등록 안경 가중 점수·비등록 임계 상향). 모듈 `glasspipe.detect.demo`.
"""
from .demo import DemoBoost
from .dev import DEV_MODEL_ID, DevDetector, check_dev_allowed, create_dev_detector
from .lgbm import LgbmBundleDetector

__all__ = ["LgbmBundleDetector", "DemoBoost", "DevDetector", "create_dev_detector", "check_dev_allowed", "DEV_MODEL_ID"]
