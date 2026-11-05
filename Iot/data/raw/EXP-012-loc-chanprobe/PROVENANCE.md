# EXP-012-loc-chanprobe 원본 데이터 출처 기록

> `data/raw/EXP-012-loc-chanprobe/` 의 원본 파일마다 출처와 변환 과정을 적는다.
> 원본은 수정하지 않는다. 수정이 필요하면 새 파일을 만들고 이 문서에 변환을 기록한다.

| 파일 | 수집 일시 | 수집 장비 ID | 수집 소프트웨어·버전·명령 | 변환 과정 | SHA-256 | 비고 |
|---|---|---|---|---|---|---|
| observations.csv | | | | 예: 캡처 → 메타데이터 추출 → `make anonymize` | `sha256sum observations.csv` | |
| trials.csv | | | | 수기 기록 → CSV | | |

## 필드 추출 범위

- 저장한 필드: (`tools/aiglass/schema.py` 의 OBSERVATION_COLUMNS 중 사용한 것)
- 저장하지 않은 필드: 페이로드, 원본 주소, SSID, 사용자 지정 이름 등
- 원본 캡처 파일(pcap 등)을 따로 보관하는 경우: 보관 위치(저장소 밖), 접근 권한, 파기 예정일

## 비식별화

- 방법: 실험별 키 HMAC-SHA256 토큰 (`make anonymize`)
- 키 보관 위치(저장소 밖):
- 키 파기 예정일:
