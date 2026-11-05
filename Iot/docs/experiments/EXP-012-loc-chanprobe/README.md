# EXP-012-loc-chanprobe 실험 계획서

> `make new` 로 만든 계획서를 2026-11-03 에 채웠다. 수치 설정은 `config.json` 이 우선이다.
> 이 실험의 대상은 AI 안경이 아니라 **연구실 기준 비컨**이다. 사람의 위치·신원은 다루지 않는다.

| 항목 | 내용 |
|---|---|
| 실험 ID | EXP-012-loc-chanprobe |
| 작성일 | 2026-11-03 |
| 작성자 / 책임 연구자 | TBD |
| 상태 | **계획** (장비 미비 — 아래 0절. 승인은 외부 승인 사이트) |
| 관련 이전 실험·문서 | `knowledge/esp32c5_ble_controller_re.md`(채널 탐침 근거·이득 범위), `devices/hardware_plan.md`(배치), `firmware/README.md`(CHAN_PROBE) |

## 0. 시작 전 조건 (하나라도 안 되면 수집하지 않는다)

| # | 조건 | 상태 (2026-11-03) |
|---|---|---|
| 0-1 | ESP32-C5-DevKitC-1 **4개**(모서리) + 기준 비컨 보드 1개. CHAN_PROBE 가 C5 전용이라 모서리는 모두 C5, 두 단계 같은 보드·같은 자리 | C5 1개 보유 → **3개 이상 추가 필요** |
| 0-2 | CHAN_PROBE 실기 검증(`knowledge/esp32c5_ble_controller_re.md` 5절: 동기성, 대응률, 37→38→39 순환, RSSI 가설). 통과하면 `config.json` `localization.channel_field_verified` = true | 빌드만 통과, **실기 미실행** |
| 0-3 | 센서 4개 동시 USB 연결(전원 허브), 포트 번호 확인 | 미확인 |

## 1. 연구 질문

- 질문: 모서리 BLE 노드 4개가 기준 비컨 위치를 RSSI 로 얼마나 정확히 잡는가(A, 수정 전 펌웨어)? 수신 채널을 붙이는 CHAN_PROBE 펌웨어(B)로 채널 정보를 쓰면 오차가 얼마나 줄어드는가?
- 과제 종류: ☐ 탐지 ☐ 기종 식별 — **위치 추정**(위치 오차·사분면 정확도). 기종 분류는 하지 않는다.

## 2. 가설과 판정 기준 (수집 전 고정)

| # | 가설 | 판정 기준 |
|---|---|---|
| H1 | 수정 전(A) 성능 기술 | 방법별 오차 중앙값·p90·사분면 정확도와 95% CI 보고. 최선 방법이 사분면 정확도 ≥ 0.75 이고 중앙 오차 ≤ 1.0 m 이면 "사분면 판정 가능" |
| H2 (주) | 채널 정보 효과 (B 같은 데이터) | pathloss+ch, knn+ch 의 중앙 오차가 채널 무시 변형보다 작고 점 단위 짝지은 부트스트랩 95% CI 상한 < 0 m |
| H3 | 수정 전→후 전체 효과 | B 의 +ch 중앙 오차가 A 의 같은 방법보다 작고 CI 상한 < 0 m |
| H4 (대조) | 단계 간 환경 차이 | 같은 채널 무시 변형의 A→B 차이 CI 가 0 포함. 아니면 H3 에 측정일·환경 차이가 섞였다고 보고 H2 로 판정 |

- 문헌 기대치(우리 값 아님): 채널 정보로 위치 오차 약 33–38% 감소(Huang 2019), 3채널에서 채널 정보 유무 차 약 37%(Nikodem 2021 에서 유도). 근거·한계: `knowledge/esp32c5_ble_controller_re.md` 7절.

## 3. 대상 기기

| 레이블 | 모델 | 펌웨어 | 설정 | 기록 파일 |
|---|---|---|---|---|
| REF-BEACON | ESP32 보드 1개 | node_ble 0.2.0 `MODE BEACON` | 0xFFFF, 비연결 레거시 광고 100 ms, 높이 1.2 m | `devices/targets/REF-BEACON.md` |

## 4. 수집 장비

| ID | 장비 | 좌표 (m) | 단계 A 펌웨어 | 단계 B 펌웨어 | 기록 파일 |
|---|---|---|---|---|---|
| OBS-C1-BLE | ESP32-C5-DevKitC-1 | (0, 0, 1.2) | node_ble 0.2.0 | + CHAN_PROBE | `devices/collectors/OBS-C1-BLE.md` |
| OBS-C2-BLE | 〃 | (4, 0, 1.2) | 〃 | 〃 | `…/OBS-C2-BLE.md` |
| OBS-C3-BLE | 〃 | (4, 4, 1.2) | 〃 | 〃 | `…/OBS-C3-BLE.md` |
| OBS-C4-BLE | 〃 | (0, 4, 1.2) | 〃 | 〃 | `…/OBS-C4-BLE.md` |

## 5. 환경과 배치

- 장소: TBD (일반 명칭만). 4 m × 4 m 구역, 원점 = C1, x 축 = C1→C2.
- 격자점 16개: x, y ∈ {0.5, 1.5, 2.5, 3.5} m, 이름 `P<x번호><y번호>`(P11 = (0.5, 0.5), P44 = (3.5, 3.5)). 사분면 경계(2.0 m)와 센서 자리를 피했다.
- 바닥 테이프로 점 표시, 줄자로 확인. 비컨 삼각대 높이 1.2 m, 안테나 방향 고정.
- 두 단계는 **같은 날, 같은 배치**에서 연달아 한다(펌웨어만 바꿔 다시 굽기). 사람·가구 배치를 바꾸지 않는다.

## 6. 조건과 표본 설계

| 조건 ID | 표본 | 대상 | 단계 | 반복 | 시간 |
|---|---|---|---|---|---|
| P-grid-A | positive | REF-BEACON | A-baseline | 16점 × 방문 3회 | 점당 30 s |
| P-grid-B | positive | REF-BEACON | B-chanprobe | 16점 × 방문 3회 | 점당 30 s |
| N-empty | negative | none | 각 단계 시작 | 1 | 60 s |

- 방문마다 점 순서를 무작위로 섞고 `collection_log.md` 에 순서를 적는다(`python3 -c "import random;p=[f'P{i}{j}' for i in range(1,5) for j in range(1,5)];random.shuffle(p);print(p)"`).
- 표본 크기: 단계당 16 × 3 × (30 − 3) ≈ 1,300 창(1 s). 교차검증은 방문 단위(3겹).
- 예상 소요: 단계당 약 40분 (이동 포함).

## 7. 절차

1. 센서 4개를 자리(1.2 m)에 고정, USB 허브로 PC 연결. 포트 확인: `ls /dev/ttyACM*`.
2. **단계 A**: 네 보드에 탐침 끈 node_ble 굽기(`firmware/README.md`). 비컨 보드는 `MODE BEACON` 으로 START.
3. 센서마다 터미널 하나씩 `make live` 실행(같은 EXP, 다른 포트·화면 포트):
   ```bash
   make live EXP=EXP-012-loc-chanprobe PORT=/dev/ttyACM0 ID=OBS-C1-BLE HTTP=8771
   make live EXP=EXP-012-loc-chanprobe PORT=/dev/ttyACM1 ID=OBS-C2-BLE HTTP=8772
   make live EXP=EXP-012-loc-chanprobe PORT=/dev/ttyACM2 ID=OBS-C3-BLE HTTP=8773
   make live EXP=EXP-012-loc-chanprobe PORT=/dev/ttyACM3 ID=OBS-C4-BLE HTTP=8774
   ```
   네 화면 모두 녹화 시작. **상태 표시 버튼은 한 화면(8771)에서만** 누른다.
4. N-empty: 비컨 끄고 60 s(`pause` 표시). 비컨 켜기.
5. 점마다: 비컨을 점에 놓고 손을 뗀 뒤 그 점 버튼(예 `P23`) → 30 s → `moving` 버튼 → 다음 점. 사람은 구역 밖 같은 자리에 선다.
6. 네 화면 녹화 중지. 기록 파일 4개 이름을 `collection_log.md` 에 적는다.
7. **단계 B**: 네 보드에 탐침 빌드(`backups/2026-11-03_node_ble_chanprobe_build/`) 굽기 → 3–6 반복. 하트비트 `cp` 카운터(대응률)를 적는다.
8. 분석:
   ```bash
   make locate EXP=EXP-012-loc-chanprobe PHASE=A-baseline  FILE="data/raw/EXP-012-loc-chanprobe/live/<A1>.jsonl … <A4>.jsonl"
   make locate EXP=EXP-012-loc-chanprobe PHASE=B-chanprobe FILE="… <B1>.jsonl … <B4>.jsonl"
   make locate-compare EXP=EXP-012-loc-chanprobe
   ```
   결과: `results/EXP-012-loc-chanprobe/locate/<단계>/latest/`(windows/summary/by_point CSV, 그래프), `…/locate/compare/A-baseline__vs__B-chanprobe/<run>/`.

## 8. 승인

- 승인은 외부 승인 사이트에서 관리한다(2026-11-03부터 저장소에 승인 항목을 기록·검증하지 않음).

## 9. 분석 계획

- 도구: `make locate`, `make locate-compare` (`tools/aiglass/locate.py`, 정의는 그 파일 머리말).
- 방법: 가중 중심(wcentroid, 보정 없음), 경로손실 적합(pathloss), 지문 kNN(knn). B 단계는 각각 채널 사용 변형(+ch) 추가.
- 주 지표: 위치 오차 중앙값(m)과 95% CI(점 단위 군집 부트스트랩 2,000회, seed 12). 보조: p90, RMSE, 사분면 정확도, 유효 창 비율.
- 비교: `between_phases`(A→B 같은 방법, 환경 대조), `channel_effect`(B 안 채널 무시→+ch), `before_after`(A 채널 무시→B +ch).
- 그래프: 단계별 오차 CDF·방법별 막대·사분면 정확도·실제 vs 추정 지도, 비교 중앙값 막대·차이 막대(CI)·방법별 CDF 겹침.

## 10. 예상 위험과 한계

- `ble_rx_chan` 이 수신 채널이라는 가설이 틀리면 +ch 결과는 무의미 → 0-2 검증 전에는 B 단계를 수집해도 결론에 쓰지 않는다.
- 두 단계 사이 환경 변화(사람 위치, 문 열림) → H4 로 확인, 같은 날 연달아.
- 센서 시각은 PC 수신 시각 기준(USB 지연 수십 ms) → 1 s 창에서는 무시할 수준으로 본다(추정).
- 비컨 1개·방 1개 결과라 다른 방·안경 신호로 일반화하지 않는다. 안경은 송신 간격·채널 사용이 다르다.
- 같은 데이터로 보정·평가하지 않도록 방문 단위 교차검증. 격자점 사이 위치의 오차는 측정하지 않는다.
