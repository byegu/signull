# X01 Ultra × ESP32-C5: 상태별로 나올 수 있는 신호와 센서가 잴 수 있는 값

> 작성 2026-10-28. 실측 전 **예상표**다. 표기: **[출처]** 확인한 자료 / **[규격]** Bluetooth Core Spec·IEEE 802.11 일반 동작 / **[추정]** 확인 안 된 판단 / **미확인**.
> 실측 결과는 `EXP-010-x01-signals` 로 채우고, 확인되면 `devices/targets/GLASSES-X01ULTRA.md` "관찰된 신호 특징"에 옮긴다.

## 1. 대상 기기에 대해 알려진 것

| 항목 | 내용 | 근거 |
|---|---|---|
| 무선 | Bluetooth 5.3, Wi-Fi 4 | [출처] 판매 페이지 표기 (Alibaba, SUNSKY 등, 확인 2026-10-28). 공식 사양서 없음 |
| 칩 | 주 칩 JL7018F6 (Jieli, BT), 보조 칩 Allwinner V821 (카메라·Wi-Fi 추정) | [출처] Alibaba 판매 표기. V821 의 Wi-Fi 대역은 **미확인** |
| 앱 | HeyCyan 계열로 판매 표기 | [출처] SUNSKY·ORIWHIZ 상품명. 실제 앱 **미확인** |
| 공개 탐지 규칙 | HeyCyan: 서비스 UUID `7905FFF0-B5CE-4E99-A40F-4B1E122D00D0`, 이름 "HeyCyan". Jieli Company ID `0x05D6` | [출처] Nearby Glasses README (확인 2026-10-28). README 자체가 "페어링 때 주로 이름을 낸다", "같은 제조사 ID 의 다른 기기 오탐" 을 적음. X01 Ultra 해당 여부 **미확인** |

## 2. 상태별 예상 신호

| 상태 | BLE (LE) | Bluetooth Classic | Wi-Fi | ESP32-C5 로 보일 것 |
|---|---|---|---|---|
| off | 없음 | 없음 | 없음 | 아무것도 없음 (기준선) |
| boot | 광고 시작 가능 [추정] | 페이지 스캔/재연결 시도 가능 [추정] | 없음 [추정] | BLE 광고 (있다면) |
| pairing | 연결 가능 광고(ADV_IND) 반복, 이름·UUID 포함 가능 [규격+추정] | 조회 응답 가능 [추정] | 없음 [추정] | **BLE 광고가 가장 잘 보일 상태** |
| connected_idle / worn_idle | 연결 후 광고 중단 또는 저빈도 광고 [추정]. 연결 이벤트는 데이터 채널 0–36 에서 호핑 [규격] | 오디오 링크(HFP/A2DP) 유지 가능 [추정] | 없음 [추정] | 광고가 계속되면 RSSI 시계열. **연결 데이터는 못 봄** |
| photo / video | 연결 링크로 제어 명령 [추정] | | 영상 "Wi-Fi 동기 전송" 판매 표기 [출처] → 촬영 중 Wi-Fi 가능성 | 광고 변화(있다면), Wi-Fi 노드로 프레임 |
| media_transfer | BLE 로 Wi-Fi 켜기 명령 → 안경 AP 또는 Wi-Fi Direct [추정] | | 비컨·프로브 응답·데이터 프레임 대량 [추정] | **Wi-Fi 노드(node_wifi)로 프레임별 RSSI, 프레임 종류, 채널** |
| voice_ai / 통화 | | SCO/eSCO 음성 [추정] | | **안 보임** (C5 는 Classic 수신 불가) |
| in_case | 케이스 감지 후 전원 차단 또는 광고 [미확인] | | | 실측으로 확인 |

착용(worn) 자체는 별도 무선 신호를 만든다는 근거가 없다. 착용 감지 센서가 광고를 바꾸는지는 **미확인**이고, 인체 차폐로 RSSI 가 낮아질 수 있다 [추정, 일반 전파 특성] → 같은 거리·방향의 착용/비착용 RSSI 분포를 비교한다(EXP-010 H4).

## 3. ESP32-C5 가 잴 수 있는 값

| 값 | BLE (`node_ble`) | Wi-Fi (`node_wifi`) |
|---|---|---|
| 수신 세기 | 패킷별 RSSI (dBm, 1 dB 단위, 미보정) | 프레임별 RSSI |
| 시각 | 노드 시각(ms) → 수신 간격, 광고 간격 추정 | 같음 |
| 패킷 종류 | ADV_IND / ADV_NONCONN_IND / ADV_SCAN_IND / ADV_DIRECT_IND / 확장 광고(연결 가능 여부) | 관리·액션 프레임 subtype (data 프레임은 설정에 따라) |
| 내용 메타데이터 | Company ID, 서비스 UUID, TX Power AD, AD 타입 목록, Flags, 데이터 길이, 이름 패턴 일치 번호 | OUI(전역 주소일 때), 랜덤 주소 비트, IE 구성 해시 |
| 주소 | 실험별 HMAC 토큰 + 주소 종류(public/static/RPA/NRPA) | 토큰 |
| PHY·채널 | 확장 광고의 1차/2차 PHY. **수신 채널 37/38/39 는 보고 안 됨** | 관측 채널 (고정) |

**잴 수 없는 것**

- 원시 파형(IQ)·스펙트럼: ESP32 는 복조된 패킷만 준다. 파형이 필요하면 SDR(HackRF, PlutoSDR 등)이 필요하다. 이 실험의 "파형" 은 **패킷별 RSSI 시계열**이다.
- BLE 연결 중 데이터 패킷: 연결 수립(CONNECT_IND)을 보고 호핑을 따라가는 전용 스니퍼가 필요하다(nRF52840 + nRF Sniffer, `hardware_plan.md` 선택 품목). 그래도 암호화된 내용은 연구 범위 밖.
- Bluetooth Classic 전부 (통화·음악·음성 비서 오디오).
- 수동 스캔이라 SCAN_RSP (이름이 스캔 응답에만 있으면 못 봄).
- 동시에 BLE + Wi-Fi: 한 보드에서 펌웨어를 바꿔 따로 측정한다.

## 4. 해석할 때 주의

- 스캐너는 매 순간 광고 채널 하나만 듣는다 → 수신 간격 중앙값은 실제 광고 간격 **이상**이다. 광고 간격 = advInterval + advDelay(0–10 ms 무작위) [규격].
- RPA·NRPA 는 주기적으로 주소가 바뀐다 [규격] → 같은 안경이 여러 토큰으로 보일 수 있다. 세션 안에서도 토큰 수 ≠ 기기 수.
- watch 규칙(0x05D6 등)은 다른 Jieli 기기(이어폰 등)와도 맞을 수 있다 → N-phone-app·N-empty 대조 시행으로 확인.

## 출처 (확인 2026-10-28)

- X01 Ultra 판매 표기: https://www.alibaba.com/product-detail/X01-Ultra-Smart-Glasses-Adjustable-Temples_1601730391287.html , https://www.sunsky-online.com/p/EDA009057201A/ (검색 결과 요약으로 확인, 본문 직접 열람은 403/빈 페이지)
- Nearby Glasses README: https://github.com/yjeanrenaud/yj_nearbyglasses
- ESP-IDF BLE overview (ESP32-C5: Bluetooth LE 5, NimBLE 지원): https://docs.espressif.com/projects/esp-idf/en/v6.0/esp32c5/api-guides/ble/overview.html
- Bluetooth Core Specification (광고 채널, advDelay, 주소 종류, HCI LE Extended Advertising Report): https://www.bluetooth.com/specifications/specs/ — 절 번호는 원문 확인 전
