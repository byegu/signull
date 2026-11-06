# EXP-0000-example 원본 데이터 출처  ⚠ 합성 데이터

**이 폴더의 CSV는 실제 측정값이 아니다.** `make example-data` 가
`experiments/EXP-0000-example/config.json` 의 `synthetic_generator`(seed 20261016)로 생성한 값이다.

| 파일 | 생성 방법 | 비고 |
|---|---|---|
| observations.csv | `tools/aiglass/example_data.py` | 포아송 도착 + 로그거리 경로손실 + 가우시안 잡음 모델(임의 파라미터) |
| trials.csv | 같음 | 조건별 반복 시행 목록 |

- device_token 은 원본 주소에서 유도하지 않은 랜덤 값이다.
- Company ID 0xFFFF(테스트용 예약값), UUID FFF0/FFF1, `EXAMPLE-OUI-A` 등은 모두 가짜 값이다.
- 같은 seed와 설정이면 같은 파일이 다시 생성된다.
