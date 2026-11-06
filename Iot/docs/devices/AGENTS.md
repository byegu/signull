# devices/ 지침

적용 범위: `devices/targets/`(대상 안경), `devices/collectors/`(수집 장비).

- 새 기록은 `templates/device_target.md`, `templates/device_collector.md` 를 복사해 만든다.
- 파일 이름 = `config.json` 의 `targets[].label` / `observers[].id`. 설정의 `device_ref` 가 이 파일을 가리켜야 한다(`make validate` 가 확인).
- 펌웨어·앱·드라이버 버전과 스캔/캡처 설정은 날짜와 함께 **변경 이력**에 남긴다. 실험 중 바뀌면 실험 기록에도 적는다.
- 일련번호, 계정, MAC 주소, 소유자 정보는 쓰지 않는다. 자산 대장 번호만 쓴다.
- 사양은 출처(제조사 문서, 인증 자료)와 직접 확인한 값을 구분한다. 확인 못 한 값은 "미확인".
- `EXAMPLE-*` 는 합성 데이터용 가상 기기다. 실제 기기처럼 수정하지 않는다.
