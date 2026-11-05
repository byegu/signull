# 하드웨어 구매 목록과 구성안 (위치 특정 시연)

> 작성 2026-10-16. 대화에서 정한 결정을 정리한 **계획 문서**다. 측정값은 아직 없다.
> 표기: **[출처]** 제조사·공식 문서로 확인 / **[추정]** 확인 안 된 판단 / **미확인** 확인 필요.
> 실험 시작 시 각 노드를 `templates/device_collector.md` 형식으로 `devices/collectors/<observer_id>.md` 에 따로 기록한다.

## 1. 목표와 범위

- 시연 구역(4 m × 4 m, 교실 7.5 m × 9 m의 일부) 모서리에 센서를 두고, **AI 안경이 BLE·Wi-Fi 신호를 낼 때 위치(구역)를 추정**한다.
- 기종 분류는 하지 않는다. "안경 신호인지 아닌지"만 규칙으로 판정한다.
- 안경이 신호를 내지 않는 상태의 탐지는 범위 밖(추후 검토).
- 대상은 연구실 소유 기기만. 공간 내 사람에게 고지·동의를 받는다(사용자 확인). 페이로드·SSID·기기 이름·원본 주소는 저장하지 않는다.

## 2. 구매 목록

### 2.1 센서

| 품목 | 1차 | 0단계 후 | 역할 | 근거·주의 |
|---|---|---|---|---|
| Seeed XIAO ESP32-C3 (SKU 113991054, 외장 안테나 포함) | 6 | — | 모서리 BLE 4 + 기준 비컨 1 + 예비 1 | BLE 5 확장 광고·Coded 지원, BLE 스캔 + Wi-Fi 연결(STA) 공존 안정(Y), **BLE 스캔 + Wi-Fi 엿듣기(Sniffer RX)는 불안정(C1)** [출처: Espressif ESP-IDF v5.5 ESP32-C3 Coexistence 표, https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32c3/api-guides/coexist.html, 확인 2026-11-03]. 무선 1개를 시분할로 나눠 쓰므로 '안정'이어도 BLE 스캔 시간은 줄어든다. 2.4 GHz만 지원 |
| ESP32-C5 DevKitC-1 N8R8 | 1 | +4 | 모서리 Wi-Fi 엿듣기 4 + 예비 | 2.4/5 GHz [출처]. **5 GHz 엿듣기 동작 미확인** → 1개로 시험 후 추가 구매. Amazon B0H7WMNPKH 는 DOIT 모듈(ESPC5-32, HW-983) 호환 보드이며 정품 아님. 모서리용은 한 제품으로 통일 |
| 모니터 모드 USB Wi-Fi (mt7921au 또는 mt7925 칩셋) | 1 | — | 0단계: 안경 Wi-Fi 대역·채널·프레임 파악 (2.4/5/6 GHz) | Linux 커널 내장 드라이버 [출처: morrownr 목록]. 이 PC의 WSL2 커널에는 해당 드라이버 없음 → Linux 부팅 USB 필요 |
| nRF52840 Dongle (선택) | 1 | — | 기준 BLE 수신기(채널 정보 포함)로 ESP32 결과 검증 | — |

### 2.2 대상·대조 기기

| 품목 | 수량 | 메모 |
|---|---|---|
| PEJE AI 스마트 안경 (8MP, 300mAh, Wi-Fi 전송) | 1 | BLE/Wi-Fi 특징 **미확인** → 0단계에서 측정 |
| FidPefu AI 스마트 안경 (ASIN B0HMBQWHSB) | 1 | 동일 |
| linktoonex AI 비디오 안경 (ASIN B0GKNG47FL) | 1 | 동일 |
| 페어링용 폰 | 1 | **게이트웨이로 쓰지 않는다**(정답 오염) |
| 오탐 확인용 기기 (폰, 이어폰, 워치 등) | 2~3 | 음성 조건 |

참고: 공개 탐지 앱(Nearby Glasses)이 저가 안경용으로 Jieli 제조사 ID 0x05D6, HeyCyan SDK UUID 를 쓴다 [출처: 해당 README]. 위 3종이 해당하는지는 **미확인**. Meta 제조사 ID 규칙은 이 제품들에 적용되지 않는다.

### 2.3 전원 (단계별 택1)

| 단계 | 구성 | 품목 |
|---|---|---|
| 개발 (PC 유선) | USB로 전원+데이터 | 전원 공급형 USB 허브(8포트), 3 m 이상 USB 케이블 또는 액티브 연장선 |
| 1단계 시연 (C3만) | **LiPo를 XIAO 배터리 패드에 납땜** | LiPo 3.7 V 1,000~2,000 mAh **보호회로 포함** × 5. XIAO 충전 회로 내장(충전 380 mA) [출처: Seeed] |
| 2단계 시연 (C3 + C5) | **LiPo → TP4056(보호회로형) → MT3608(5.0 V 조정) → USB-A 암 → A→C 케이블 2개** | 모서리당 LiPo 1, TP4056 1, MT3608 1, USB-A 암 보드 1, A→C 케이블 2 |
| 대안 (가장 저렴) | 2포트 USB 충전기 + 멀티탭, 또는 일반 2포트 보조배터리 | 보조배터리는 **1개로 30분 시험** 후 추가 구매(저전류 자동 꺼짐 위험) |

- C5 는 충전 회로가 없고 전원 입력(USB-C/5V/3V3)은 하나만 써야 한다 [출처: Espressif]. **LiPo 를 C5 의 3V3·5V 핀에 직접 연결하지 않는다.**
- XIAO 5V 핀을 입력으로 쓰려면 직렬 다이오드가 필요하다 [출처: Seeed] → 승압 출력은 USB 케이블로 공급한다.
- XIAO 3V3 출력으로 C5 를 돌리는 방식은 전류 한도(공식 문서 내 500/700 mA 불일치) 때문에 쓰지 않는다.
- 배터리 사용 시간은 **미측정**. 두 보드 합계 0.2 A 가정 시 2,000 mAh ≈ 7~8 h [추정].

### 2.4 공통 부속

| 품목 | 수량 | 용도 |
|---|---|---|
| USB-C 1 m 데이터·충전 케이블 (에듀이노 E-86) | 보드 수 | 펌웨어 업로드. **C-C인지 A-C인지 확인** (전원 연결은 A→C 권장) |
| 멀티미터 | 1 | 극성 확인, MT3608 출력 5.0 V 조정 (**필수**) |
| USB 전류 측정기 | 1 | 실제 소비 전류 측정 → 배터리 시간 재계산 |
| 휴대용 듀얼밴드 공유기 (채널 고정, DHCP 예약) | 1 | 직접 전송 방식용. 인터넷 불필요 |
| 삼각대·스탠드 | 4 | 센서 높이 1.2 m 통일 |
| 줄자, 바닥 마킹 테이프 | 1 | 1 m 격자(25점) 정답 위치 |
| 점퍼선(암-암), 수축튜브·절연테이프 | 1 | UART 연결(필요 시), 배터리 절연 |

## 3. 구성

### 3.1 노드 배치 (좌표 원점 = C1, 단위 m)

| 노드 | x | y | z | observer_id (BLE / Wi-Fi) |
|---|---|---|---|---|
| C1 | 0 | 0 | 1.2 | OBS-C1-BLE / OBS-C1-WIFI |
| C2 | 4 | 0 | 1.2 | OBS-C2-BLE / OBS-C2-WIFI |
| C3 | 4 | 4 | 1.2 | OBS-C3-BLE / OBS-C3-WIFI |
| C4 | 0 | 4 | 1.2 | OBS-C4-BLE / OBS-C4-WIFI |

- 한 스탠드에 XIAO C3 와 C5 를 **10 cm 이상** 떨어뜨려 고정 [추정: 상호 간섭 감소].
- C3 외장 안테나는 4개 모두 수직·같은 방향. C5 는 모듈 안테나 끝이 위로, 주변 금속 없음.
- 기준 비컨(XIAO C3, 테스트용 Company ID 0xFFFF)으로 보정한다.

### 3.2 연결 방식 (펌웨어 설정 `OUTPUT=usb|mqtt` 로 전환)

| 방식 | 용도 | 구성 | 한계 |
|---|---|---|---|
| **PC 유선** (권장: 개발·기준 데이터) | 펌웨어 검증, 깨끗한 측정 | 8개 보드 → 전원 허브 → PC (Windows pyserial 또는 WSL2 usbipd) | 케이블 길이(USB 2.0 수동 약 5 m [일반 규격]), 바닥 케이블 안전 |
| **센서 직접 전송** (권장: 시연) | 무선 배치 | C3 → 공유기 2.4 GHz(ch 1/11), C5 → 공유기 5 GHz(= 관측 채널) → 노트북 MQTT | C5 관측 채널이 공유기 채널에 묶임(연결 중 채널 고정은 시험 필요), 업로드가 관측 대역에 섞임, BLE 스캔 시간 감소(양은 측정 필요) |
| C5 → UART → C3 → 서버 (예비) | 안경이 여러 채널을 쓸 때 | C5 GPIO23(TX)→C3 D7(GPIO20), C5 GPIO24(RX)←C3 D6(GPIO21), GND 공유. C3 콘솔은 USB Serial/JTAG 로 변경 | 배선 필요 |
| 폰 경유 (비권장) | 이동통신만 가능한 현장 | 센서 → OTG 허브 → Android → LTE | USB 권한 창(기기별), XIAO USB-Serial-JTAG 호환 미확인, 백그라운드 서비스 직접 구현 |

피할 핀 — C5: 2, 3, 7, 25, 26, 27, 28(strapping), 13, 14(USB), 15(PSRAM) / C3: D0, D8, D9(strapping) [출처: 각 보드 문서].

### 3.3 펌웨어 역할 (ESP-IDF v5.5.2 이상으로 통일)

- C3 v1.1 은 ESP-IDF v5.2+, C5 v1.0 은 v5.5.2+ 필요 [출처: ESP-IDF COMPATIBILITY.md]. 받은 C5 의 칩 리비전을 부팅 로그로 확인.
- **XIAO C3 (`node_ble`)**: 수동 BLE 스캔(상시, 중복 허용) → 규칙(Company ID/UUID) 일치만 상세 레코드 → `device_token = HMAC(세션 키, 주소)` → 0.3~0.5 s 배치 업로드, 5 s 하트비트.
- **C5 (`node_wifi`)**: 고정 채널 엿듣기(채널 변경 안 함) → Frame Control 직접 파싱(드라이버 프레임 종류 표시 오류 보고 있음) → 헤더만 남기고 페이로드 즉시 폐기 → 우선 관리·액션 프레임만(데이터 프레임 헤더 관측은 별도 결정·윤리 기록 필요).
- 레코드 필드는 `data/README.md` 의 `observations.csv` 컬럼명을 따른다(`observer_id, modality, device_token, rssi_dbm, channel, ble_*, wifi_*`).

### 3.4 서버 (노트북)

mosquitto(MQTT) + chrony(LAN NTP) + 수신기(→ `data/raw/<EXP>/observations.csv`) + 위치 계산(1 s 창, 센서 3개 이상, 가중 중심 / 삼변측량 / RSSI 지도 kNN 비교) + 대시보드.
저장소에 아직 없는 것: `ingest`. 2026-11-03 추가: `make locate`/`make locate-compare` — 기록 파일 기반(실시간 아님) 위치 추정과 위치 지표(오차 중앙값·p90, 사분면 정확도, 유효 창 비율), EXP-012.

## 4. 진행 단계

| 단계 | 내용 | 필요 장비 | 통과 기준 |
|---|---|---|---|
| 0 | 안경 3종의 BLE·Wi-Fi 특성 파악(상태별), C5 5 GHz 엿듣기 시험 | 모니터 모드 어댑터, C5 1, 안경 | 관측 채널·판정 규칙 확정 |
| 1 | C3 BLE 노드 4개 + PC 유선 | C3 ×5, 허브 | 4개 노드가 비컨을 동시 보고 |
| 2 | 직접 전송(MQTT)으로 전환, 유선과 비교 | 공유기, 전원 | 보고 수 감소량 측정 |
| 3 | 격자 보정과 위치 계산 | 줄자·테이프 | 비컨 위치 오차 측정(목표: 사분면 판정 [가설]) |
| 4 | C5 노드 추가 | C5 ×4 | BLE·Wi-Fi 레코드 시간 정렬 |
| 5 | 안경 시행·시연 | 전체 | 상태별 위치 산출 비율·오차 보고 |

## 5. 미확인·위험 항목

- C5 의 5 GHz 엿듣기, 연결 중 엿듣기 채널 고정 동작 — 시험 필요.
- 안경 3종이 쓰는 Wi-Fi 대역(6 GHz 사용 시 C5 로 관측 불가).
- 모니터 모드 어댑터·nRF7002 등은 채널 변경 시 송신 보고가 있음(미확인) → 엿듣기 채널 고정 원칙.
- C5 호환 보드(DOIT) 의 RF 특성·국내 적합성평가(KC) 필요 여부 — 기관 확인.
- 국내 법규(통신비밀보호법·전파법·개인정보 보호법) 적용 여부 — 기관 확인.

## 출처 (확인 2026-10-16)

- Seeed XIAO ESP32C3: https://wiki.seeedstudio.com/XIAO_ESP32C3_Getting_Started/
- ESP32-C5-DevKitC-1 User Guide: https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32c5/esp32-c5-devkitc-1/user_guide.html
- ESP32-C3 / C5 RF Coexistence: https://docs.espressif.com/projects/esp-idf/en/stable/esp32c3/api-guides/coexist.html , https://docs.espressif.com/projects/esp-idf/en/latest/esp32c5/api-guides/coexist.html
- ESP-IDF COMPATIBILITY.md: https://github.com/espressif/esp-idf/blob/master/COMPATIBILITY.md
- ESP32-C5 Wi-Fi Modes (sniffer): https://docs.espressif.com/projects/esp-idf/en/stable/esp32c5/api-guides/wifi-driver/wifi-modes.html
- Linux USB Wi-Fi in-kernel list: https://github.com/morrownr/USB-WiFi
- Android USB Host: https://developer.android.com/develop/connectivity/usb/host
- usb-serial-for-android: https://github.com/mik3y/usb-serial-for-android
- Nearby Glasses: https://github.com/yjeanrenaud/yj_nearbyglasses
