# EXP-012-loc-chanprobe 수집 기록

> 시행마다 한 줄. 같은 내용을 `data/raw/EXP-012-loc-chanprobe/trials.csv` 에도 기록한다(분석은 CSV 기준).
> 사람 이름, 연락처, 주변인 정보 등 개인정보는 적지 않는다.

## 세션 정보

| 항목 | 내용 |
|---|---|
| 날짜 | |
| 기록자 (이니셜/역할) | |
| 장소 (일반 명칭) | |
| 수집 장비 ID와 소프트웨어 버전 | |
| 대상 기기 펌웨어/앱 버전 (세션 시작 시 확인) | |
| 사전 대조 시행 결과 | |
| 주변 무선 환경 메모 | |

## 단계별 기록 (EXP-012 전용)

| 단계 | 센서 펌웨어 (빌드 산출물 경로·SHA-256 앞 8자) | 기록 파일 C1 / C2 / C3 / C4 | 방문별 점 순서 (무작위) | 하트비트 `cp` (B 단계 끝 값) | 특이사항 |
|---|---|---|---|---|---|
| A-baseline | | | 1: … 2: … 3: … | (해당 없음) | |
| B-chanprobe | | | 1: … 2: … 3: … | [rx_calls, rx_isr, ev_in_rx, ev_out_rx, multi, ring_full, send_fail, match, nomatch, skip] | |

- 분석 명령과 결과 run_id 도 여기에 적는다 (`make locate …` 출력 첫 줄).

## 시행 기록

| trial_id | condition_id | repetition | started_at (현지 ISO 8601) | event_time_s | 원본 파일명 | 특이사항 |
|---|---|---|---|---|---|---|
| | | | | | | |

## 이탈·이상 사항

- 계획과 다르게 진행한 점, 제외한 시행과 이유:
