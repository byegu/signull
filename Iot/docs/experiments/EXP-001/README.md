# EXP-001 실험 계획서 — AI 안경 3종의 상태별 BLE·Wi-Fi 신호 특성 파악 (0단계)

> `make new EXP=EXP-001` 로 만든 계획서. 수치 설정은 `config.json` 이 우선이다.
> 표기: **[출처]** 공개 자료로 확인 / **[추정]** 확인 안 된 판단 / **미확인**. 하드웨어 배경: `devices/hardware_plan.md`.

| 항목 | 내용 |
|---|---|
| 실험 ID | EXP-001 |
| 작성일 | 2026-10-16 |
| 작성자 / 책임 연구자 | TBD |
| 상태 | 계획 |
| 관련 이전 실험 | 없음 (후속: EXP-002 확증 탐지, EXP-003 위치 특정) |

## 1. 연구 질문

- 질문: 연구실 소유 AI 안경 3종은 작동 상태마다 수동 관측 가능한 BLE 광고와 Wi-Fi 관리·액션 프레임을 내는가? 어떤 채널·프레임 종류·광고 필드로 나타나는가? ESP32 센서(XIAO C3, C5)가 기준 수신기와 같은 신호를 관측하는가?
- 과제 종류: ☑ 탐지(존재 여부) ☐ 기종 식별 — **기종 분류는 하지 않는다.** 안경별 레이블은 조건 관리용이다.
- 이 실험은 **탐색(특성 파악)** 이다. 결과로 (1) 위치 특정 단계에서 쓸 판정 규칙(`detector.signatures`)과 (2) C5 고정 관측 채널을 정한다.

배경 [출처, `knowledge/` 정리 예정]: 공개된 안경 탐지 도구는 BLE 제조사 ID 일치 방식이며 성능 평가가 없다(Nearby Glasses, NoPeek). Ray-Ban Meta 는 전원 켤 때·페어링 때만 BLE 광고가 관측됐다는 개인 기록이 있다(Ban-Rays). 대상 3종의 신호 특징은 공개 자료가 없어 **미확인**이다.

## 2. 가설과 판정 기준

시행 단위 판정: 시행 중 해당 안경에 귀속된(§7.3) 관측이 1개 이상이면 "관측됨". 상태별 반복 n = 5.

| # | 가설 | 판정 기준 (수집 전 고정) |
|---|---|---|
| H1 | boot·pairing 에서 BLE 광고가 관측되고, connected_idle 에서는 관측 비율이 낮다 | 안경별로 boot·pairing 각각 ≥ 4/5 시행 관측 **이고** connected_idle ≤ 2/5 → 지지. 안경별로 따로 판정, Wilson 95% CI 함께 보고 |
| H2 | 안경 유래 Wi-Fi 프레임은 media_transfer 에서 관측되고 off·connected_idle 에서는 관측되지 않는다 | media_transfer ≥ 4/5 **이고** off·connected_idle 각각 0/5 → 지지. media_transfer 기능이 없는 안경은 "해당 없음" |
| H3 | ESP32 센서 관측 시행 집합이 기준 수신기 관측 시행의 80% 이상을 포함한다 | 방식별(BLE: OBS-C1-BLE vs OBS-REF-BLE, Wi-Fi: OBS-C1-WIFI vs OBS-REF-WIFI) \|ESP32 ∩ 기준\| / \|기준\| ≥ 0.8 → 지지. 기준 수신기가 관측한 시행이 5개 미만이면 판정 보류 |

n = 5 는 작아서 비율의 신뢰구간이 넓다. 결과는 경향 파악용이며 성능 근거로 인용하지 않는다.

## 3. 대상 기기 (양성 샘플)

| 레이블 | 모델 (판매 표기) | 펌웨어/앱 버전 | 기록 파일 |
|---|---|---|---|
| GLASSES-PEJE | PEJE AI 스마트 안경 (8MP, 300mAh, Wi-Fi 전송) | 수령 후 기록 | `devices/targets/GLASSES-PEJE.md` |
| GLASSES-FIDPEFU | FidPefu AI 스마트 안경 (ASIN B0HMBQWHSB) | 수령 후 기록 | `devices/targets/GLASSES-FIDPEFU.md` |
| GLASSES-LINKTOONEX | linktoonex AI 비디오 안경 (ASIN B0GKNG47FL) | 수령 후 기록 | `devices/targets/GLASSES-LINKTOONEX.md` |

수령 후 각 안경이 지원하는 상태(페어링 방식, 미디어 전송 경로)를 확인해 기록 파일의 "작동 상태 정의"를 채운다. 지원하지 않는 상태의 조건은 시행하지 않고 §11 에 기록한다.

## 4. 수집 장비

| ID | 방식 | 장비 | 주요 설정 | 기록 파일 |
|---|---|---|---|---|
| OBS-REF-WIFI | wifi | 모니터 모드 USB Wi-Fi (mt7921au/mt7925) + Linux | A1: 2.4/5/6 GHz 순회 탐색 → A2: 확정 채널 고정, 관리·액션 프레임만, snaplen 256 | `devices/collectors/OBS-REF-WIFI.md` |
| OBS-REF-BLE | ble | nRF52840 Dongle + nRF Sniffer (선택 구매) | 광고 채널 37/38/39 | `devices/collectors/OBS-REF-BLE.md` |
| OBS-C1-BLE | ble | XIAO ESP32-C3 | 수동 스캔, 중복 허용, USB 출력 | `devices/collectors/OBS-C1-BLE.md` |
| OBS-C1-WIFI | wifi | ESP32-C5 DevKitC-1 (DOIT 호환) | A1 결과 채널 고정 엿듣기, 페이로드 즉시 폐기, USB 출력 | `devices/collectors/OBS-C1-WIFI.md` |

- 모든 수집 장비는 **USB 유선**으로 한 PC에 연결한다(센서 자체 송신으로 인한 오염 방지, 시계 하나). `hardware_plan.md` 의 "PC 유선" 방식.
- nRF52840 을 사지 않으면 OBS-REF-BLE 를 `config.json` 에서 빼고, H3 의 BLE 부분은 판정하지 않는다.

## 5. 환경과 거리

- 장소: TBD (일반 명칭만, 예: "연구실 소회의실"). 사람·기기가 적은 시간대.
- 배치: 안경을 테이블 위 마네킹 머리(또는 고정대)에 높이 약 1.2 m 로 두고, 수집 장비 4대를 같은 스탠드에 묶어 안경 정면 **1 m** 에 둔다. ESP32 두 보드는 10 cm 이상 띄운다.
- 장애물: 없음.
- 주변 무선 환경: 세션 시작 시 N-empty 시행 결과(토큰 수, 채널별 프레임 수)로 기록하고 `rf_environment` 값을 정한다(현재 TBD).

## 6. 조건과 표본 설계 (`config.json` 기준)

| 조건 | 표본 | 대상 | 상태 | 반복 | 시간 |
|---|---|---|---|---|---|
| P-<안경>-off / boot / pairing / connected_idle / recording / media_transfer | positive | 3종 각각 | 6개 상태 | 5 | 60 s |
| N-empty | negative | none | 빈 환경 | 5 | 60 s |
| N-phone-app | negative | none | 페어링 폰만, 앱 실행 | 5 | 60 s |
| N-distractors | negative | none | 폰·이어폰·워치 | 5 | 60 s |
| C-beacon | control | none | 기준 비컨 0xFFFF | 3 | 60 s |

- 합계 22개 조건, 108 시행, 약 1.8 시간(장비 준비 제외).
- 상태 정의(공통 초안, 기기별로 기록 파일에서 확정):
  - `off`: 전원 꺼짐. `boot`: 시행 시작 10 s 후 전원 켬. `pairing`: 앱의 기기 추가(페어링) 시작.
  - `connected_idle`: 폰과 연결된 채 조작 없음. `recording`: 촬영 버튼으로 사진 3장 또는 동영상 20 s.
  - `media_transfer`: 앱에서 미디어 가져오기 시작.
- **`event_time_s` = 10 s**: 각 시행의 앞 10 s 는 상태 전환 전 기준 구간이다(귀속 판단 §7.3 에 사용).
- 순서: 안경·상태 조합을 무작위 순서로 섞되, `boot` 는 직전 `off` 를 거친 뒤 수행. 무작위 순서는 `collection_log.md` 에 미리 적어 둔다.
- 음성 시행 중에는 안경을 차폐된 곳(금속 상자 또는 다른 방)에 전원을 끈 채 둔다.

## 7. 절차

### 7.1 A1 — 채널 탐색 (시행 데이터 아님, 탐색 기록만)
1. OBS-REF-WIFI 로 2.4/5/6 GHz 를 순회하며, 안경별로 `media_transfer` 와 `pairing` 을 2~3회 수행한다.
2. 안경 동작 시점에 새로 나타나는 채널·프레임 종류(비컨, Wi-Fi Direct 탐색, Wi-Fi Aware 탐색, 연결 관련 관리 프레임)를 `collection_log.md` 에 요약한다.
3. 결과로 `config.json` 의 `OBS-REF-WIFI.settings.fixed_channels`, `OBS-C1-WIFI.settings.fixed_channel` 을 정하고, 그 날짜와 근거를 §11 에 남긴다. **6 GHz 만 쓰면 C5 는 관측 불가로 기록.**
4. C5 가 확정 채널(5 GHz 포함)에서 프레임을 받는지 확인한다(C5 5 GHz 엿듣기는 **미확인** 항목).

### 7.2 A2 — 본 시행
1. 사전 점검: `C-beacon` 1회로 4대 수집 장비가 모두 기록하는지 확인.
2. `N-empty` 1회로 주변 환경 기록.
3. 무작위 순서표대로 시행. 시행마다 시작 시각과 `event_time_s`, 이상 사항을 `collection_log.md` 와 `trials.csv` 에 기록.
4. 세션 끝에 `C-beacon` 을 다시 수행해 장비 이상 여부 확인.

### 7.3 안경 신호 귀속 (기종 식별 없이)
- 원본 주소는 수집 즉시 HMAC 토큰으로 바꾸므로, 귀속은 **시간 대조**로 한다: 상태 전환(`event_time_s`) 이후에만 나타나고, 같은 안경의 반복 시행에서 일관되게 나타나며, 음성 시행에서는 나타나지 않는 광고 필드(Company ID, 서비스 UUID, PDU 종류)·프레임 종류 패턴을 해당 안경 신호로 본다.
- 토큰 자체는 실험 간 연결이 불가능하므로 규칙은 **토큰이 아니라 필드 패턴**으로 만든다.
- 귀속 규칙은 1차 3회 반복으로 정하고 `detector.signatures` 에 기록한 날짜를 남긴다. 나머지 2회 반복과 EXP-002 로 확인한다(§9).

### 7.4 데이터 변환
- 수집 도구 출력(pcapng, ESP32 USB 로그) → `observations.csv` 변환은 **아직 구현되지 않았다** (`README.md` 현재 구현 범위). 수집 전에 `tools/aiglass/` 에 변환기를 추가하고 `make` 대상으로 노출한다.
- 원시 캡처는 저장소 밖 보안 위치에 두고, 변환 후 승인된 보존 기간(외부 승인 사이트)에 따라 파기한다. 원시 캡처에는 SSID 와 원본 주소가 들어 있으므로 저장소에 넣지 않는다.

## 8. 승인

- 승인은 외부 승인 사이트에서 관리한다(2026-11-03부터 저장소에 승인 항목을 기록·검증하지 않음).

## 9. 분석 계획

- 관측 방식 조합: `ble`, `wifi`, `ble+wifi`.
- 비교 축: `device_state`, `target_label`.
- 주 결과(서술): 안경 × 상태별 관측 시행 비율(Wilson 95% CI), 채널·프레임 종류·광고 필드 목록, 상태 전환 후 첫 관측까지 시간.
- 탐지 지표: `make metrics EXP=EXP-001` 의 `detection_rate`, `fpr`, `latency_*` 를 상태별로 계산한다. 단 규칙을 이 데이터로 만들었으므로 **낙관적 추정**으로 표시하고, 1차 3회(규칙 작성)와 나머지 2회(점검)를 나눠 보고한다.
- H3: 시행별 관측 여부를 수집 장비별로 비교(현재 `metrics` 에 없음 → 필요 시 `tools/aiglass/` 에 추가).
- 명령: `make validate EXP=EXP-001` → `make metrics EXP=EXP-001` → `make plot EXP=EXP-001 METRIC=detection_rate BY=device_state` → `make report EXP=EXP-001`

## 10. 예상 위험과 한계

- 안경이 대부분의 상태에서 신호를 내지 않을 수 있다 → 위치 특정 가능한 상태가 제한됨을 그대로 보고.
- 6 GHz 사용 시 C5 관측 불가. C5 5 GHz 엿듣기와 프레임 종류 표시 정확도는 미확인.
- 모니터 모드 어댑터가 채널 변경 시 송신한다는 보고(미확인) → A2 는 고정 채널.
- n = 5 로 비율 추정이 불안정. 1 m 단일 거리·단일 방향.
- 페어링 폰의 신호가 안경 귀속에 섞일 수 있음 → N-phone-app 으로 통제.
- pcap → CSV 변환기 미구현.

## 11. 진행 기록·결과 요약 (완료 후)

- 계획 변경 기록: (날짜, 내용, 이유)
- 결과 보고서: `reports/EXP-001/`
- 다음 실험: EXP-002 (확정 규칙으로 새 시행 확증 탐지), EXP-003 (4 × 4 m 모서리 4개 노드 위치 특정)
