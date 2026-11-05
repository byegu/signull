# Iot — AI 안경 위치 탐지 센서 (펌웨어 · 수집 도구 · 문서)

> 이 폴더는 실험실 저장소에서 `make export-iot` 로 내보낸 것이다. 원본에서 고친 뒤 다시 내보내면 아래 "관리하는 경로"가 원본과 같아진다.
> 여기서 직접 고친 내용은 다음 내보내기 때 덮인다 → 고칠 것은 원본 담당자에게 알리거나 원본에 반영한다.

모서리에 둔 센서들이 연구실 소유 AI 안경의 BLE·Wi-Fi 신호 세기를 재고, 노트북이 그 값으로 위치를 추정한다.
안경 모델을 분류하지 않는다. 사람·학생 기기를 식별하거나 추적하지 않는다(규칙: `AGENTS.md`).

## 구조

| 경로 | 내용 |
|---|---|
| `firmware/` | ESP-IDF v5.5 프로젝트. `node_ble`(XIAO ESP32-C3 BLE 센서, Wi-Fi UDP 업링크 / 기준 비컨), `node_wifi`(ESP32-C5 Wi-Fi 엿듣기 센서, BLE 업링크), `node_gw`(ESP32-C5 BLE 게이트웨이), `node_combo`(C5 시분할 실험용), `components/aiglass_common`(명령·토큰·SYNC·보드 태그). 명령 프로토콜·검증 상태: `firmware/README.md` |
| `tools/aiglass/` | `make` 가 부르는 파이썬 도구(표준 라이브러리만). 실시간 수신 화면, 보드 세팅, 분석 |
| `tools/win/`, `tools/setup_idf.sh` | Windows 핫스팟 스크립트, ESP-IDF 설치 |
| `tests/` | `make test` 단위·통합 테스트 |
| `.claude/skills/ai-glasses-research-lab/` | 연구실 작업 스킬(실험 설계·분석·보고 규칙). `Iot/` 에서 Claude Code 를 열면 쓰인다 |
| `docs/experiments/<EXP>/` | 실험 계획서(README), **설정(config.json)**, 수집 기록부 |
| `docs/templates/` | 실험 계획·설정·수집 기록·출처·장비 기록·보고서 **양식** |
| `docs/devices/` | 장비 기록(`collectors/` 센서, `targets/` 기준 송신원), 보드 대장 `boards.csv` |
| `docs/knowledge/` | 지식 노트: 연구 범위(`research_scope.md` — **실험 전에 먼저**), 신호 기초, 지표, 데이터 처리, 업링크 유실 등 |
| `docs/data_format.md` | 데이터 **양식**(observations.csv·trials.csv 컬럼, 실시간 기록 JSONL). `data/README.md` 와 같음 |
| `docs/planning/`, `docs/detail/`, `docs/README.md` | 설계 문서(목차는 `docs/README.md`). 실험실 당일 순서표 `planning/lab_day_setup.md` |
| `docs/decisions.md`, `docs/lab_overview.md` | 결정 기록(G-xx), 실험실 원본 소개 |
| `data/raw/<EXP>/PROVENANCE.md` | 원본 출처·해시 기록. 실측 원본(jsonl·csv)은 각자 로컬(git 제외), 합성 예시 `EXP-0000-example` 만 포함 |
| `results/`, `reports/` | 결과(latest)·보고서. `runs/` 는 각자 로컬. 제3자 기기 토큰이 든 결과는 넣지 않는다 |

## 실험실 처음부터 세우기 (새 노트북)

1. **WSL2 Ubuntu** 에 이 저장소를 받는다. Python 3.10 이상, `make`, `gcc`(펌웨어 C 테스트용)
2. `cd Iot && make check` — 폴더·파이썬 확인, 아래쪽 "보드·수집 도구"에 무엇이 빠졌는지 나온다
3. `make test` — 분석 도구 확인(합성 예시 데이터를 자동으로 만든다). `make all` 이면 예시 실험의 지표·그래프·보고서까지
4. **ESP-IDF**: `make setup-idf` (없으면 v5.5.6 을 `~/esp/esp-idf` 에 설치, apt 패키지가 부족하면 sudo 명령을 안내) → `make fw-build`
5. **Windows 쪽** (보드·무선 수집을 할 노트북만)
   - usbipd-win: `winget install usbipd` (관리자). 보드마다 처음 한 번 `usbipd bind --busid <id>` — `make usb-attach` 가 안내
   - Python(py 런처): python.org 설치 — `make net-relay`(핫스팟 → WSL 중계)가 Windows Python 으로 돈다
   - 모바일 핫스팟: 설정에서 이름·비밀번호, **2.4 GHz**. 켜기는 `make hotspot`
   - WSL2 네트워크 mirrored 모드(`%USERPROFILE%\.wslconfig` 에 `[wsl2]` `networkingMode=mirrored`) — 실험실 노트북 설정
6. **실험 키**: 처음 쓸 때 `~/.config/aiglass/keys/<EXP>.key` 가 생긴다. 같은 실험을 다른 노트북과 이어 하면 키 파일을 직접 옮긴다(git 금지 — 토큰이 키에 묶인다)
7. **보드**: `make board-setup … ROLE=c3|c5|gw|beacon` 한 대씩(아래 표), ID 스티커
8. **실험**: `make new EXP=EXP-0xx-이름` → `docs/experiments/` 의 계획서·config 를 채우고 `make validate` → 당일 순서 `docs/planning/lab_day_setup.md`
9. **커밋 전**: `make privacy-check` — 결과·문서에 설정에 없는 기기 토큰(제3자)이 있으면 목록이 나온다. 걸린 파일은 커밋하지 않는다

## 자주 쓰는 명령

| 하는 일 | 명령 |
|---|---|
| 보드를 WSL 에 붙이기 | `make usb-attach` |
| 보드 한 대 세팅(굽기 → ID → 키 → C3 Wi-Fi) | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=c3 SSID=<핫스팟> HOST=192.168.137.1` (ROLE=c5·gw·beacon 은 SSID·HOST 없이) |
| 보드 확인(펌웨어·보드 태그·ID·대장) | `make board-id PORT=/dev/ttyACM0` |
| 핫스팟 켜기·상태 | `make hotspot` (`OFF=1` 끄기) |
| C3 업링크 중계(Windows → WSL) | `make net-relay UDP=1` (Windows 창에서 계속) |
| 실시간 화면·녹화 | `make live EXP=<실험> PORT=udp:17777` (C5 게이트웨이 같이: `PORT=/dev/ttyACM0,udp:17777 ID=-,- CH=<채널>`) → 브라우저 http://127.0.0.1:8765/ |
| 수신 품질 | `make net-check EXP=<실험> FILE=data/raw/<실험>/live/<기록>.jsonl` |
| 시각 맞춤 확인 | `make sync-check EXP=<실험> FILE=…` |
| 위치 추정 | `make locate EXP=<실험> PHASE=<단계> FILE="…"` |
| 새 실험 | `make new EXP=EXP-0xx-이름` → `docs/experiments/` 아래 생성 |
| 커밋 전 개인정보 점검 | `make privacy-check` |
| 전체 목록 | `make help` |

실험실 당일 순서: `docs/planning/lab_day_setup.md`.

## 경로 규칙

- 도구는 `docs/experiments` 가 있으면 문서를 `docs/` 아래에서 찾는다. 설정 안의 경로는 원본 표기(`devices/collectors/…`, `experiments/…`)를 그대로 쓰고, 도구가 `docs/devices/…` 로 옮겨 읽는다.
- 문서 안의 `knowledge/…`·`templates/…`·`devices/…`·`experiments/…` 는 여기서 `docs/` 아래에 있다.

## 관리하는 경로 (`make export-iot` 가 원본과 같게 맞춤)

`firmware/`(빌드 폴더 제외), `tools/`, `tests/`, `.claude/skills/`, `Makefile`, `docs/` 의 experiments·templates·devices·knowledge·planning·detail·README·AGENTS·decisions·data_format·lab_overview, 이 `README.md`, `AGENTS.md`, `.gitignore`.
`data/`(PROVENANCE·합성 예시·폴더 규칙), `results/`·`reports/` 는 덧붙이기만 한다(여기서 만든 파일은 지우지 않음).
실측 원본, `results/*/runs/`, 실험 키, 제3자 기기 토큰이 든 파일은 내보내지 않는다.

## git

팀 규칙(`../docs/git-convention.md`)을 따른다: `feature/S15P31B104-<번호>-<이름>` 브랜치, 커밋 메시지 끝에 Jira 키.
