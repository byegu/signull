# data/ 지침

적용 범위: `data/raw/`(원본), `data/processed/`(전처리·부분집합). 스키마 상세는 `data/README.md`, `make data-schema`.

- `data/raw/<EXP>/` 는 수정·덮어쓰기 금지. 변환이 필요하면 새 파일을 만들고 `PROVENANCE.md` 에 출처·변환·SHA-256 을 적는다.
- `data/processed/` 는 손으로 고치지 않는다. `make preprocess`, `make data-filter` 로만 만든다(재생성 가능).
- 원본에 저장 금지: 통신 내용·페이로드, 원본 MAC/BD_ADDR, SSID, 기기 이름 원문, 사람 정보. 주소는 `make anonymize`(실험별 HMAC 키)로 토큰화한다. 키는 저장소 밖에 둔다.
- 스키마 밖 컬럼이 필요하면 `config.json` 의 `inputs.extra_columns_allowed` 에 넣고 이유를 계획서에 적는다.
- 측정값을 만들어 넣지 않는다. 합성 데이터는 `make example-data`(합성 실험 전용)로만 만든다.
- 실측 원본은 git 에서 제외된다(`.gitignore`). 보존 기간이 지나면 파기하고 `PROVENANCE.md` 에 기록한다.
