# EXP-011-wifi-traffic 실험 계획서 — X01 Ultra 미디어 전송 중 Wi-Fi 데이터 프레임을 ESP32-C5 로 셀 수 있는가

> `make new EXP=EXP-011-wifi-traffic` 로 만든 계획서. 수치 설정은 `config.json` 이 우선이다.
> 배경·근거: `knowledge/wifi_traffic_observability.md` (공식 자료 + 2026-11-03 기능 점검). 표기: **[출처]** / **[기능 점검]** / **[추정]** / **미확인**.

| 항목 | 내용 |
|---|---|
| 실험 ID | EXP-011-wifi-traffic |
| 작성일 | 2026-11-03 |
| 작성자 / 책임 연구자 | TBD |
| 상태 | 계획 — 승인은 외부 승인 사이트(2026-11-03), 설정 검증 통과 → 녹화 가능. 가설·판정 기준은 제안(책임 연구자 확정 필요) |
| 관련 이전 실험 | EXP-010-x01-signals (같은 안경, 관리 프레임·BLE 특성 파악). 이 실험은 그 H3(미디어 전송 중 Wi-Fi)의 **데이터 프레임** 쪽을 맡는다 |

## 1. 연구 질문

- X01 Ultra 가 폰으로 미디어를 보내는 동안, 그 운영 채널에서 ESP32-C5(20 MHz 1×1)가 세는 **강신호 데이터 프레임 수**가 대조 상태보다 뚜렷이 늘어나는가?
- 그 프레임은 C5 가 디코드하는 형식(11g/HT)인가, 아니면 MISC(디코드 실패, 길이만)인가? [기능 점검] PC 의 802.11ac 고속 업로드는 셀 수 없었다.
- 거리에 따라 줄어드는가? (다중 센서 위치 추정에 쓸 수 있는 단서인가)
- 과제 종류: ☑ 탐지·위치 단서를 위한 **관측 가능성 확인**. 기종 분류 안 함. 채널 집계(`TRAFFIC`)는 송신원을 모르고, 송신원별 창 집계(`DSUM`, G-19 결정 2026-11-03)로 안경 토큰을 **구분**한다(거르지 않음).

## 2. 가설과 판정 기준 (제안 — 수집 전 고정)

시행 = 한 상태를 60 s 유지한 구간(`make live` 상태 버튼 사이). 지표는 `make live-traffic` 의 `traffic_by_state.csv`·`traffic_intervals.csv` 에서 계산한다.
- 강신호 데이터율 = `rssi_b0_hz + rssi_b1_hz` (RSSI ≥ -55 dBm 데이터 프레임/초, 미보정 RSSI)
- 시행 값 = 그 시행 안 5 s 구간들의 시간 가중 평균. 상태 표시에 걸친 구간은 제외한다.

| # | 가설 | 판정 기준 |
|---|---|---|
| H1 | 1 m 에서 media_transfer 의 강신호 데이터율이 off 보다 뚜렷이 높다 | 반복 3회 **모두** (xfer ÷ off) ≥ 5 **이고** (xfer − off) ≥ 10 frames/s → 지지. 1–2회만 맞으면 "부분", 0회면 기각 |
| H2 | 증가분은 C5 가 디코드한 프레임이다 | xfer − off 에서 (`fmt_11g_hz + fmt_ht_hz`) 증가 > `misc_hz` 증가 → 지지. MISC 증가가 더 크면 "통신은 있으나 프레임 단위로 못 셈"(HT40·다중 스트림 의심) |
| H3 | 거리에 따라 줄어든다 | 강신호 데이터율 시행 중앙값이 1 m > 4 m → 지지. 4 m 에서 강신호가 0 이면 `rssi_b2_hz` 도 함께 보고 |
| H5 | 안경 토큰(dsum)의 데이터 프레임률·RSSI 가 거리로 구분된다 | 1단계에서 `live.watch.wifi_tokens` 에 등록한 토큰의 media_transfer `frames_hz` 가 1 m > 4 m **이고** `rssi_mean` 차이 ≥ 6 dB (반복 3회 중앙값) → 지지 |
| H4 (대조) | 폰만 전송할 때는 H1 기준을 넘지 않는다 | N-phone-only 시행 3회 모두 H1 기준 미달 → 지지(안경 송신과 구분 가능). 넘으면 폰 송신이 혼동 요인이라는 뜻이므로 결론에 명시 |

n = 3 은 관측 가능성 확인용이다. 성능 근거로 인용하지 않는다. 판정 후 기준을 바꾸면 그 사실을 이 문서에 남긴다.

## 3. 대상 기기

| 레이블 | 모델 (판매 표기) | 펌웨어/앱 버전 | 기록 파일 |
|---|---|---|---|
| GLASSES-X01ULTRA | X01 Ultra (BT 5.3, Wi-Fi 4, JL7018F6 + V821) | 측정 당일 앱에서 확인 | `devices/targets/GLASSES-X01ULTRA.md` |

혼동 요인: 연구실 폰(동반 앱이 설치된 폰, 같은 폰을 N-phone-only 에 사용).

## 4. 수집 장비

| ID | 관측 방식 | 장비 | 소프트웨어 | 주요 설정 | 기록 파일 |
|---|---|---|---|---|---|
| OBS-C5-WIFI | wifi | ESP32-C5-DevKitC-1-N8R8 (PCB 안테나) | node_wifi 0.3.0 (2026-11-03 플래시, SELFTEST ok) | promiscuous, HT20, 채널 TBD, `FILTER ALL`, `TRAFFIC ON`, `DSUM ON`(창 500 ms) | `devices/collectors/OBS-C5-WIFI.md` |
| OBS-C5-COMBO | wifi+ble (시분할) | 같은 보드, node_combo 0.1.0 (2026-11-03 플래시, SELFTEST ok) | Wi-Fi 300 ms → BLE 200 ms 반복(config `live.slot`), Wi-Fi 는 위와 같음 + [안경 따라가기], BLE passive 스캔 | `devices/collectors/OBS-C5-COMBO.md` |

선택(있으면): 두 번째 ESP32 를 연구실 소유 **기준 송신기**로 써서 HT20/HT40 UDP 전송을 만들고, C5 가 HT40 프레임을 세는지 직접 확인한다. 이 경우 별도 조건으로 추가하고 지표에서는 제외한다.

## 5. 환경과 거리

- 장소: 사람 없는 시간대의 연구실(차폐실이 있으면 우선). 주변 AP 는 끌 수 없으므로 N-empty 로 배경을 잰다.
- 배치: 센서 고정, 안경 고정대를 1 m·4 m (줄자, 안테나 면 정면). 폰은 안경 옆 30 cm 에 고정.
- 사전 스캔: 1단계 채널 탐색 결과(안경 운영 채널의 배경 데이터율)를 `collection_log.md` 에 적는다.

## 6. 조건과 표본 설계 (`config.json` conditions)

| 조건 ID | 표본 | 거리 | 상태 | 반복 × 시간 |
|---|---|---|---|---|
| P-X01-off-1m | positive(기준) | 1 m | off | 3 × 60 s |
| P-X01-idle-1m | positive | 1 m | connected_idle | 3 × 60 s |
| P-X01-xfer-1m | positive | 1 m | media_transfer | 3 × 60 s |
| P-X01-xfer-4m | positive | 4 m | media_transfer | 3 × 60 s |
| N-phone-only-1m | negative | (폰 1 m) | phone_only_transfer | 3 × 60 s |
| N-empty | negative | — | empty | 3 × 60 s |
| C-pc-upload | control | — | pc_upload | 1 × 60 s (지표 제외) |

순서: off → idle → xfer 를 한 묶음으로 반복한다(전송 직후 잔류 트래픽이 다음 off 에 섞이지 않게 상태 사이 30 s 쉼). 거리 4 m 묶음은 1 m 세 묶음이 끝난 뒤 진행한다.

## 7. 절차

0. **사전 확인**: 연구실·대상 교실에 연구자 기기 외 기기(학생 기기 포함)가 없는지 확인하고 `collection_log.md` 에 시각과 함께 적는다(외부 승인 사이트의 승인 조건). 있으면 시행하지 않는다.
1. **1단계 채널 탐색** (실험실 화면에서): `make live EXP=EXP-011-wifi-traffic PORT=/dev/ttyACM0 ID=OBS-C5-WIFI TRAFFIC=1 DSUM=1` 을 띄우고, 화면의 **Wi-Fi 채널 → [안경 따라가기]**를 켜 둔다(전송마다 찾기 → 고정 → 10 s 안 보이면 다시 찾기, 녹화 중에도 동작, 등록 안경 토큰은 세기와 무관하게 바로 잡음). 예비 시행 결과 안경은 폰 AP 에 붙는 클라이언트이고 채널이 전송마다 바뀔 수 있다(`reports/EXP-011-wifi-traffic/pilot_attribution_20261103.md`). 한 번만 찾을 때는 [안경 찾기]를 누른 뒤 사진 전송을 시작한다. 2.4 GHz 채널을 0.4 s 씩 반복해 돌다가 강신호(최대 RSSI ≥ -50 dBm, 2프레임 이상, probe_req 제외) 송신원이 잡힌 채널에 고정한다(최대 180 s, 녹화 중에도 됨). 안경 Wi-Fi 는 전송할 때만 잠깐 켜지는 것으로 보여 한 바퀴 훑기([채널 훑기])로는 놓칠 수 있다(2026-11-03 실험실 첫 시도: 훑기 동안 전송이 없었고, probe_req 때문에 ch2 가 잘못 뽑힘 → probe_req 제외로 수정). 표의 행 클릭 = 그 채널로 이동. 전송마다 채널이 바뀌는지는 미확인이므로 시행마다 고정된 채널을 collection_log 에 적는다. 새 비컨·P2P 액션 프레임(`action:public:vendor:506F9A:09`)도 함께 본다. `make live-onset … STATE=media_transfer` 로 귀속 후보를 확인한다. 정한 채널을 `config.json` `observers[0].settings.channel` 에 적는다. 같은 채널에서 `DSUM=1` 로 off → media_transfer 를 3회 기록하고 `make live-onset … STATE=media_transfer` 의 `repeat.csv` 에서 3/3 후보이면서 `kinds` 에 `data_sum` 이 있는 토큰을 안경으로 귀속해 `live.watch.wifi_tokens` 에 적는다(근거 run_id 를 collection_log 에).
2. **2단계 집계**: `make live EXP=EXP-011-wifi-traffic PORT=/dev/ttyACM0 ID=OBS-C5-WIFI CH=<채널> TRAFFIC=1 DSUM=1` (화면에서 안경 토큰은 watch=token 으로 표시) → ● 녹화 → 상태 버튼으로 §6 순서를 진행한다(상태마다 60 s 이상, traffic 줄은 5 s 간격이므로 구간 최소 10개).
3. 시행마다 `collection_log.md` 에 상태 시작 시각, 전송 파일 크기, 특이사항(다른 사람 입실 등)을 적는다.
4. 분석: `make live-traffic EXP=EXP-011-wifi-traffic FILE=data/raw/EXP-011-wifi-traffic/live/<run_id>.jsonl` → `results/…/live/traffic/<run_id>/`, `make live-dsum … FILE=…` → `results/…/live/dsum/<run_id>/dsum_by_state_token.csv` (H5).
5. 같은 기록으로 `make live-summary` 를 실행해 관리 프레임 쪽 결과도 함께 본다.

## 8. 승인

- 승인은 외부 승인 사이트에서 관리한다(2026-11-03부터 저장소에 승인 항목을 기록·검증하지 않음).

## 9. 분석 계획

- 주 지표: 상태별 강신호 데이터율, off 대비 비율(`base_ratio_data`), 형식별 비율(fmt), MISC 비율
- 보조: `data_kBps`, ToDS/FromDS 비율(안경 AP 면 FromDS 증가, Wi-Fi Direct GO 도 AP 처럼 동작 [추정]), 제어 프레임률
- 그래프: `results/…/plots/data_hz_by_rssi.svg` (상태 × RSSI 구간)

## 10. 예상 위험과 한계

- 예비 시행(2026-11-03 PILOT-1~12)은 OBS-C5-WIFI(Wi-Fi 만)로 했다. 이후 같은 보드를 **OBS-C5-COMBO(node_combo, BLE·Wi-Fi 시분할)** 로 바꿨다(G-20 B 구현). 시분할이라 Wi-Fi 를 듣는 시간이 60% 로 줄어 짧은 전송을 놓칠 수 있다 → 본 시행 전에 따라가기 포착률을 다시 확인하고, 트래픽 비교는 `listen_ratio` 로 보정한다. 상태 버튼에 `pairing` 을 추가했다(BLE 쪽 관찰용).

- 안경이 HT40 이나 5 GHz 를 쓰면 HT20 고정 수신으로는 데이터 프레임이 빠질 수 있다 → MISC 와 형식별 수로 진단하고, 필요하면 펌웨어 HT40 수신 옵션을 따로 검토한다(미구현).
- `traffic` 집계는 송신원을 구분하지 못한다(폰 송신도 함께 세어짐) → H4·ToDS/FromDS 로 해석. `dsum` 은 송신원별이지만 창 표가 16개라 송신원이 많으면 `n_dtab_full` 이 오른다(hb 로 확인).
- 안경이 Wi-Fi 주소를 세션마다 바꾸면(랜덤 주소) 토큰이 바뀐다 → 시행 묶음마다 귀속을 다시 확인한다.
- AMPDU 서브프레임마다 콜백이 오는지 미확인 → 프레임 수는 상대 비교로만 쓴다.
- 기능 점검 중 보드 재부팅 1회(재현 안 됨). `make live-traffic` 이 카운터 감소 구간을 버리고 `run_manifest.json` `stats.n_reset` 에 남긴다.
- RSSI 미보정, PCB 안테나 방향성.

## 11. 결과 요약 (완료 후)

- 결과 보고서: `reports/EXP-011-wifi-traffic/`
- 다음 실험: 결과에 따라 (a) 다중 센서 dsum 위치 실험(대상 교실), (b) HT40 수신 옵션
