# 지표 정의와 선택 이유

모든 지표는 **시행(trial) 단위**로 계산한다. 한 시행 = 한 조건에서 정해진 시간(`duration_s`) 동안의 관측.
코드: `tools/aiglass/metrics.py`(공식), `tools/aiglass/evaluate.py`(적용 범위).

## 탐지 (존재 여부, 이진)

평가 대상: 양성(positive) + 음성(negative) 시행. 대조(control) 시행은 제외.

| 지표 | 식 | 의미 |
|---|---|---|
| 정밀도 | TP/(TP+FP) | "있다"고 했을 때 실제로 있었던 비율 |
| 재현율(탐지율, TPR) | TP/(TP+FN) | 실제로 있을 때 잡아낸 비율 |
| F1 | 2TP/(2TP+FP+FN) | 정밀도·재현율 조화평균 |
| 오탐률(FPR) | FP/(FP+TN) | 없을 때 "있다"고 한 비율 |
| 특이도, 정확도 | TN/(TN+FP), (TP+TN)/N | 보조 |

- 정밀도·F1·정확도는 **양성/음성 시행 비율에 따라 달라진다**. 실험 간 비교에는 재현율·오탐률을 우선 본다.
- 재현율·오탐률에는 **Wilson 95% 신뢰구간**을 붙인다. 시행 수가 수십 개면 구간이 넓다는 점을 보고서에 적는다.
- 분모가 0이면 `n/a` (예: 거리 그룹에는 음성 시행이 없어 FPR이 n/a).

## 탐지 지연

- 정의: `decision_time_s − event_time_s` (초). 결정 시각 = 일치 관측 수가 `min_matching_observations` 에 처음 도달한 시각.
- 탐지된 양성 시행(TP)만 대상. 미탐지 시행 수(`n_positive − n_detected`)를 함께 보고한다. 미탐지를 무한대로 넣지 않으므로 지연은 반드시 재현율과 같이 읽는다.
- 혼동 유발 신호 때문에 대상 작동 전에 결정이 나면 음수가 될 수 있다 — 그대로 남겨 원인 분석에 쓴다.
- 요약: 평균, 중앙값, p90(선형 보간), 최소·최대.

## 기종 식별 (다중 클래스)

| 범위 | 평가 대상 | 레이블 | 의미 |
|---|---|---|---|
| `conditional` | 실제 양성이고 탐지된 시행 | 기종들 | 탐지 성공을 전제로 한 순수 식별 성능 |
| `end_to_end` | 모든 평가 시행 | 기종들 + `none` | 탐지+식별을 합친 실제 사용 성능(open-set) |

- 기종별 정밀도·재현율·F1, 정확도, macro-F1(지지도 0인 클래스와 `none` 제외)을 계산하고 혼동행렬을 CSV로 저장한다.

## 관측 방식 비교

`evaluation.modality_sets` 의 각 조합(예: `ble`, `wifi`, `ble+wifi`)마다 같은 규칙을 **해당 방식 관측값만으로** 다시 적용해 위 지표를 모두 계산한다. `ble+wifi` 는 두 방식 관측을 합친 뒤 규칙을 적용한다(일치 관측 수를 합산).

## 기준선 탐지기의 위치

현재 탐지기는 설정 파일의 서명 규칙(`detector.signatures`)으로 동작하는 **기준선**이다. 학습 기반 분류기를 붙이려면 같은 `predictions.csv` 형식(`trial_id, modality_set, pred_present, pred_label, decision_time_s`)을 만들도록 `evaluate.predict_all` 을 교체하면 지표 코드는 그대로 쓸 수 있다. 학습 기반이면 학습/평가 시행 분리(조건·세션 단위)를 반드시 설정에 기록한다.

## 다중 센서 수신 검증 (`make net-check`, 2026-11-04)

센서 → 노트북 업링크 계통의 품질 지표. 탐지 지표가 아니며 **기록 파일(`make live` JSONL) 하나 = 시행 하나** 단위로 센서별·전체(ALL) 값을 낸다.
코드: `tools/aiglass/net_check.py`(기록), `tools/aiglass/live_health.py`(화면 판정). 손계산 테스트: `tests/test_net_check.py`.
기준 초·창 길이(`live.health`)와 끝 여유(`net_check`)는 config 에서 읽고, 실측 전 **시작값**이다(G-17, G-28).

| 지표 | 식 (분모·단위) | 주의 |
|---|---|---|
| 관측 전달률 `obs_delivery` | 받은 obs 수 ÷ hb `n_out` 증가분. (센서, 부팅)마다 첫 hb ~ 끝 hb 구간, obs 는 기기 시각이 (시작 hb, 끝 hb] 인 것. 끝 hb = 받은 obs 최대 기기 시각 − (hb `net_batch_ms` + `end_margin_extra_s`) 이하의 마지막 hb. ALL = 합 ÷ 합 | hb 경계를 넘는 큐 지연 때문에 1 을 조금 넘을 수 있음. hb 가 2개 미만이거나 끝 여유 뒤 hb 가 없으면 빈칸 |
| 부팅 구분 | 기록 줄 `boot_id`(UDP) 변경, 없으면 기기 시각이 이전 최대보다 10 s(`live.REBOOT_JUMP_MS`) 넘게 되감김 | 부팅 직후 10 s 안 재부팅은 USB·TCP 에서 놓칠 수 있음 |
| 데이터그램 유실률 `dgram_loss` | seq 공백 ÷ (받은 수 + 공백), (센서, boot_id)별. 늦게 온 번호는 공백에서 뺌. 중복·순서 바뀜은 따로 | UDP + `src:"dgram"` 줄이 있는 기록만 |
| 가용률 `availability` | online 시간 ÷ 시행 시간. 시행 = 머리줄 ~ 마지막 줄. 수신 간격 g 마다 online += min(g, stale_s), stale += g 중 stale_s~offline_s, offline += max(0, g − offline_s). 시작 시각을 가상 수신으로 둠 | 오프라인 횟수 = offline_s 넘는 간격 수, 최장 오프라인 = max(g − offline_s). ALL = online 합 ÷ (시행 × 센서 수) |
| 재부팅·끊김 | 부팅 수 − 1, 오프라인 횟수 | |
| 도착 지연 `delay_*_s` | 수신 시각 − (기기 시각 + 오프셋), 오프셋 = (센서, 부팅)별 (수신 − 기기 시각) 최솟값 | 가장 빨리 온 관측 대비 **추가** 지연(≥ 0). 1 s 묶음이면 묶음 대기가 대부분. 시계 표류 미보정. `delay_p90_over_batch` = p90 ÷ 묶음 주기 |
| 처리량 | obs/s, dgram/s, B/s(dgram `wire_len` 합) ÷ 시행 시간. `board_b_tx_per_s` = hb `b_tx` 증가분 ÷ 기기 시간 | B/s 는 UDP 만 |
| 보드 안 손실 | hb `n_drop`·`n_net_drop`·`n_usb_drop`·`n_retry`·`n_early` 증가분(부팅마다 첫→끝 hb, 합), `heap_min` = net 줄(NETINFO) 최솟값 | NETINFO 를 보내지 않으면 heap_min 빈칸 |
| 동시 관측률 | 기준 송신원(`net_check.reference`: CID·토큰) obs 를 정렬 시각으로 `coobs_window_s` 칸에 넣고 칸마다 본 센서 수의 분포. `coobs_all_ratio` = N개 모두 본 칸 ÷ 시행 안 완전한 칸 수. 센서별 `ref_window_hit_ratio` = 본 칸 ÷ 칸 수 | 센서마다 독립이면 모두 본 비율은 적중률의 곱 → 센서 수가 늘면 자연히 준다. 센서 수 영향은 **센서별 적중률**로 비교 |
| 수신기 부하 | `udp_stats` 의 `q_delay_ms_med`(5 s 구간 중앙값들의 중앙값)·`q_delay_ms_max`(최댓값), `_bad`(해석 실패 데이터그램, 실행 이후 누적 마지막 값), dgram `bad_lines` 합 | |
| 링크 복구 `recovery_s` | `net_check.restore_state` 상태 표시(예 `ap_on`) 뒤 그 센서에서 처음 받을 때까지(s), 표시가 여러 번이면 최댓값 | 못 받으면 빈칸 |

화면(`make live`)의 pin 요약은 최근 `window_s` 의 센서별 수·수신율(수 ÷ window_s)·RSSI 중앙값·p10·p90·최대(선형 보간 분위수)·수신 간격 중앙값·최대, 그리고 지금 online·stale 인 센서 중 본 센서 수와 `coobs_window_s` 칸 중 그 센서들이 모두 본 칸의 비율이다. 고정은 표시만 하고 거르지 않는다(G-19).
