# devices/ — 실험 대상 기기와 수집 장비 기록

| 폴더 | 내용 | 템플릿 |
|---|---|---|
| `targets/` | 실험 대상 AI 안경 (모델, 펌웨어, 설정, 작동 상태 정의, 관찰된 특징) | `templates/device_target.md` |
| `collectors/` | 수집 장비 (어댑터, 안테나, 소프트웨어, 스캔·캡처 설정, 한계) | `templates/device_collector.md` |
| `boards.csv` | ESP32 보드 대장: ID ↔ 보드 태그 hw(펌웨어가 내는 8 hex = SHA-256(고정 문자열 + 칩 MAC) 앞부분, MAC 원문 아님)·칩·역할·펌웨어·저장 시각. `make board-id` 가 쓴다 | 손으로 고치지 않음 |
| `hardware_plan.md` | 위치 특정 시연용 구매 목록·노드 구성·연결 방식·진행 단계 (계획 문서) | — |

규칙 (상세: `AGENTS.md`)
- 파일 이름 = 설정 파일의 `targets[].label` / `observers[].id`. 설정의 `device_ref` 가 이 파일을 가리킨다(`make validate` 가 존재 여부 확인).
- 펌웨어·앱 업데이트는 결과에 영향을 주므로 **변경 이력**에 날짜와 함께 남긴다.
- 기기 일련번호, 계정, 소유자 개인정보는 기록하지 않는다(자산 대장 번호만).
- 공개 자료로 확인한 사실, 직접 관찰한 사실, 미확인 항목을 구분한다.
- `EXAMPLE-*` 파일은 합성 예시용 가상 기기다.
