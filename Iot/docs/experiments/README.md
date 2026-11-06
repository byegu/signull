# experiments/ — 실험별 기록

실험 하나 = 폴더 하나 (`EXP-<3~4자리 번호>[-<소문자-설명>]`, 예: `EXP-001`). 작업 규칙: `AGENTS.md`.

```
experiments/EXP-001/
├── README.md          실험 계획서 (목적·가설·환경·절차) — templates/experiment_plan.md
├── config.json        분석에 쓰이는 모든 설정 (조건, 장비, 탐지 규칙, 평가 축)
└── collection_log.md  수집 당일 기록 — templates/collection_log.md
```

결과와 보고서는 각각 `results/<EXP>/`, `reports/<EXP>/` 에 생긴다.

## config.json 주요 키

| 키 | 내용 |
|---|---|
| `data_status` | `real` (실측) / `synthetic_example` (합성 시연). 합성이면 모든 출력에 경고가 붙는다 |
| `research_question`, `hypotheses` | 연구 질문, 가설 |
| `inputs` | 원본 CSV 경로, 추가 허용 컬럼 |
| `targets[]` | 대상 기기 레이블·모델·펌웨어·설정·`device_ref` |
| `observers[]` | 수집 장비 ID·관측 방식(`ble`/`wifi`)·설정·`device_ref` |
| `conditions[]` | 조건 ID, `sample_type`(positive/negative/control), `target_label`, `distance_m`, `orientation`, `obstruction`, `rf_environment`, `device_state`, `distractor`, `duration_s`, `repetitions` — 필요한 키를 더 넣으면 `group_by` 축으로 쓸 수 있다 |
| `detector` | 기준선 규칙 탐지기 (`window_s`, `min_rssi_dbm`, `min_matching_observations`, `signatures`) |
| `evaluation` | `modality_sets` (비교할 관측 방식 조합), `group_by` (그룹별 지표 축) |

## 실험 목록

| ID | 제목 | 상태 | 데이터 |
|---|---|---|---|
| EXP-0000-example | 파이프라인 시연 | 예시 | 합성 |
| EXP-001 | AI 안경 3종의 상태별 BLE·Wi-Fi 신호 특성 파악 (0단계) | 계획 | 실측 예정 |
| EXP-010-x01-signals | X01 Ultra 상태별 BLE·Wi-Fi 신호 특성 파악 (ESP32-C5, 실시간 관측) | 계획 | 실측 예정 |
| EXP-011-wifi-traffic | X01 Ultra 미디어 전송 중 Wi-Fi 데이터 프레임 집계 관측 가능성 (ESP32-C5 TRAFFIC) | 계획 | 실측 예정 |
| EXP-012-loc-chanprobe | 모서리 BLE 4개의 기준 비컨 위치 오차: 채널 탐침 펌웨어 전(A) vs 후(B) | 계획 (C5 3개 추가·탐침 실기 검증 필요) | 실측 예정 |
| EXP-013-coex-duty | E1: node_combo 앱 시분할의 BLE·Wi-Fi 수신 손실(기준 송신기 2개, 슬롯 비율·jitter) | 계획 (기준 공유기·조건별 SLOT 전달·분석 명령 필요) | 실측 예정 |
| EXP-014-net-uplink | 무선 업링크(node_ble NET_UPLINK) 줄 손실·BLE 간섭·대역 오염 — 노트북 USB 센서 + 배터리 무선 센서 (첫 실험) | 계획 (공유기·배터리 모드 n_drop 점검·분석 명령 필요) | 실측 예정 |
| EXP-015-multi-uplink | 여러 Wi-Fi 센서(XIAO C3, node_ble 0.5.4-net) 동시 UDP 업링크 수신 검증: 센서 1/2/4대 × near/corner × BLE 부하 + 링크 끊김 | 계획 (보유 대수·판정 기준 확정 필요) | 실측 예정 |
| EXP-016-c5-ble-uplink | C5 Wi-Fi 엿듣기 + BLE 업링크(node_gw) 공존 손실: BT 끔 기준선 vs 광고만·연결 간격 50/100/400 ms | 완료(2026-11-05) — 전달 손실 0, 엿듣기 손실은 흔들림 범위 안(약한 기준 신호) | 실측(집계만) |
| EXP-017-c5-coex-seq | C5 엿듣기 + BLE 업링크: 핫스팟 비컨 일련번호로 센 놓침 비율 (BLE 상태·AUTO/WIN·간격 50–1000 ms) | 가까운 거리 완료(2026-11-05), 먼 거리 대기 | 실측(기준 송신원만 토큰, 나머지 개수) |
