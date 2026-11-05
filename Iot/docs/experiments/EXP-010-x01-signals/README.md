# EXP-010-x01-signals 실험 계획서 — X01 Ultra 상태별 BLE·Wi-Fi 신호 특성 파악 (ESP32-C5, 실시간 관측)

> `make new EXP=EXP-010-x01-signals` 로 만든 계획서. 수치 설정은 `config.json` 이 우선이다.
> 표기: **[출처]** 공개 자료로 확인 / **[추정]** 확인 안 된 판단 / **미확인**. 배경: `knowledge/x01_ultra_observability.md`.
> ID 메모: EXP-001 계획서가 `EXP-002` 를 후속 확증 실험으로 예고해 두어 겹치지 않게 010 을 썼다.

| 항목 | 내용 |
|---|---|
| 실험 ID | EXP-010-x01-signals |
| 작성일 | 2026-10-28 |
| 작성자 / 책임 연구자 | TBD |
| 상태 | 계획 (승인은 외부 승인 사이트, 실측 기록 가능) |
| 관련 이전 실험 | EXP-001 (다른 안경 3종, 같은 목적) |

## 1. 연구 질문

- X01 Ultra 는 상태마다 수동 관측 가능한 BLE 광고와 Wi-Fi 프레임을 내는가? 어떤 필드로 나타나는가?
- ESP32-C5-DevKitC-1-N8R8 (PCB 안테나) 가 그중 무엇을 잴 수 있는가 (RSSI, 광고 간격, PDU, Company ID, UUID, 주소 종류, PHY, Wi-Fi 프레임 종류·채널)?
- 과제 종류: ☑ 탐지(존재 여부)를 위한 **특성 파악**. 기종 분류 안 함. 결과로 위치 특정 단계의 판정 규칙(`detector.signatures`)과 Wi-Fi 관측 채널을 정한다.

## 2. 가설과 판정 기준 (수집 전 고정)

시행 = 한 상태를 60 s 유지한 구간 (`make live` 상태 버튼 사이). 시행 단위 "관측됨" = 그 구간에 안경 귀속 토큰(§7.3)의 관측 1개 이상. 상태별 반복 n = 3.

| # | 가설 | 판정 기준 |
|---|---|---|
| H1 | pairing 에서 BLE 광고가 관측되고 HeyCyan 계열 공개 식별자(UUID/0x05D6/이름 패턴) 중 하나 이상과 맞는다 | pairing 3/3 관측 **이고** 귀속 토큰의 watch 일치 ≥ 1 → 지지. 관측되나 watch 불일치면 "관측됨, 공개 규칙 불일치" 로 기록 |
| H2 | 연결 상태(connected_idle, worn_idle)에서는 BLE 광고가 줄거나 사라진다 | 귀속 토큰의 상태별 `rate_hz` 중앙값이 pairing 의 50% 미만 → 지지 |
| H3 | media_transfer 에서 2.4 GHz Wi-Fi 프레임이 관측되고 off·connected_idle 에서는 없다 | (Wi-Fi 단계) media_transfer 3/3, off·connected_idle 0/3 → 지지. 채널을 모르면 먼저 탐색(§7.2) |
| H4 | 착용 시 RSSI 중앙값이 비착용보다 낮다 | worn_idle vs connected_idle 귀속 토큰 RSSI 중앙값 차이 ≥ 3 dB (같은 거리·방향) → 지지. 광고가 없으면 판정 불가 |

n = 3 은 경향 파악용이다. 성능 근거로 인용하지 않는다.

## 3. 대상 기기

| 레이블 | 모델 (판매 표기) | 펌웨어/앱 버전 | 기록 파일 |
|---|---|---|---|
| GLASSES-X01ULTRA | X01 Ultra (BT 5.3, Wi-Fi 4, JL7018F6 + V821, HeyCyan 계열 표기) | 측정 당일 앱에서 확인해 기록 | `devices/targets/GLASSES-X01ULTRA.md` |

## 4. 수집 장비

| ID | 방식 | 장비 | 소프트웨어 | 주요 설정 | 기록 파일 |
|---|---|---|---|---|---|
| OBS-C5-BLE | ble | ESP32-C5-DevKitC-1-N8R8 | `node_ble` 0.2.0 + `make live` | 수동 스캔 100% 듀티, DETAIL ON, NAMEPAT (config `live.watch`) | `devices/collectors/OBS-C5-BLE.md` |
| OBS-C5-WIFI | wifi | 같은 보드 | `node_wifi` 0.1.0 + `make live` | 채널 고정 (TBD) | `devices/collectors/OBS-C5-WIFI.md` |

같은 보드라 BLE 단계와 Wi-Fi 단계를 **나눠서** 한다(펌웨어 교체).

## 5. 환경과 거리

- 장소: TBD (일반 명칭만). 사람·기기가 적은 시간대, 주변 사람 없음.
- 배치: 안경을 고정대(마네킹 머리 등) 높이 약 1.2 m, 센서는 정면 1 m, 같은 높이. 착용 조건은 연구자가 같은 위치에 앉아 정면을 본다.
- 주변 무선 환경: 세션 시작 N-empty 결과(토큰 수)로 기록.

## 6. 조건 (`config.json` 기준)

| 조건 | 상태 | 반복 | 시간 |
|---|---|---|---|
| P-X01-<상태> | off, boot, pairing, connected_idle, worn_idle, photo, video, media_transfer, voice_ai, in_case | 3 | 60 s |
| N-empty | 안경 차폐·꺼짐, 폰 BT 꺼짐 | 3 | 60 s |
| N-phone-app | 폰만, 앱 실행 | 3 | 60 s |

## 7. 절차

### 7.1 BLE 단계 (실시간 화면)

1. 보드 "USB" 포트 연결 → (WSL2) Windows 에서 `usbipd attach --wsl --busid <id>` → `ls /dev/ttyACM*`.
2. `make live EXP=EXP-010-x01-signals PORT=/dev/ttyACM0 ID=OBS-C5-BLE` → 브라우저 `http://127.0.0.1:8765/`.
   화면 상단에서 `hello`(펌웨어·IDF 버전)와 "토큰 자체검사 OK" 확인.
   켠 직후에는 저장하지 않는다. 측정을 시작할 때 **● 녹화 시작**, 끝나면 **■ 녹화 중지** (녹화마다 새 파일, 반복 1회 = 녹화 1개 권장).
3. N-empty 60 s → 화면의 송신원 목록을 주변 배경으로 본다.
4. 상태 버튼(또는 숫자 키)을 **상태를 바꾸는 순간** 누른다. 순서 예: off → boot → pairing → (앱 연결) connected_idle → worn_idle → photo → video → media_transfer → voice_ai → in_case → off. 각 60 s.
5. 3회 반복. 반복 사이 순서 일부를 섞는다(boot 는 off 뒤에만).
6. 종료(Ctrl+C) → `make live-summary EXP=EXP-010-x01-signals FILE=data/raw/EXP-010-x01-signals/live/<시각>.jsonl`.

### 7.2 Wi-Fi 단계

1. `node_wifi` 를 올리고 같은 방법으로 `make live … ID=OBS-C5-WIFI CH=<채널>`. 채널을 바꿀 때는 Ctrl+C → `CH=` 만 바꿔 다시 실행(노드는 STOP 뒤에만 CH 를 받음).
2. 채널을 모르면 media_transfer 를 반복하면서 2.4 GHz 1/6/11 → 나머지 채널 순으로 `CH` 을 바꿔 본다(STOP 상태에서만, `firmware/README.md`). 프레임이 많이 보이는 채널을 고정.

#### 7.2.1 관리 프레임 필터로 충분한가 (판단 2026-10-29, 수집 전)

`node_wifi` 0.1.0 은 **관리 프레임만** 출력한다(data·control 은 버림, `ACCEPT_DATA_TYPE=y` 여도 hb `n_nonmgmt` 집계만). 안경의 Wi-Fi 역할에 따라 달라진다 — 역할은 **미확인**(판매 표기 "Wi-Fi 4" 뿐, `knowledge/x01_ultra_observability.md`).

| 안경 역할 [추정, 미확인] | 전송 중 안경이 내는 관리 프레임 | 현재 필터 |
|---|---|---|
| AP / P2P GO (폰이 안경에 접속) | beacon 약 0.1 s 마다(일반 AP 기본값 [추정]) + probe_resp, 접속 시 auth/assoc_resp | **충분** — 전송 내내 안경 토큰의 beacon 으로 존재·RSSI·채널을 잴 수 있음 |
| station / P2P client (안경이 폰 핫스팟·GO 에 접속) | 접속 순간 probe_req·auth·assoc_req 몇 건, 이후 거의 data·QoS data·null(=data 종류)·block ack(control) | **부족** — 접속 직후 몇 건 뒤 안경이 안 보임. data 헤더 관측 모드(펌웨어 변경·수집 범위 검토 필요)가 있어야 함 |
| Wi-Fi 안 씀 (BLE/Classic 전송) | 없음 | 해당 없음 — 전 채널 0 이면 이 가능성 |

따라서 **1단계는 현재 필터로 진행**한다: (a) 안경 Wi-Fi 가 켜지는지·채널, (b) 역할(안경 토큰이 beacon 을 내는가)을 가린다. beacon 이 없고 접속 프레임만 잠깐 보이면 station 으로 보고 data 헤더 모드 여부를 따로 정한다(그때 외부 승인 사이트에서 수집 범위 확인 필요). 폰도 같은 시각에 probe_req/assoc 를 내므로 "전송 시작에 나타남" 만으로는 안경·폰을 못 가른다 → §7.3 끄기 대조가 필수.

#### 7.2.2 채널 탐색 절차 (예비 시행, 녹화함)

준비: 안경 고정대 1 m, 폰 앱 연결, 안경에 **먼저 20 s 이상 동영상**을 찍어 둔다(전송 시간을 늘리기 위함). 사람 많은 장소면 `collection_log.md` 이탈 사항에 적는다.

채널 순서: **1 → 6 → 11** → 5 GHz 비 DFS **36 40 44 48 149 153 157 161 165** → 2.4 GHz 나머지 2–5, 7–10, 12, 13 → (필요 시) DFS 52–144. 채널마다 녹화 1개:

1. `make live EXP=EXP-010-x01-signals PORT=/dev/ttyACM0 ID=OBS-C5-WIFI CH=<n>` → hb 의 `channel` 이 n 인지 확인 → **● 녹화 시작**.
2. 상태 표시 순서(직전 상태는 `live.onset.window_s` = 20 s 이상 유지해야 onset 판정이 됨):
   `connected_idle` 30 s → `photo` 3장, 30 s → `connected_idle` 30 s → `video` 20 s 촬영, 30 s → `connected_idle` 30 s → `media_transfer` 앱에서 가져오기, 끝날 때까지(최소 30 s) → `connected_idle` 60 s(안경 Wi-Fi 가 꺼지는 시각 확인) → **■ 녹화 중지**.
   station 이면 접속 프레임은 Wi-Fi 세션 시작 때만 나오므로, 채널을 바꿀 때마다 **새 전송(새 Wi-Fi 세션)** 으로 시작한다.
3. 화면 판정(§7.3 화면 방법): media_transfer 표시 뒤 새로 나타나 강하게 잡히는 토큰이 있으면 그 채널을 "후보 채널"로 하고 7.2.3 으로. 없으면 다음 채널. **아무것도 없던 채널도 기록**한다(음성 결과).
4. 녹화 후 `make live-onset EXP=EXP-010-x01-signals FILE=<기록> STATE=media_transfer` (photo·video 도 각각 STATE= 로).

#### 7.2.3 고정 채널 정식 시행

후보 채널을 `CH=` 로 고정하고 §6 순서로 60 s × 3 (H3 판정: media_transfer 3/3, off·connected_idle 0/3). 같은 녹화에 §7.3 끄기 대조를 넣는다. 채널이 전송마다 바뀌면(AP 자동 채널 [추정]) 반복마다 다시 탐색하고 그 사실을 기록한다.

### 7.3 안경 귀속 판단 (토큰 → 안경)

- off·N-empty 에 없고, boot/pairing 에서 전원·버튼 조작 시각에 맞춰 나타나고, 안경을 차폐하면 사라지는 토큰을 안경 귀속으로 본다. 판단 근거를 `collection_log.md` 에 적는다.
- RPA/NRPA 라면 주소가 바뀌어 토큰이 여러 개일 수 있다(`ble_addr_kind` 확인).

**Wi-Fi 토큰** (BLE 토큰과 주소가 달라 따로 판단, 2026-10-29 수집 전 고정). 아래를 **모두** 만족하면 안경 귀속:

| # | 기준 | 근거 자료 |
|---|---|---|
| W1 켜기 | media_transfer(또는 photo/video) 표시 뒤 새로 나타남: 직전 20 s 0건, 구간 안 3건 이상 | `make live-onset` `onset.csv` (`pre_n`=0, `onset_s`) |
| W2 반복 | 같은 토큰이 대상 구간 3/3 에서 W1 만족 | `repeat.csv` 의 `k/n_segments` |
| W3 끄기 대조 | 전송 중 **안경 전원만 끄면** 10 s 안에 끊김. 폰(핫스팟 등)은 계속 보임 → 폰 토큰과 구별 | 녹화 안 `off` 표시 시각 vs 그 토큰의 마지막 관측 |
| W4 근접 | 같은 채널 다른 토큰보다 RSSI 중앙값이 뚜렷이 높고, 안경을 센서 쪽 0.3 m 로 옮기면 오른다(정지 측정 아님, 방향성 확인만) | `onset.csv` `rssi_median`, 화면 파형 |
| 보조 | `wifi_mac_randomized`(1 이면 세션마다 토큰이 바뀔 수 있음 → W2 대신 프레임 종류·IE 서명 일치로 묶음), 프레임 종류(beacon 이면 AP 역할) | `onset.csv` |

W3 는 전원을 끄면 정의상 다른 상태이므로 `off` 상태 표시를 누른다. 폰이 AP(핫스팟)이면 beacon 토큰은 **폰**일 수 있다 — W3 없이 beacon 만으로 귀속하지 않는다. 사람 많은 장소에서는 onset 후보가 많이 나온다(예비 BLE 기록에 STATE=boot 로 시험: 3구간에서 후보 180개) → W2–W4 가 필수.

**화면에서 찾기 (`make live`)**: 송신원 표 정렬을 **새로 나타난 순**으로 → media_transfer 를 누른 직후 맨 위에 나오는 토큰 중 `처음` 이 수 초, `PDU/프레임` 이 beacon / probe_req·auth·assoc_req / action 인 것 → 정렬을 **RSSI 강한 순(10s)** 으로 바꿔 상위에 있는지 → 행을 클릭해 고정(파형) → 안경을 가까이 가져가 파형이 오르는지, 안경 전원을 끄면(`off` 표시) 끊기는지 본다. 화면 판단은 후보 고르기용이고, 기록은 녹화 파일 + `make live-onset` 결과로 한다.

## 8. 승인

- 승인은 외부 승인 사이트에서 관리한다(2026-11-03부터 저장소에 승인 항목을 기록·검증하지 않음).

## 9. 분석 계획

- `make live-summary` → `summary_by_state.csv` (상태×송신원: n, rate_hz, RSSI 중앙값·분위, 수신 간격 중앙값, PDU·CID·UUID·AD 타입·주소 종류 집합), `segments.csv`.
- 정의는 `tools/aiglass/live_summary.py` 머리말. rate·간격은 놓친 광고 때문에 실제 송신의 하한/상한이다.

## 10. 예상 위험과 한계

- 연결 중 BLE 데이터·Classic 오디오는 원리상 안 보인다 → "신호 없음" 이 "송신 없음" 을 뜻하지 않는다.
- 수동 스캔이라 스캔 응답에만 있는 이름·UUID 는 안 보인다.
- 펌웨어: node_ble 0.2.0(2026-10-28), node_wifi 0.1.0(2026-10-29) 빌드·실기 동작 확인 (`firmware/README.md` 검증 표).
- node_wifi 는 관리 프레임만 본다 → 안경이 station 이면 전송 중 안경이 안 보일 수 있다(§7.2.1).
- 공개 watch 규칙은 다른 Jieli 기기와 겹칠 수 있다.

## 11. 결과 요약 (완료 후)

- 결과: `results/EXP-010-x01-signals/live/<기록>/`
- 다음 실험: 판정 규칙 확정 후 4 모서리 위치 특정
