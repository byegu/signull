# 실험실 실측 계획과 AI 진행 파이프라인 (S15P31B104-213)

실험실에서 실전 경로(노트북 창 프로그램 → 서비스 API·MQTT 브로커 → 안경 분석기)로 측정하는 날의 계획입니다.
AI는 [`lab_run.py`](../infra/sensor-forwarder/lab_run.py)가 알려 주는 "다음 할 일"을 따라 점검·구간 기록·결과 정리를 처리하고,
사람은 **몸으로 하는 일**(센서·안경 배치, 창 열고 닫기, 웹 화면 확인)과 **결정**(FAIL 수용·건너뛰기·재측정)만 합니다.
점검 항목의 뜻과 기준은 [당일 체크리스트](lab-run-checklist.md)에 있습니다.

> **확정 아님**: 아래 구간 순서·시간·자리는 초안입니다([`lab-run-plan.csv`](lab-run-plan.csv)). 측정 전에 사람이 확정해
> CSV 를 고치면 파이프라인이 그대로 따릅니다. 탐지·자리 정확도의 **성공 기준은 정하지 않습니다**(G-28 등 미결정).
> 이번 측정의 목적은 ① 실전 경로가 끝까지 도는지 ② 구간별로 쓸 수 있는 데이터가 쌓였는지 ③ 성능 값(판정 없음)을 얻는 것입니다.

## 1. 측정 전 막힘 (2026-11-17 노트북 점검 결과)

`lab_run.py check`(preflight)를 실제로 돌린 결과입니다. 셋 다 풀려야 서버 경로까지 측정됩니다.

| ID | 상태 | 해결 | 담당 |
|---|---|---|---|
| P5 | **브로커 8883 시간 초과**(443·8443 은 열림) — 서버 방화벽이 14.50.47.0/24 밖을 DROP([LR-01](problem/LR-01-broker-firewall.md)) | 실험실 공인 IP 를 허용 대역에 추가(테더링은 대역 밖) | 사람 → 서버 담당 |
| P1 | 노트북 설치본이 구버전(운영 로그 없음) | `powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w infra/sensor-forwarder/install.ps1)"` | AI 실행 가능 |
| P6 | 핫스팟 꺼짐 | `make -C Iot hotspot`(당일 현장에서) | AI 실행 가능 |
| 0-1 | 운영 로그 MR 이 develop 에 없음 → 서버 분석기에 `event_sent`·`gateway_summary` 없음 | MR 생성·리뷰·병합·dev 배포 | 사람 |
| D-01 | 연구실 맵 `lab-grid4-20261113` 의 room_id·seatId 가 실제 고사실과 안 맞아 자리가 `UNAVAILABLE` 로 나올 수 있음 | 맵을 고사실·seatId 로 옮긴 맵을 서버에 두거나, 이번엔 M2(자리) 값을 참고만 | 사람 결정 |

그 밖의 측정 전 문제와 서버 담당 요청 목록은 [`docs/problem/`](problem/README.md)에 있습니다.
8883 이 끝내 막히면 **노트북 기록만으로 측정**(서버 단계 `skip`, G7·G8·M1–M3 SKIP)할지 사람이 정합니다.
노트북 기록(records)은 그대로 쌓이므로 나중에 재생으로 분석기에 넣을 수 있습니다.

## 2. 구간 초안 (약 65분 + 전환 2분씩)

| 구간 | 분 | 안경 | 자리 | 목적 |
|---|---|---|---|---|
| 1 | 10 | off | – | 대조: 안경 없음(오경보 후보·주변 X01 확인) |
| 2–5 | 10씩 | on | P1–P4 | 자리마다 착용, 폰 연결 끊어 광고 중 — 탐지·자리 값 |
| 6 | 10 | phone | P2 | 폰 연결(광고 멈춤 기대) — 연결 시 경보·추정 동작 |
| 7 | 5 | off | – | 마무리 대조 |

- 자리 ID 는 연구실 맵의 P1–P4 입니다. 센서 4대(OBS-B01·B02·B04·B05) 위치는 맵을 만들 때와 같게 둡니다.
- 구간 시각은 사람이 적지 않습니다. AI가 `seg start`/`seg end` 를 부른 순간이 구간표가 됩니다.

## 3. 하루 흐름

```
init ─► preflight ─► sensors ─► server ─► measure(구간 반복) ─► close ─► result ─► done
         P1–P8        L1–L10     S1–S9     seg start → watch(10분) → seg end   L1 닫힘   G0–G8·M1–M3
                      R1·R2·R4   (서버 로그)  구간 끝마다 R3(안경 기대)·L 점검      전체 서버 로그
```

| 단계 | 사람 | AI(명령) | 넘어가는 조건 |
|---|---|---|---|
| init | 계획 CSV 확정 | `lab_run.py init [--plan …]` | 측정 폴더 생성 |
| preflight | 전원·절전 끄기, 센서 배치 | `make -C Iot hotspot` → `lab_run.py check` | FAIL 없음 |
| sensors | 창 열기·고사실 선택·센서 켜기 | 1분 뒤 `lab_run.py check` | FAIL 없음 |
| server | 웹에서 교시 시작, 서버 로그 붙여 넣기 | 받은 내용 저장 → `lab_run.py server <파일>` | S FAIL 없음 |
| measure | 구간마다 안경 배치 후 "준비됨" | `seg start` → 10분마다 `watch` → 계획 시간 지나면 사람 확인 후 `seg end` | 계획 구간 모두 끝 |
| close | 창 닫기, 기록 외장 복사, 전체 서버 로그 | `lab_run.py check` → `server <파일>` → `make -C Iot hotspot OFF=1` | L1 "창이 닫힘" |
| result | – | `lab_run.py finish` | report.md·result.md 생성 |

## 4. AI 진행 규칙

AI는 Claude Code 에서 `/lab-run` 으로 시작합니다([`.claude/commands/lab-run.md`](../.claude/commands/lab-run.md)).

1. 항상 `lab_run.py next` 의 JSON 을 따릅니다. `run` 은 AI가 실행, `human` 은 사람에게 그대로 요청하고 답을 기다립니다.
2. `check`·`seg end` 결과에 FAIL 이 있으면 단계가 멈춥니다. AI는 `fix` 를 사람에게 보여 주고, 고친 뒤 다시 `check` 합니다.
   FAIL 을 안고 넘어가는 것은 **사람이 정한 경우에만** `check --accept <ID> --reason "…"` 또는 `skip <단계> --reason "…"` 으로 남깁니다.
3. 측정 중 이상(센서 끊김, 안경 기대와 다른 R3)은 바로 사람에게 알리고, 그 구간을 계속할지 `seg abort --reason` 후 다시 할지 묻습니다.
   중단한 구간은 같은 ID 로 다시 시작할 수 있고 보고서에 시도 기록이 남습니다.
4. 서버 로그는 SSH 가 없으면 사람에게 받습니다. 서버에 SSH 가 되면 `LAB_SSH=<호스트>` 로 AI가 직접 받습니다(`server --ssh`).
5. 비밀값·토큰·이름을 출력하지 않습니다. 측정 폴더(%APPDATA%\Signull\lab\<날짜>)와 관측 기록은 git·메신저에 올리지 않습니다.
6. 끝나면 `report.md`(계획 대비 실제·단계별 점검·사람 결정·확인 못 한 것)와 `result.md`(구간 판정·성능 값)를 요약해 보고하고,
   재측정 여부는 사람이 정합니다.

## 5. 산출물 (측정 폴더)

| 파일 | 내용 |
|---|---|
| `state.json` | 단계·계획·끝난 구간·중단·수용·건너뜀 |
| `journal.jsonl` | 모든 점검(시각·단계·exit·FAIL/WARN/SKIP·맞춰 보기 facts) |
| `plan.csv`, `segments.csv` | 계획 / 실제 구간표(`lab_check.py result` 입력 형식) |
| `server-HHMMSS.log` | 받은 서버 로그(마지막 것을 결과에 씀 — 측정 전체를 덮어야 함) |
| `sensor-agent.log` | 노트북 운영 로그 사본 |
| `result.md`, `report.md` | 결과 체크리스트(G0–G8, M1–M3) / 하루 보고서 |

관측 기록 원본(`records/*.jsonl`)은 옮기지 않고 파일 이름만 남깁니다.

## 6. 측정 뒤 사람 결정

- 무효·확인 필요 구간 재측정 여부.
- 성능 값으로 정확도 결론을 낼지, 성공 기준(G-28 등)을 먼저 정할지.
- 8883 차단·D-01 맵 문제의 처리(서버 담당·맵 담당).
