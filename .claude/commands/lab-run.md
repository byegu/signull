---
description: 실험실 실측 당일 진행 — "실측 시작하자"에 응답해 세팅부터 측정·결과 정리까지 lab_run.py 파이프라인으로 AI가 처리
argument-hint: "[init|next|finish] (비우면 처음 세팅부터, 이미 진행 중이면 이어서)"
---

실험실 실측을 진행한다. 사용자가 "실측 시작하자"(또는 비슷한 말)라고 하면 이 지침을 처음부터 따른다.
먼저 `docs/lab-run-plan.md`(계획·규칙)와 `docs/lab-run-checklist.md`(점검 ID 뜻)를 읽는다. 보고·질문은 한국어로 한다.
인자가 `$ARGUMENTS` 로 오면 0단계 확인 뒤 그 하위 명령부터 실행한다.

## 0. 이어서인지 확인

저장소 루트에서 `python3 infra/sensor-forwarder/lab_run.py next` 를 실행한다.
- 상태가 나오면(오늘 측정 폴더가 이미 있음) **3단계로** 바로 가서 이어 진행하고, 지금 단계를 한 줄로 알린다.
- "state.json 없음" 이면 1단계부터 한다.

## 1. 시작 안내 (사람에게 먼저 보여 주기)

아래를 한 번에 짧게 보여 주고 시작 동의를 받는다.
- 오늘 순서: 세팅(약 20–30분) → 구간 측정(`docs/lab-run-plan.csv` 표, 합계 분 + 전환 2분씩) → 종료·결과(약 10분).
- 사람이 할 일: 노트북 전원·절전 끄기, 센서 4대 배치·전원, 창 열기·닫기, 웹에서 교시 시작·센서 연결 확인,
  구간마다 안경 배치, 서버 로그 받아 붙여 넣기(SSH 없음), FAIL 수용·재측정 결정.
- AI가 할 일: 설치·핫스팟·점검 실행, 구간 시각 기록, 10분마다 감시, 결과·보고서 작성.
- 계획 CSV 표(구간·분·안경·자리)를 보여 주고 **확정인지** 묻는다. 바꾸라면 CSV 를 고친 뒤(커밋하지 않음) 다시 보여 준다.

## 2. 세팅 (각 항목 명령 출력으로 확인, 추측으로 넘기지 않음)

1. 코드: `git status --short`, 현재 브랜치·HEAD 를 확인한다. `infra/sensor-forwarder/lab_run.py`·`lab_check.py` 가 없으면
   `feature/S15P31B104-213-lab-run-logs` 브랜치(또는 병합된 develop)로 맞출지 사람에게 묻는다. 사용자 변경을 덮어쓰지 않는다.
2. 서버 준비: `docs/problem/README.md` 의 "측정 당일 서버 담당 요청" 명령·SQL 을 서버 담당에게 한 번에 요청하고 결과를 받는다
   (시연 모드, 분석기 토큰, 방화벽 허용 대역, 번들, 센서 enabled, 고사실 21 세션 하나, layoutVersion). 최신 develop 이 dev 에 배포됐는지도 묻는다.
   안 됐으면 서버 쪽 성능 값(`event_sent`·`gateway_summary`)이 안 나온다는 점을 알리고 진행 여부를 묻는다.
3. 측정 폴더: `python3 infra/sensor-forwarder/lab_run.py init`(계획을 바꿨으면 `--plan <파일>`).
4. 핫스팟: `make -C Iot hotspot` 실행.
5. 사전 점검: `lab_run.py check`(preflight). FAIL 별 처리:
   - **P1 구버전 설치**: 동의를 받고 `powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w infra/sensor-forwarder/install.ps1)"` → 다시 check.
   - **P5 브로커 8883**: 서버 방화벽이 허용 대역(기본 14.50.47.0/24) 밖의 8883 을 버린다(`docs/problem/LR-01`).
     사람에게 이 망의 공인 IP 를 확인해 서버 담당에게 허용 대역 추가를 요청하게 한다. 테더링은 대역 밖이라 시험이 되지 않는다.
     해결이 안 되면 **노트북 기록만 측정**(이후 server 단계 `skip`, G7·G8·M1–M3 SKIP)할지 사람이 정한다.
   - **P9 시계 차이**: 사람에게 관리자 PowerShell 에서 `w32tm /resync` 를 요청하고 다시 check.
   - **P6 핫스팟**: `make -C Iot hotspot` 다시, 그래도 Off 면 Windows 설정에서 켜 달라고 요청.
   - 그 밖의 FAIL 은 `fix` 를 그대로 보여 주고 요청한다.
6. 창·센서: `next` 의 `human` 을 요청(창 열기·고사실 선택·센서 전원) → 1분 뒤 `lab_run.py check`(sensors).
7. 서버: 사람에게 웹에서 교시 시작·센서 연결 확인을 요청하고, `next` 가 준 서버 로그 명령 결과를 받아
   스크래치 폴더에 저장 → `lab_run.py server <파일>`.

## 3. 진행 규칙 (측정 중·종료)

1. 항상 `lab_run.py next` 의 JSON 을 따른다. `before`·`run` 은 직접 실행, `human`·`human_first` 는 그대로 요청하고 답을 기다린다.
   사람이 해야 하는 일을 AI가 했다고 가정하지 않는다.
2. 결과에 `fail` 이 있으면 단계가 멈춘 것이다. `detail`·`fix` 를 보여 주고 고친 뒤 다시 check 한다.
   FAIL 을 안고 넘어가는 `check --accept <ID> --reason` 과 `skip <단계> --reason` 은 사람이 그렇게 하자고 말한 경우에만 쓰고, 이유는 사람의 말로 적는다.
3. 구간: 사람이 "준비됨" 이라고 하면 `seg start` → Monitor 로 `lab_run.py watch --every 600` 을 띄워 한 줄씩 본다.
   FAIL 줄이 나오면 바로 알리고 계속할지 `seg abort --reason` 후 다시 할지 묻는다.
   `next` 가 `seg end` 를 가리키면 끝내도 되는지 확인하고 실행한 뒤 Monitor 를 멈추고, 다음 구간 배치를 요청한다.
4. 종료: `next` 의 close 안내대로 창 닫기·기록 외장 복사를 요청 → `check` → 측정 전체를 덮는 서버 로그를 받아 `server <파일>`
   → `make -C Iot hotspot OFF=1` → `lab_run.py finish`.
5. 단계가 바뀔 때마다 한두 줄로 보고한다: 시각 · 단계 · exit · FAIL/WARN ID · gateway_id/seq.
6. `done` 이 되면 `report.md`·`result.md` 를 읽고 구간별 판정, 무효 원인, SKIP(확인 못 한 것), 성능 값 요약을 보고한다.
   정확도 합격·불합격은 말하지 않는다(기준 미정). 재측정 여부는 사람에게 묻는다.

금지: 접속 코드·토큰·브로커 비밀번호·감독관 이름·BLE 토큰 원문 출력, 측정 폴더·관측 기록을 git 에 추가,
결과를 추측으로 채우기, 저장된 git 자격 증명으로 GitLab API 호출.
