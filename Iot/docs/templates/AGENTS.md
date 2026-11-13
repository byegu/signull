# templates/ 지침

적용 범위: `templates/`. 목록은 `templates/README.md`.

- `{{experiment_id}}`, `{{date}}` 는 `make new` 가, `result_report.md` 의 `{{…}}` 는 `make report` 가 채운다. 자리표시자 이름을 바꾸면 `tools/aiglass/new_experiment.py`, `report.py` 도 함께 고친다.
- `experiment_config.json` 의 키를 바꾸면 `tools/aiglass/schema.py` 검증과 `experiments/README.md` 설명을 맞춘다.
- 승인 항목(ethics)은 두지 않는다 — 승인은 외부 승인 사이트에서 관리한다(2026-11-03).
- 템플릿 수정 후 `make test` 와 임시 실험으로 `make new` 를 확인하고 임시 실험은 지운다.
