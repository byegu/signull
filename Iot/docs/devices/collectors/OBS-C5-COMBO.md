# 수집 장비: OBS-C5-COMBO

> 작성 2026-11-03. `OBS-C5-WIFI`·`OBS-C5-BLE` 와 **같은 보드**에 `node_combo` 펌웨어를 올려 BLE 와 Wi-Fi 를 시간을 나눠 함께 받는 구성(`docs/decisions.md` G-20 B, G-23).

| 항목 | 내용 |
|---|---|
| ID | OBS-C5-COMBO |
| 관측 방식 | wifi+ble (시분할. 출력 줄의 `modality` 는 ble 또는 wifi) |
| 호스트 (OS, 커널 버전) | PC USB 연결 (WSL2, `/dev/ttyACM0`) |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | Espressif ESP32-C5-DevKitC-1-N8R8 (칩 rev v1.2), `firmware/node_combo` 0.1.0 (2026-11-03 플래시) |
| 안테나 (종류, 이득, 위치·높이) | 모듈 PCB 안테나 (BLE·Wi-Fi 공용) |
| 수집 소프트웨어 / 버전 / 실행 명령 | `make live EXP=EXP-011-wifi-traffic PORT=/dev/ttyACM0 ID=OBS-C5-COMBO TRAFFIC=1 DSUM=1` (슬롯은 config `live.slot`) |
| 스캔·캡처 설정 | 슈퍼프레임 = Wi-Fi 300 ms → BLE 200 ms 반복 [시작값]. Wi-Fi: promiscuous 20 MHz, `FILTER ALL`, 선택 `TRAFFIC`·`DSUM`. BLE: passive 확장 스캔, 간격=창 60 ms. 채널은 화면 [안경 따라가기]로 바뀜(BLE 슬롯 안 끊김) |
| 저장 필드 (필터 설정) | 페이로드·SSID·기기 이름 원문 미출력, 주소 토큰화 (node_wifi·node_ble 규칙과 같음) + `slot` 줄(슬롯별 실제 수신 시간·수) |
| 시간 동기화 방법 | OBS-C5-WIFI 와 같음 (호스트 수신 시각 + 기기 시각 정렬) |
| 보정/점검 방법 | `SELFTEST` |

## 알려진 한계

- 시분할이라 각 방식이 듣는 시간이 줄어든다(기본 Wi-Fi 60%, BLE 40%). 전송이 짧으면(안경 Wi-Fi 4–5 s) 놓칠 확률이 node_wifi 단독보다 커질 수 있다 — 본 시행 전 확인.
- 슬롯 전환 간격(가드)은 따로 두지 않았다. 실제 수신 시간은 `slot` 줄 `listen_ms` 로 본다(기능 점검: Wi-Fi 300 ms 슬롯 평균 309 ms, BLE 200 ms 슬롯 평균 201 ms).
- 트래픽 초당 값은 벽시계 기준이다. 슬롯 비율이 다른 기록끼리는 `traffic_intervals.csv` `listen_ratio` 로 나눠 비교한다.
- 기타: node_wifi(20 MHz 1×1, HT40·다중 스트림 못 셈), node_ble(광고만, 연결 통신 안 보임) 한계를 그대로 갖는다.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-11-03 | node_combo 0.1.1: Wi-Fi 슬롯 ±100 ms 흔들림(1 s 광고와 맞물려 pairing 광고를 놓친 문제) |
| 2026-11-03 | 기록 생성. node_combo 0.1.0 빌드(경고 없음)·플래시, SELFTEST ok, 기능 점검(아래 firmware/README.md 검증 표) |
