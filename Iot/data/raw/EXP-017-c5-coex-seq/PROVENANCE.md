# EXP-017-c5-coex-seq 원본 데이터 출처 기록

> `data/raw/EXP-017-c5-coex-seq/` 의 원본 파일마다 출처와 변환 과정을 적는다.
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

## ble_coex/*.jsonl (2026-11-05)
- `make ble-coex-run` 기록 3개(anchor_pre, near, anchor_post). 센서 OBS-C1-WIFI·게이트웨이 OBS-GW-1 USB.
- 기준 송신원(연구실 노트북 핫스팟, 토큰 a868e5946f76a2b1)의 관측만 토큰째, 다른 송신원은 창별 개수만. 데이터그램은 머리 정보·관측 시각만. 원본 주소·SSID·내용 없음.
- 실험 키: `~/.config/aiglass/keys/EXP-017-c5-coex-seq.key`(저장소 밖), 보드에는 RAM 으로만.

