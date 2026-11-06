# EXP-015-multi-uplink 실험 계획서: 여러 Wi-Fi 센서 동시 업링크 수신 검증

> `make new EXP=EXP-015-multi-uplink` 로 만들고 2026-11-04 에 채웠다. 수치 설정(조건·반복·시간·순서·기준 초)은 `config.json` 이 우선이다.
> 배경: EXP-014 사전 점검 0-4~0-15(보드 1대 송신 기능 점검), `docs/decisions.md` G-21·G-27·G-28. 수신 계통 검증 실험이라 대상은 연구실 기준 비컨이고, 사람·안경은 다루지 않는다.
> 표기: **[출처]** / **[코드 확인]** / **[추정]** / **미확인**.

| 항목 | 내용 |
|---|---|
| 실험 ID | EXP-015-multi-uplink |
| 작성일 | 2026-11-04 |
| 작성자 / 책임 연구자 | TBD |
| 상태 | **계획** — 판정 기준값(H1–H6)은 제안. 책임 연구자가 수집 전에 확정(G-28). 승인은 외부 승인 사이트에서 관리 |
| 관련 이전 실험 | EXP-014-net-uplink (보드 1대 업링크·간섭) |

## 0. 시작 전 조건 (사전 점검, 시행 날마다 `collection_log.md` 에 기록)

| # | 조건 | 상태 (2026-11-04) |
|---|---|---|
| 0-1 | **보유 대수**: XIAO ESP32-C3 + 외장 U.FL 안테나가 센서 4대 + 기준 비컨 1대 = 5대 필요. 대수·위치는 결과를 보며 조정한다(7.1절) | **미확인** (기록상 node_ble net 실기는 C3 2대) |
| 0-2 | 모든 센서 펌웨어 **node_ble 0.5.6-net**(SYNC·보드 태그 포함) — `make board-setup` 이 굽고 확인. 센서 목록 패널 "펌웨어" 열로 재확인 | 빌드 완료(2026-11-05), 보드에는 아직 |
| 0-3 | **안테나 연결·방향**: 외장 U.FL 안테나 연결, 수직, 모든 보드 같은 방향. XIAO C3 는 내장 안테나가 없어 안테나 없이는 링크가 자리·방향에 크게 좌우됨(EXP-014 0-9, 같은 자리 3회 전달 0.86/0.95/1.00) | 보드별 확인 필요 |
| 0-4 | **observer_id 중복 없음**: 보드마다 `make board-setup EXP=EXP-015-multi-uplink PORT=… ROLE=c3 SSID=… HOST=…` (ID 자동 OBS-B01…, 대장 `devices/boards.csv` 와 보드 태그로 중복 검사·저장·재시작 확인, 실험 키 KEYSAVE). 같은 ID 두 대가 보내면 수신기는 한 보드의 재부팅으로 잘못 센다 → 센서 목록 패널에서 대수·ID 확인. 보드에 ID 스티커 | 도구 준비(2026-11-05), 실험 키 생성됨 |
| 0-5 | **핫스팟**: Windows 모바일 핫스팟 2.4 GHz, 노트북 절전(무선 어댑터 절전·화면 꺼짐 시 절전) 끔. 실제 채널은 시행마다 기록(Windows 는 채널 선택 불가 — EXP-014 0-1) | 미확인 |
| 0-6 | **전원**: 보조배터리 저전류 자동 꺼짐(EXP-014 0-4 새 문제) → 저전류 모드 지원 배터리·LiPo·USB 전원 중 하나로 통일하고 기록. 전원이 꺼지면 센서 목록에서 offline·재부팅으로 보임 | 미해결 |
| 0-7 | **수신 경로**: `make net-relay UDP=1` (Windows) + `make live EXP=EXP-015-multi-uplink PORT=udp:17777` (WSL). 방화벽 UDP 7777 허용 | 중계 + `net_udp` 해석은 보드 1대로 기능 점검(EXP-014 0-12~0-15). `make live PORT=udp:` 경로와 이번에 추가한 센서 목록·pin 화면은 **실기 미확인**(가짜 보드 테스트만) |
| 0-8 | **기준 비컨**: XIAO C3 `MODE BEACON` (0xFFFF, 100 ms), 구역 중앙 높이 1.2 m | 보드 여유 미확인 |
| 0-9 | **주변 BLE 부하 기기(BLE-LOAD)**: 연구실 소유 기기로만(예: 연구실 스마트폰의 BLE 광고 앱, CID ≠ 0xFFFF). 학생·외부인 기기 쓰지 않음. 실제 부하는 센서 목록 obs/s 로 기록 | 기기 선정 필요 |
| 0-11 | **시간 기준(SYNC)**: `make live` 가 5 s 마다 SYNC(`live.sync_s`). 첫 녹화 뒤 `make sync-check EXP=EXP-015-multi-uplink FILE=<기록>` 으로 센서마다 sync 표본·퍼짐 확인 | — |
| 0-10 | **예열**: 센서를 켜고 `schedule.warmup_s`(30 s) 지난 뒤 녹화 시작(부팅 직후 n_net_drop — EXP-014 0-9) | — |

## 1. 연구 질문

같은 핫스팟·같은 채널로 센서 N대(1/2/4)가 동시에 보낼 때 **관측 전달률·데이터그램 유실·가용률·도착 지연·기준 비컨 동시 관측률**이 1대일 때와 같은가? 어디서부터(센서 수, 모서리 거리, 주변 BLE 부하, 링크 끊김) 떨어지는가?

- 과제 종류: 탐지·식별 아님. **수신 계통 검증**(위치 추정 입력의 품질).

## 2. 가설과 판정 기준 (**제안 — 책임 연구자가 수집 전에 고정**, 기준값은 G-28)

지표 정의는 `knowledge/metrics.md` "다중 센서 수신 검증" 절, 계산은 `make net-check`. 분석 단위 = 기록 1개(시행) × 센서.

| # | 가설 | 판정 기준 (제안) |
|---|---|---|
| H1 | 센서 수가 늘어도 관측이 다 도착한다 | link_event=none 인 모든 시행·센서에서 `obs_delivery` ≥ 0.99 |
| H2 | 데이터그램 유실이 거의 없다 | link_event=none 인 모든 시행·센서에서 `dgram_loss` ≤ 0.01 |
| H3 | 센서가 계속 살아 있다 | link_event=none 인 모든 시행·센서에서 `availability` ≥ 0.99, `reboots` = 0 |
| H4 | 지연이 묶음 주기에 묶인다 | link_event=none 인 모든 시행·센서에서 `delay_p90_s` ≤ 묶음 주기(hb `net_batch_ms`, 1 s) + 0.5 s |
| H5 | 센서 수가 BLE 수신을 줄이지 않는다 | 같은 배치·부하에서 센서별 `ref_window_hit_ratio` 의 중앙값이 N=4 ≥ 0.9 × N=1. `coobs_all_ratio` 는 기술 통계로 보고하고 독립 가정 기댓값(센서별 적중률의 곱)과 나란히 적는다 — 모든 센서가 본 칸 비율은 센서가 독립이어도 센서 수가 늘면 줄어들기 때문 |
| H6 | 링크 끊김에서 스스로 복구한다 | linkdrop 시행에서 `recovery_s` ≤ 30 (ap_on 표시 후 모든 센서 재수신), `reboots` = 0. 끊긴 동안 잃은 관측 수(`n_out_delta` − `obs_received_in_hb`)는 보고만 |

n = 3/조건은 장비 특성 확인용이다. 결과를 본 뒤 기준을 바꾸면 이 문서에 사실과 이유를 남긴다.

## 3. 대상 기기 (기준 송신원)

| 레이블 | 모델 | 펌웨어 | 설정 | 기록 파일 |
|---|---|---|---|---|
| REF-BEACON | XIAO ESP32-C3 `MODE BEACON` | node_ble (MODE BEACON), 버전은 collection_log | CID 0xFFFF, 비연결 레거시 광고 100 ms, 구역 중앙, 높이 1.2 m | `devices/targets/REF-BEACON.md` |

안경은 쓰지 않는다.

## 4. 수집 장비

| ID | 관측 방식 | 장비 | 소프트웨어·버전 | 주요 설정 | 쓰는 조건 |
|---|---|---|---|---|---|
| OBS-B01 | ble | XIAO ESP32-C3 + U.FL 안테나 | node_ble 0.5.6-net | UDP·BIN·압축 끔·1 s 묶음(G-27), FILTER ALL, SYNC | N ≥ 1 |
| OBS-B02 | ble | 〃 | 〃 | 〃 | N ≥ 2 |
| OBS-B03 | ble | 〃 | 〃 | 〃 | N = 4 |
| OBS-B04 | ble | 〃 | 〃 | 〃 | N = 4 |

수신: 노트북(Windows 핫스팟) → `make net-relay UDP=1` → WSL `make live EXP=EXP-015-multi-uplink PORT=udp:17777`. 센서 목록 패널이 센서별 상태·유실·재부팅·hb 카운터를, pin 패널(기본 `cid:0xFFFF`)이 센서별 비컨 수신·동시 관측을 보여 준다.
※ 2026-11-05: 센서 이름을 옛 OBS-C1~C4-BLE 에서 OBS-B01~B04 로 바꿨다(보드 식별, `make board-id`). 장비 기록 `devices/collectors/OBS-B0n.md` 는 보드 미배정 상태로 만들어 두었고, 보드를 세팅하면 칩·펌웨어·보드 태그가 채워진다.

## 5. 환경과 배치

- 장소: 연구실(일반 명칭만). 측정 중 학생·외부인 기기 없음(G-19 범위).
- **near**: 노트북·센서·비컨을 1 m 안에, 센서끼리 약 0.3 m.
- **corner**: 4 m × 4 m 구역 모서리 (0,0)(4,0)(4,4)(0,4)에 B01~B04, 비컨은 중앙 (2,2)(센서까지 2.83 m, 기하 계산). 노트북은 구역 가장자리 (2,0) 근처 — 실제 위치를 기록. N=1 은 B01, N=2 는 B01·B02. 좌표는 계획값이고 실험실에서 실측해 `config.json`(observers `corner_xy_m`, `localization.anchors`)을 고친다.
- 높이는 모두 1.2 m, 안테나 수직.

```
 (0,4) B04 ──────── B03 (4,4)
   │                  │
   │      BEACON      │
   │      (2,2)       │
   │                  │
 (0,0) B01 ── 노트북 ── B02 (4,0)
            (2,0)
```

## 6. 조건과 표본 설계 (`config.json` conditions)

| 요인 | 수준 |
|---|---|
| 센서 수 `n_sensors` | 1 / 2 / 4 (보유 대수에 맞춤, 0-1) |
| 배치 `placement` | near(1 m) / corner(4 m 구역) |
| 주변 BLE 부하 `ble_load` | ambient(그대로) / added(BLE-LOAD 추가) |
| 링크 끊김 `link_event` | none / hotspot_off_30s (N=1·N=4, corner, ambient 만) |

- 12 조건(3 × 2 × 2) × 120 s + 링크 끊김 2 조건 × 150 s, 각 3회 = **42 시행, 약 87 분**(배치·전원 바꾸는 시간 별도).
- **순서**: 블록 = (배치, 센서 수). 블록 순서와 블록 안 시행 순서를 `schedule.seed` 로 섞었다(`config.json` `schedule.order`). 링크 끊김 시행은 재접속 여파가 다른 시행에 번지지 않게 블록 맨 뒤.
- 대조: 각 블록의 ambient 시행이 부하 조건의 대조. N=1 이 센서 수 비교의 기준.

## 7. 절차

1. 사전 점검 0-1~0-10. `make validate EXP=EXP-015-multi-uplink` 로 설정 확인(원본 CSV 미생성 오류는 이 실험에서 정상 — live 기록만 씀).
2. `make live EXP=EXP-015-multi-uplink PORT=udp:17777` → 화면 센서 목록에서 이 블록의 센서 N대가 모두 online, 펌웨어 0.5.6-net, ID 맞는지 확인. 당일 순서·명령은 `docs/planning/lab_day_setup.md`.
3. 시행마다 상태 `trial` 을 누르고 ● 녹화 시작 → `duration_s` 뒤 ■ 중지. **녹화 1개 = 시행 1개.**
4. 링크 끊김: 40 s 에 핫스팟 끄고 `ap_off`, 70 s 에 켜고 `ap_on`, 150 s 에 중지.
5. 시행마다 `collection_log.md` 에 trial_id(조건#반복), 기록 파일, 핫스팟 채널, 전원, 화면의 obs/s·이상 사항을 적는다.

### 7.1 실험 중 조정 (2026-11-05 사용자 결정: 센서 수·위치는 결과를 보며 조정)
- 바꾸는 단위는 **블록**이다. 블록을 시작하기 전에 `config.json`(observers 좌표·`localization.anchors`, 해당 conditions 의 `n_sensors`·`description`)을 고치고 `make validate` 를 다시 돌린다.
- `collection_log.md` 에 바꾼 시각, 이전 값 → 새 값, 이유(어떤 결과를 보고)를 적는다. 이미 수집한 시행의 조건·기록은 고치지 않는다.
- 판정 기준(H1–H6)은 조정과 별개로 수집 전에 고정한다. 조정 때문에 기준을 바꾸면 그 사실과 이유를 2절에 남긴다.
- 위치 계산 틀: `config.json` `localization`(phase `W-wireless`, 점 C·P11~P44 = 표시 버튼). 실측 좌표로 고친 뒤 `make locate EXP=EXP-015-multi-uplink PHASE=W-wireless FILE=…`.

## 8. 승인

- 승인은 외부 승인 사이트에서 관리한다. 이 저장소에는 승인 항목을 기록하거나 검증하지 않는다.

## 9. 분석 계획

- 시행별: `make net-check EXP=EXP-015-multi-uplink FILE=data/raw/EXP-015-multi-uplink/live/<기록>.jsonl` → `results/EXP-015-multi-uplink/net/<기록>/`.
- 센서 수 비교: 같은 배치·부하의 기록을 한꺼번에 넣는다(예: near·ambient 9개) → `results/…/net/compare/` (센서 수별 중앙값 그래프 + 기록별 CSV). 비교 축이 섞이지 않게 배치·부하별로 따로 실행하고, 실행마다 `compare/` 를 다른 이름으로 옮겨 둔다(같은 폴더를 덮어씀).
- 주 지표: obs_delivery, dgram_loss, availability, delay_p90_s, ref_window_hit_ratio. 보조: coobs_all_ratio, obs_per_s·bytes_per_s, d_n_net_drop·d_n_retry·d_n_early, q_delay_ms_max, recovery_s.
- 결과 반영: H1·H2 기각 → 펌웨어 묶음·버퍼(0.5.x)와 센서별 송신 시점 분산을 먼저 본다. H5 기각 → 센서 배치 간격·송신량(G-26 재검토 근거). H6 기각 → 펌웨어 재접속 로직.

## 10. 예상 위험과 한계

- 센서마다 위치·방향이 달라 corner 의 비컨 수신율 차이는 센서 수 효과와 거리 효과가 섞인다 → 센서 수 비교는 같은 센서(C1)의 값으로도 본다.
- 1 s 묶음이 센서 간에 같은 순간에 몰리면(전원 동시 투입) 충돌이 늘 수 있다 — 송신 시점은 보드 부팅 시각에 따라 정해짐 [코드 확인 필요, 미확인].
- 도착 지연은 기기 시계와 호스트 시계의 최소 차이 기준 상대값이고, 120 s 동안의 시계 표류는 보정하지 않는다.
- Windows 핫스팟·WSL 중계 경로의 손실과 무선 손실을 이 실험만으로는 나누지 못한다(데이터그램 유실 = 둘 다 포함). 수신기 큐 지연(q_delay_ms)은 WSL 안쪽만 잰다.
- BLE-LOAD 의 실제 부하량은 기기 앱 설정에 따라 다르다 → 센서 obs/s 로 사후 기록.

## 11. 결과 요약 (완료 후)

- 결과 보고서: `reports/EXP-015-multi-uplink/`
- 다음 실험: 위치 추정 입력(EXP-012) 을 무선 센서 4대로 반복
