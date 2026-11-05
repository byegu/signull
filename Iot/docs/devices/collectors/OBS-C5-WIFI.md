# 수집 장비: OBS-C5-WIFI

> 작성 2026-10-28. `OBS-C5-BLE` 와 **같은 보드**에 `node_wifi` 펌웨어를 올려 따로 쓰는 구성(동시 사용 안 함).

| 항목 | 내용 |
|---|---|
| ID | OBS-C5-WIFI |
| 관측 방식 | wifi |
| 호스트 (OS, 커널 버전) | PC USB 연결 |
| 무선 어댑터 / 칩셋 / 드라이버·펌웨어 | Espressif ESP32-C5-DevKitC-1-N8R8, `firmware/node_wifi` 0.3.0 (2026-11-03 플래시) |
| 안테나 (종류, 이득, 위치·높이) | 모듈 PCB 안테나, OBS-C5-BLE 와 같은 위치 |
| 수집 소프트웨어 / 버전 / 실행 명령 | `make live EXP=EXP-010-x01-signals PORT=/dev/ttyACM0 ID=OBS-C5-WIFI CH=<채널>` (펌웨어 교체 후. 채널 바꾸려면 Ctrl+C 후 CH= 바꿔 재실행) |
| 스캔·캡처 설정 | promiscuous, 20 MHz 채널 고정(TBD), `FILTER ALL`. 선택 `TRAFFIC ON`(데이터·제어·MISC 프레임 수 집계, `make live … TRAFFIC=1`), `DSUM ON`(송신원 토큰별 창 집계, `DSUM=1`) |
| 저장 필드 (필터 설정) | 페이로드·SSID 미출력, 주소 토큰화 (node_wifi 규칙) |
| 시간 동기화 방법 | OBS-C5-BLE 와 같음 |
| 보정/점검 방법 | `SELFTEST` |

## 알려진 한계

- 한 번에 한 채널만 본다. 안경이 쓰는 채널을 모르면 채널을 바꿔 가며 반복해야 한다.
- BLE 와 동시에 쓰지 않는다 (펌웨어 설정상 BT 꺼짐).
- 20 MHz 1×1 수신: PC 의 802.11ac 고속 업로드(ch 44)가 데이터 프레임 수에 나타나지 않음(기능 점검 2026-11-03, `knowledge/wifi_traffic_observability.md` §3.2). 넓은 대역·다중 스트림 통신은 셀 수 없다고 보고 해석한다.
- 기타 node_wifi 한계는 `firmware/README.md`.

## 변경 이력

| 날짜 | 변경 |
|---|---|
| 2026-10-28 | 기록 생성 |
| 2026-10-29 | node_wifi 0.1.0 빌드·플래시·SELFTEST ok, 2.4/5 GHz 수신 확인 (`firmware/README.md` 검증 표). `make live` 에 `CH=` 추가 |
| 2026-11-03 | BLE 동시 수신은 이후 이 보드 하나로 공존 펌웨어(B 방식) 예정, 당분간 Wi-Fi 만 (`docs/decisions.md` G-20) |
| 2026-11-03 | node_wifi 0.3.0 플래시(`DSUM`), SELFTEST ok, 명령 응답 확인. DSUM 수신 실기 미확인(연구실에서) |
| 2026-11-03 | node_wifi 0.2.0 플래시(`TRAFFIC` 집계 모드), SELFTEST ok. 채널 1·6·11·36·44·149 데이터 프레임 수신 확인. `make live` 에 `TRAFFIC=1` 추가 |
| 2026-11-03 | 같은 보드에 node_combo 0.1.0 을 올림(BLE·Wi-Fi 시분할) → 이후 이 보드는 `OBS-C5-COMBO`. node_wifi 로 돌리려면 다시 플래시 |
