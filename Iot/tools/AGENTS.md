# tools/ 지침

적용 범위: `tools/aiglass/` (CLI 진입점 `__main__.py`, 표준 라이브러리만 사용).

- 새 기능은 `tools/aiglass/` 의 작은 모듈 함수로 만들고 `__main__.py` 에 하위 명령, `Makefile` 에 인자 전달만 추가한다. Makefile 에 분석 로직을 쓰지 않는다.
- 실험 값(거리, 임계값, 규칙)을 코드에 하드코딩하지 않는다. `config.json` 에서 읽는다.
- 입력 오류는 원인과 해결 방법을 담은 메시지로 `DataError`/`ConfigError` 를 던지고 종료 코드 2를 반환한다(예: 사용 가능한 필드 목록 제시).
- 결과를 쓰는 명령은 `common.build_manifest` 로 실행 명령·시각·환경·설정/입력 해시를 함께 저장한다. 원본(`data/raw`)에는 쓰지 않는다.
- 합성 데이터 실험의 출력에는 `SYNTHETIC_BANNER` 를 붙인다.
- 외부 패키지를 추가하지 않는다. 꼭 필요하면 사람에게 먼저 묻는다.
- 변경 후 `make test` 를 통과시키고, 지표 공식을 바꾸면 `tests/test_metrics.py` 에 손계산 테스트를 추가한다.
- 개인 식별, 장기 추적, 통신 내용 해독·저장 기능은 만들지 않는다.
