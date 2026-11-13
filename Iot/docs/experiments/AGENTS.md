# experiments/ 지침

적용 범위: `experiments/<EXP>/` (계획서 `README.md`, 설정 `config.json`, `collection_log.md`).

- 새 실험은 `make new EXP=EXP-001` 로 만든다. ID 형식 `EXP-<3~4자리>[-설명]`, 한 번 쓴 ID는 재사용하지 않는다.
- 수치 설정(조건, 거리, 반복 횟수, 탐지 규칙, 평가 축)은 `config.json` 에만 둔다. 계획서와 다르면 `config.json` 이 우선이다.
- 수집 **전에** 가설과 판정 기준, 양성·음성·대조 조건, 반복 횟수를 채운다. 승인은 외부 승인 사이트에서 관리하므로 `config.json` 에 `ethics` 항목을 두지 않는다. 결과를 본 뒤 가설·기준을 바꾸면 변경 사실과 이유를 계획서에 남긴다.
- 실측은 `data_status: "real"`, 합성은 `"synthetic_example"`. 상태를 바꿔 합성 데이터를 실측처럼 보이게 하지 않는다.
- 설정을 바꾼 뒤에는 `make validate EXP=…` 가 통과해야 한다.
- 실험이 끝나면 `experiments/README.md` 의 실험 목록을 갱신한다.
