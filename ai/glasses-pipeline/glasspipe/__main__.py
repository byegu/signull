"""진입점: `python -m glasspipe`. 설정 오류는 종료 코드 2(재시작해도 같으므로 로그로 이유를 남긴다)."""
from __future__ import annotations

import logging
import os
import sys


def main() -> int:
    from .app import jlog, run_service, setup_logging
    from .config import GlasspipeConfig
    from .contract import ConfigError

    setup_logging((os.environ.get("GLASSPIPE_LOG_LEVEL") or "INFO").strip().upper() or "INFO")
    try:
        cfg = GlasspipeConfig.from_env()
    except ConfigError as e:
        jlog(logging.CRITICAL, "config_error", reason=str(e))
        return 2
    logging.getLogger().setLevel(cfg.log_level)
    try:
        return run_service(cfg)
    except ConfigError as e:  # 구성요소 생성 중 거부(예: dev 탐지기 조건)
        jlog(logging.CRITICAL, "config_error", reason=str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
