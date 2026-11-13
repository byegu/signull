# templates/

작업 규칙: `AGENTS.md`.

| 파일 | 용도 | 사용 |
|---|---|---|
| `experiment_plan.md` | 실험 계획서 | `make new` 가 `experiments/<EXP>/README.md` 로 복사 |
| `experiment_config.json` | 실험 설정 | `make new` 가 `experiments/<EXP>/config.json` 로 복사 |
| `collection_log.md` | 수집 당일 기록 | `make new` 가 복사 |
| `data_provenance.md` | 원본 출처 기록 | `make new` 가 `data/raw/<EXP>/PROVENANCE.md` 로 복사 |
| `result_report.md` | 결과 보고서 | `make report` 가 `{{자리표시자}}` 를 채움 (수기 작성도 가능) |
| `device_target.md` | 대상 기기 기록 | `devices/targets/` 로 직접 복사 |
| `device_collector.md` | 수집 장비 기록 | `devices/collectors/` 로 직접 복사 |
