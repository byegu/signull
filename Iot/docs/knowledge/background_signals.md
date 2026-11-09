# 관측 대상 신호 기초

> 일반적인 프로토콜 사실 위주로 정리했다. 특정 AI 안경 제품이 어떤 신호를 내는지는
> **연구실 실험이나 신뢰할 수 있는 공개 자료로 확인하기 전까지 미확인**으로 둔다.
> 세부 수치는 인용 전에 표준 원문(`references.md`)으로 확인한다.

## 1. BLE (Bluetooth Low Energy) 광고

- 광고(advertising)는 주로 3개 광고 채널(37, 38, 39)에서 송신된다(레거시 광고 기준). 확장 광고(Bluetooth 5)는 보조 채널을 추가로 쓴다.
- 광고 간격은 기기·상태에 따라 다르고, 송신 시각에 무작위 지연이 붙는다 → 관측 간격 분포가 특징이 될 수 있지만 수집 장비의 스캔 듀티 사이클에도 영향을 받는다.
- PDU 종류: `ADV_IND`(연결 가능), `ADV_NONCONN_IND`, `ADV_SCAN_IND`, 응답 `SCAN_RSP` 등.
  - **수동 스캔**은 광고만 듣는다. **능동 스캔**은 `SCAN_REQ` 를 보내 `SCAN_RSP` 를 받으므로 수집 장비가 신호를 송신한다 — 계획서에 어느 쪽인지 적는다.
- 광고 데이터(AD) 구조에서 분석에 쓸 만한 필드:
  - Manufacturer Specific Data 의 **Company Identifier** (Bluetooth SIG 할당, 2바이트). 0xFFFF 는 테스트용으로 예약된 값이라 예시 데이터에 쓴다.
  - **Service UUID** 목록, Appearance, TX Power Level, Flags
  - Local Name: 사용자가 바꾼 이름에 개인정보가 들어갈 수 있어 **원문을 저장하지 않고** 패턴 ID로만 기록한다.
- 주소: public, random static, resolvable private(RPA), non-resolvable private. RPA는 주기적으로 바뀌므로 주소만으로 기기를 장시간 묶기 어렵다(그리고 이 연구는 그렇게 하지 않는다).

## 2. Wi-Fi (IEEE 802.11) 관리 프레임

- **Probe Request**: 클라이언트가 주변 AP를 찾을 때 송신. 최근 OS·기기는 스캔 시 랜덤 MAC을 쓰는 경우가 많다.
- 첫 옥텟의 **로컬 관리(locally administered) 비트**가 1이면 랜덤/로컬 주소, 0이면 전역 주소이고 상위 3옥텟이 제조사 **OUI**다(IEEE 등록).
- Probe Request 의 **Information Element 구성**(지원 속도, HT/VHT/HE capability, 벤더 IE 등)은 기기 모델·드라이버에 따라 다를 수 있어 모델 수준 특징이 될 수 있다. IE 원문 대신 구성의 해시(`wifi_ie_signature`)만 저장한다.
- SSID(특히 Probe Request 안의 과거 접속 네트워크 이름)는 개인정보가 될 수 있어 **저장 금지**다.
- 일부 기기는 동반 스마트폰과의 미디어 전송에 Wi-Fi(예: P2P/핫스팟)를 쓸 수 있다 — 기기별로 확인 필요.
- 데이터 프레임은 수집하지 않는다(통신 내용 범위 밖). 예외로 node_wifi `TRAFFIC ON` 은 채널 단위 **프레임 수**만, `DSUM ON` 은 송신원 토큰별 창 집계(본문 미열람)만 낸다(G-19) → `wifi_traffic_observability.md`.

## 3. 관측에 영향을 주는 요인 (조건 설정 시 고려)

| 요인 | 설정 키 예 |
|---|---|
| 거리, 방향(안테나·머리 방향), 장애물(사람 몸 포함) | `distance_m`, `orientation`, `obstruction` |
| 기기 상태(대기, 촬영, 동기화, 페어링 모드, 충전 케이스) | `device_state` |
| 주변 무선 혼잡도, 혼동 유발 기기 | `rf_environment`, `distractor` |
| 수집 장비 감도, 스캔 창/간격, Wi-Fi 채널 체류 시간 | `observers[].settings` |
| 펌웨어·동반 앱 버전 | `targets[].firmware`, `targets[].settings` |

## 4. 탐지 vs 기종 식별

- **탐지**: "이 시간 창에 대상 기기 종류 중 하나가 있는가?" — 이진 판정
- **기종 식별**: 탐지된 신호가 **어느 모델**인가 — 다중 클래스
- 같은 제조사의 다른 제품(혼동 유발 음성 샘플)은 탐지 오탐과 식별 오류를 모두 키울 수 있으므로 음성 조건에 포함한다.
