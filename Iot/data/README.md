# data/ — 원본과 가공 데이터

```
data/
├── raw/<EXP>/          원본 관측값 (수정 금지, 출처는 PROVENANCE.md)
│   ├── observations.csv
│   ├── trials.csv
│   └── PROVENANCE.md
└── processed/<EXP>/    make preprocess 산출물 (언제든 재생성 가능, git 제외)
    ├── observations_clean.csv     + experiment_id 컬럼
    ├── trials_labeled.csv         시행 + 정답(true_present, true_label) + 조건 속성(거리, 환경 …)
    ├── preprocess_manifest.json   입력 해시·단계별 행 수·실행 환경
    └── subsets/<이름>/            make data-filter 결과 (같은 두 CSV + subset_manifest.json)
```

관측 시각 = 시행의 `started_at` + `t_rel_s`. 기기 모델·거리·환경 같은 시행 속성은 `trials_labeled.csv` 에서 `trial_id` 로 연결된다.
스키마와 필터 가능한 필드는 `make data-schema EXP=<ID>` 로 확인한다. 작업 규칙: `AGENTS.md`.

## observations.csv (관측값 1행 = 수신한 광고/관리 프레임 1개의 메타데이터)

| 컬럼 | 필수 | 설명 |
|---|---|---|
| trial_id | ✓ | trials.csv 의 시행 ID |
| t_rel_s | ✓ | 시행 시작 기준 경과 시간(초) |
| observer_id | ✓ | 설정 `observers[].id` |
| modality | ✓ | `ble` 또는 `wifi` |
| device_token | ✓ | 실험별 키로 만든 HMAC 토큰 (원본 MAC/BD_ADDR 아님) |
| rssi_dbm | | 수신 세기 |
| channel | | BLE 37/38/39 또는 Wi-Fi 채널 |
| ble_pdu_type | | ADV_IND, ADV_NONCONN_IND, SCAN_RSP … |
| ble_company_id | | Manufacturer Specific Data 의 Company ID, 16진수 (`0xFFFF`) |
| ble_service_uuids | | 세미콜론 구분 |
| ble_name_pattern | | 이름 원문 대신 수집 시 매칭된 패턴 ID |
| ble_tx_power_dbm | | |
| wifi_frame_subtype | | probe_req, beacon, action … |
| wifi_oui | | 전역 할당 주소일 때의 OUI (랜덤 주소면 비움) |
| wifi_mac_randomized | | 로컬 관리 비트 0/1 |
| wifi_ie_signature | | IE 구성의 해시 |

선택 컬럼(표준 목록 밖, 쓰는 실험은 `inputs.extra_columns_allowed` 에 등록):

| 컬럼 | 설명 |
|---|---|
| wifi_seq | 802.11 프레임 일련번호(Sequence Control 상위 12비트, 0–4095). 프레임 머리 정보이며 내용 아님. 같은 송신원의 공백으로 놓친 프레임 수를 센다(node_wifi 0.5.0-ble 부터, 2026-11-05, `docs/planning/c5_ble_uplink.md`) |

목록 밖의 컬럼은 `make validate` 에서 오류가 난다. 꼭 필요하면 설정의 `inputs.extra_columns_allowed` 에 등록하고 이유를 계획서에 적는다.
`mac`, `bd_addr`, `payload`, `ssid`, `local_name`, `name` 등은 **금지 컬럼**이고, 어떤 칸에든 MAC 주소 형태의 값이 있으면 오류다.

## trials.csv (시행 1행)

| 컬럼 | 필수 | 설명 |
|---|---|---|
| trial_id | ✓ | 실험 내 고유 |
| condition_id | ✓ | 설정 `conditions[].condition_id` — 정답 레이블과 조건 속성은 여기서 온다 |
| repetition | ✓ | 1부터 |
| event_time_s | | 대상 기기 작동/진입 시각(초). 탐지 지연 기준. 음성·대조 시행은 비움 |
| collected_on | | YYYY-MM-DD |
| started_at | | 시행 시작 시각(현지, ISO 8601) |
| notes | | 개인정보 기재 금지 |

## 원칙

- 원본은 덮어쓰지 않는다. 변환하면 새 파일을 만들고 PROVENANCE.md 에 적는다.
- 실제 원본(`data/raw/` 의 예시 외 폴더)은 기본적으로 git 에서 제외된다(`.gitignore`). 보관 위치와 SHA-256 을 PROVENANCE.md 에 남긴다.
- pcap 등 원시 캡처는 저장소에 두지 않는다. 비식별화 방법과 한계: `knowledge/data_handling.md`.
