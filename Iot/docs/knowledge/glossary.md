# 용어집

| 용어 | 설명 |
|---|---|
| 탐지 (detection) | 시간 창 안에 대상 기기(어느 기종이든)가 있는지 판정하는 이진 과제 |
| 기종 식별 (classification) | 탐지된 신호가 어느 모델인지 판정하는 다중 클래스 과제 |
| 시행 (trial) | 한 조건에서 정해진 시간 동안 수집한 1회분. 지표 계산 단위 |
| 조건 (condition) | 거리·방향·장애물·기기 상태 등 실험 변수 조합. `config.json` 의 `conditions[]` |
| 양성 / 음성 / 대조 시행 | 대상 기기 있음 / 없음 / 수집 장비 점검용 기준 송신기 |
| 혼동 유발 기기 (distractor) | 음성 시행에 넣는, 대상과 일부 특징을 공유하는 기기 (hard negative) |
| 관측 방식 (modality) | `ble`, `wifi` 등 신호 종류. 조합(`ble+wifi`)별로 성능을 비교 |
| 수집 장비 (observer) | 신호를 받는 스캐너/어댑터 |
| 시그니처 규칙 | 관측값 필드 조건의 조합. 기준선 탐지기가 사용 |
| 결정 시각 | 탐지기가 "있음"을 결정한 시각 |
| 탐지 지연 | 결정 시각 − 대상 작동 시각 (`event_time_s`) |
| TP / FP / TN / FN | 참양성 / 거짓양성(오탐) / 참음성 / 거짓음성(미탐) |
| 정밀도, 재현율, F1, 오탐률 | `knowledge/metrics.md` 참고 |
| Wilson 구간 | 이항 비율의 신뢰구간. 표본이 작을 때 정규근사보다 안정적 |
| RSSI | 수신 신호 세기(dBm). 거리 외 요인(몸 가림, 다중경로)에 크게 흔들림 |
| Company ID | BLE Manufacturer Specific Data 앞 2바이트, Bluetooth SIG가 할당 |
| OUI | MAC 주소 상위 24비트 제조사 식별자, IEEE 등록 |
| 로컬 관리 비트 | MAC 첫 옥텟 bit 1. 1이면 랜덤/로컬 주소 |
| RPA | BLE Resolvable Private Address. 주기적으로 바뀌는 랜덤 주소 |
| NRPA / 랜덤 정적 주소 | NRPA: 주기적으로 바뀌고 짝지은 기기도 되돌릴 수 없는 익명 주소. 랜덤 정적: 전원 켤 때 정해져 유지되는 랜덤 주소. 구분은 랜덤 주소 상위 2비트 (Core Spec Vol 6 Part B 1.3, 절 번호 원문 미확인) |
| 광고 패킷 (advertising) | BLE 기기가 광고 채널 37·38·39에서 반복 방송하는 패킷. 수동 스캐너가 받는 것은 이것뿐. 연결 후 데이터 패킷(채널 0–36 호핑)은 별개 |
| PDU 종류 | 광고 패킷 형식: ADV_IND(연결 가능), ADV_NONCONN_IND(연결 불가), ADV_SCAN_IND(스캔 가능), ADV_DIRECT_IND(지정 연결), SCAN_RSP(스캔 응답), 확장 광고(BLE 5) |
| 광고 간격 | 같은 기기가 광고를 반복하는 주기 = advInterval(20 ms–10.24 s) + advDelay(0–10 ms 무작위) [규격]. 수신 간격은 놓침 때문에 이보다 길게 측정됨 |
| AD 타입 | 광고 데이터 안 항목의 종류 번호 (01 Flags, 03 16비트 UUID, 09 이름, FF 제조사 데이터 등, Bluetooth Assigned Numbers) |
| PHY | BLE 물리 계층 전송 방식: 1M, 2M, Coded(장거리) |
| 수동 스캔 (passive scan) | 광고만 듣고 아무것도 송신하지 않는 스캔. 스캔 응답은 받지 못함 |
| 상태 표시 (marker) | `make live` 에서 기기 상태를 바꾼 순간을 기록한 줄. 다음 표시까지가 그 상태 구간 |
| Probe Request | Wi-Fi 클라이언트가 AP를 찾는 관리 프레임 |
| IE | 802.11 관리 프레임의 Information Element |
| HMAC 토큰 | 비밀 키로 만든 해시 기반 가명 식별자 (`device_token`) |
| 합성 데이터 | `data_status: synthetic_example`. 계산 흐름 시연용 가짜 데이터 |
