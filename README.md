<div align="center">

<img src="readme_asset/signull-logo.png" alt="Signull" width="340">

### AI 기반 부정행위 탐지 시스템

시험장의 AI 안경이 내보내는 무선 신호를 센서로 잡아<br>
확인이 필요한 자리를 감독관에게 알려 줍니다.

<sub>SSAFY 15기 자율 프로젝트 · B104 안경잡이 · 2026.10 – 2026.11</sub>

</div>

<br>

## 소개 영상

![Signull 영상 포트폴리오](docs/media/signull%20%EC%98%81%EC%83%81%20%ED%8F%AC%ED%8A%B8%ED%8F%B4%EB%A6%AC%EC%98%A4.mp4)

45초 소개 영상입니다. 영상 속 서비스 화면은 실제 화면에 시연용 데이터를 넣어 찍었습니다.
재생되지 않으면 [영상 파일](docs/media/signull%20%EC%98%81%EC%83%81%20%ED%8F%AC%ED%8A%B8%ED%8F%B4%EB%A6%AC%EC%98%A4.mp4)을 내려받아 봅니다.

## 왜 만들었나

AI 안경은 겉으로 보면 평범한 안경입니다. 하지만 안경테에 달린 카메라로 시험지를 찍고, 그 이미지를 스마트폰으로 보내 AI로 분석할 수 있습니다.

지금의 시험 감독 방식으로는 여기에 대응하기 어렵습니다.

- 감독관이 눈으로 봐서는 일반 안경과 AI 안경을 구분하기 어렵습니다.
- 의심스러운 상황이 생겨도 어느 자리부터 확인해야 할지 알기 어렵습니다.
- 시험 도중에 알아채더라도 그 자리에서 바로 대응하기 어렵습니다.

Signull은 눈으로 구분하기 어려운 안경을 신호로 찾습니다. AI 안경은 스마트폰과 연결하려고 블루투스 신호를 내보냅니다. 고사실에 둔 센서가 이 신호를 모으고, 서버가 안경 신호인지 판별한 뒤 어느 자리에서 나온 신호인지 추정해 감독관 화면에 알립니다.

> Signull은 부정행위를 확정하지 않습니다. 화면에 표시되는 자리는 추정이고, 확인과 판단은 현장의 감독관이 합니다.
> 기기 주소(MAC)는 저장하지 않고, 센서 안에서 비식별 토큰으로 바꿉니다.

## 주요 기능

시험 전에는 고사실을 준비하고, 시험 중에는 알림에 대응하고, 시험이 끝나면 기록을 검토합니다.

### 시험 전 · 고사실 준비

휴대전화로 교실을 한 바퀴 찍어 올리면, 영상 속 책상과 센서 표식을 찾아 좌석 배치도를 만듭니다. 실제 배치와 다른 곳은 화면에서 옮기거나 지워서 고칩니다.

<div align="center">
  <img src="readme_asset/exam-before.png" alt="교실 촬영, 책상 추적, 좌석 배치도" width="100%"><br>
  <sub>교실 촬영 → 책상 추적 → 좌석 배치도</sub>
</div>

### 시험 중 · 의심 위치 알림

의심 신호가 잡히면 먼저 알림이 뜨고, 자리가 추정되면 배치도에 표시됩니다. 본부는 전체 고사실 가운데 어디에 알림이 들어왔는지 보고 담당 감독관에게 전달합니다. 감독관은 표시된 자리를 직접 확인한 뒤 결과를 화면에 남깁니다.

<div align="center">
  <img src="readme_asset/exam-during.png" alt="본부 화면과 감독관 화면" width="100%"><br>
  <sub>본부 화면(왼쪽)과 감독관이 현장 확인 결과를 남기는 화면(오른쪽)</sub>
</div>

### 시험 후 · 기록 확인

탐지 시각과 좌석, 감독관이 남긴 확인 결과를 고사실별로 모아 두고, 시험이 끝난 뒤 리포트에서 다시 확인합니다.

<div align="center">
  <img src="readme_asset/exam-after.png" alt="고사실별 정리와 리포트" width="100%"><br>
  <sub>고사실별 정리(왼쪽)와 리포트(오른쪽)</sub>
</div>

화면별 사용 순서는 [시험장 본부 사용법](docs/guide/hq.md)에 적어 두었습니다.

## 핵심 기술

고사실을 모델링하고, 안경 신호를 구분한 뒤, 그 신호가 나온 자리를 추정합니다.

### 1. 공간 모델링

고사실을 화면에 옮기는 단계입니다. 영상에서 SAM 3가 책상을 찾아, 카메라가 움직여도 같은 책상을 계속 따라갑니다. 센서는 작아서 영상에서 바로 찾기 어렵기 때문에 AprilTag 표식을 붙여 위치를 읽습니다. 교실 공간은 MapAnything으로 3D로 복원합니다.

전문 장비는 필요 없고, 휴대전화로 찍은 영상 하나면 2D 배치도와 3D 화면이 만들어집니다.

<div align="center">
  <img src="readme_asset/room-model.png" alt="영상으로 복원한 교실과 3D 화면" width="100%"><br>
  <sub>영상으로 복원한 교실과 책상(왼쪽), 의심 자리가 표시된 3D 화면(오른쪽)</sub>
</div>

### 2. AI 안경 판별

고사실에는 블루투스 신호를 내는 기기가 여럿 있습니다. 그 가운데 AI 안경의 신호를 가려내려고 세 가지 방식을 같은 데이터로 비교했고, LightGBM을 골랐습니다.

| 방식 | 판별 방법 | 탐지한 세션 | 오경보 |
|---|---|:---:|:---:|
| 시그니처 매칭 | 기기 식별 정보를 목록과 대조 | 0 / 5 | 0건 |
| GRU · TCN | 시간에 따른 신호 패턴을 학습 | 2 / 5 · 1 / 5 | 각 1건 |
| **LightGBM** | 신호 특징을 보고 결정 트리 여러 개의 판단을 종합 | **5 / 5** | 0건 |

<sub>학습에 쓰지 않은 세션 5개(0.75시간)에서, 오경보를 시간당 1건 이하로 맞춘 조건의 비교입니다. 시그니처 매칭은 기기 이름을 뺀 규칙 기준입니다. ([비교 결과 전문](ai/ble-detect/docs/RESULTS.md))</sub>

시그니처 매칭은 목록에 없는 기종에 대응하기 어려웠고, GRU와 TCN은 프로젝트 기간 안에 충분히 학습시킬 시간과 자원이 모자랐습니다.

### 3. 좌석 추정

처음에는 센서마다 받은 신호의 세기로 안경까지의 거리를 계산했습니다. 그런데 벽과 책상, 사람의 영향으로 같은 자리에서도 신호가 달라져 오차가 컸습니다.

그래서 자리마다 여러 센서에 잡히는 신호 패턴을 미리 기록해 '자리별 신호 지도'를 만들고, 새 신호를 이 지도와 비교합니다. HMM 필터가 직전 추정까지 함께 반영하기 때문에, 신호가 잠깐 흔들려도 추정한 자리가 쉽게 바뀌지 않습니다. 신호가 들어올 때마다 자리별 가능성을 다시 계산해서 가장 유력한 자리를 알림에 표시합니다.

신호 수집부터 알림까지 단계별 동작은 [동작 원리](docs/how-it-works.md)에 자세히 적었습니다.

## 실험 결과

| 약 3초 | 5 / 5 | 약 80% |
|:---:|:---:|:---:|
| **첫 알림까지 걸린 시간** | **AI 안경 탐지** | **좌석 추정 정확도** |
| 신호가 서버에 들어온 뒤 첫 알림까지의 중앙값.<br>연구실에서 수집한 신호를 실제 속도로 40회 재생 | 학습에 쓰지 않은 세션 5개에서 모두 탐지.<br>이 비교에서 오경보는 없었음 | 신호를 감지한 뒤 15초 안에 맞는 좌석을 찾은 비율.<br>센서 4개, 좌석 4개 |

지금까지는 연구실에서 AI 안경 한 종류, 한 대로 검증했습니다. 센서에서 서버까지 신호가 전달되는 시간은 재지 않았습니다. 더 다양한 기기의 데이터를 모으고, 실제 시험장에 가까운 환경에서 탐지 성능과 오탐률을 확인하는 일이 남아 있습니다.

<sub>근거: [첫 알림 시간](ai/ble-detect/docs/ONE_SESSION.md)(R16) · [모델 비교](ai/ble-detect/docs/RESULTS.md) · [좌석 추정 평가](docs/glasses-pipeline/07-one-session-calibration.md)</sub>

## 시스템 아키텍처

![Signull 시스템 아키텍처](docs/architecture/system-architecture-light.png)

센서가 수집한 신호는 교실 노트북을 거쳐 서버로 전달됩니다. 서버가 안경 신호를 판별하고 좌석을 추정하면, 결과가 본부와 감독관 화면에 표시됩니다.

| 구성 | 위치 | 하는 일 |
|---|---|---|
| 센서 펌웨어 | [`Iot/firmware/`](Iot/firmware/README.md) | ESP32-C3가 BLE 광고를 듣기만 하고(수동 스캔), Wi-Fi UDP로 교실 노트북에 보냅니다. |
| 현장 게이트웨이 | [`infra/sensor-forwarder/`](infra/sensor-forwarder/README.md) | 감독관 노트북에서 도는 "Signull 센서 연결" 프로그램입니다. 받은 줄을 로컬 파일에 먼저 쓰고, 1초씩 묶어 MQTT로 발행합니다. |
| MQTT 브로커 | [`infra/mosquitto/`](docs/sensor-mqtt-contract.md) | 밖으로는 TLS 8883만 엽니다. 게이트웨이는 자기 토픽에만 쓸 수 있고, 계정은 서비스 서버가 발급합니다. |
| sensor-bridge | [`infra/sensor-bridge/`](infra/sensor-bridge/README.md) | 브로커를 구독해 원본 관측을 서비스 서버에 저장합니다. |
| glasses-analyzer | [`ai/glasses-pipeline/`](docs/glasses-pipeline/00-decisions.md) | 브로커를 따로 구독해 안경 판별과 좌석 추정을 하고, 사건을 서비스 서버로 보냅니다. |
| service-api | [`backend/`](docs/backend-bootstrap.md) | 인증, 시험·고사실·센서·사건·리포트 API, 화면으로 가는 실시간 전달(SSE)을 맡습니다. |
| 웹 | [`frontend/`](frontend/README.md) | 감독관의 고사실 준비·실시간 탐지 화면, 본부의 대시보드와 리포트입니다. |
| layout-api | [`ai/layout-api/`](ai/layout-api/README.md) | 고사실 영상에서 책상 배치를 계산합니다. GPU가 필요해 팀원 PC에서 실행하고, nginx가 Tailscale로 연결합니다. |

그림을 볼 때 알아 둘 점입니다.

- nginx는 Docker 컨테이너가 아니라 EC2 호스트에서 돕니다. API는 `127.0.0.1` 포트로만 열려 있어 nginx를 거쳐야 닿습니다.
- 점선으로 묶인 ESP32-C5 → `node_gw` → USB 경로는 실험실 수집 도구만 씁니다. 운영 분석기는 BLE 관측만 판정에 씁니다.
- Mosquitto, sensor-bridge, glasses-analyzer는 Compose profile로 켜고 끕니다. 배포 스크립트가 개발 서버에서는 필요한 파일과 값이 있을 때만 켜고, 운영 서버의 브로커는 기본으로 꺼 둡니다.

HTML로 만든 구성도는 [`docs/architecture/system-architecture.html`](docs/architecture/system-architecture.html)에 있습니다.

## 기술 스택

| 영역 | 기술 |
|---|---|
| 센서 | ESP32-C3 · ESP-IDF |
| 현장 게이트웨이 | Python · MQTT 5 (TLS, QoS 1) |
| 백엔드 | Java 21 · Spring Boot 3.5 · PostgreSQL 16 · Flyway |
| 안경 판별 · 좌석 추정 | Python 3.10 · LightGBM · HMM 필터 |
| 공간 모델링 | FastAPI · SAM 3 · MapAnything · AprilTag |
| 프런트엔드 | React 19 · TypeScript · Vite · Three.js |
| 인프라 | AWS EC2 · Docker Compose · nginx · Mosquitto 2 · GitLab CI/CD |

## 저장소 구조

| 경로 | 내용 |
|---|---|
| `backend/` | service-api. Flyway 마이그레이션(`src/main/resources/db/migration/`)이 스키마 원본입니다. |
| `frontend/` | 감독관·본부 웹 화면과 목업 API |
| `infra/` | 로컬·서버 Compose, nginx, Mosquitto, sensor-bridge, sensor-forwarder, 분석기 이미지, 배포 스크립트 |
| `ai/glasses-pipeline/` | 운영 안경 탐지 분석기(`python -m glasspipe`) |
| `ai/ble-detect/` | 탐지 모델 비교 실험(규칙 · LightGBM · GRU · TCN) |
| `ai/layout-api/` | 고사실 영상·사진·표식 분석 서버 |
| `Iot/` | ESP32 펌웨어, 실험실 수집·분석 도구, 실험 문서 |
| `docs/` | API·데이터 계약, 인프라, 탐지 파이프라인, 아키텍처, DB 문서 |

## 실행과 사용법

- [개발자 사용법](docs/guide/developer.md): 센서와 현장 게이트웨이 실행, 기록 재생, 로컬 실행, 테스트, 배포와 로그
- [시험장 본부 사용법](docs/guide/hq.md): 기관 로그인부터 시험 진행, 실시간 탐지, 리포트까지

## 팀

B104 안경잡이

| 김태은 | 강병구 | 김민석 | 양해미 | 이가영 | 장민식 |
|:---:|:---:|:---:|:---:|:---:|:---:|
| 팀장 · FE | BE · DB | IoT · AI/Data | BE · Infra | FE · AI/Data | PM · AI/Data |

## 문서

발표 자료는 [`docs/presentation/`](docs/presentation/)에 있습니다. HTML 파일을 내려받아 브라우저로 엽니다.

<details>
<summary>작업 안내와 인프라</summary>

- [`AGENTS.md`](AGENTS.md): 개발 작업을 시작할 때 읽는 안내
- [프로젝트 개요](docs/project-overview.md): 요구사항 명세서 요약(배경·목표·범위)
- [개발 흐름](docs/development-workflow.md): Jira·계약·검증 체크리스트
- [Git 컨벤션](docs/git-convention.md): 브랜치·커밋·MR 규칙
- [인프라 구성](docs/infra-setup.md): CI/CD, 서버 1회 설정, 트러블슈팅
- [백엔드 실행](docs/backend-bootstrap.md) · [백엔드 CI](docs/backend-ci.md)
- [DB 모델](docs/db/erd.md)

</details>

<details>
<summary>센서와 탐지</summary>

- [동작 원리](docs/how-it-works.md): 신호 수집부터 알림까지 단계별 설명
- [센서 MQTT 계약](docs/sensor-mqtt-contract.md): 게이트웨이 → sensor-bridge → 서비스 서버 v1 계약
- [센서 메시지 수신 API](docs/sensor-ingest-api.md) · [센서 상태 보고](docs/sensor-heartbeat-api.md) · [게이트웨이 브로커 계정 발급](docs/sensor-gateway-credential-api.md)
- [실측 로그 재생](docs/sensor-replay.md): 저장된 JSONL을 서버로 다시 넣고 추적
- [안경 탐지·자리 안내 파이프라인](docs/glasses-detection-pipeline.md) · [분석기 설계·결정·검증](docs/glasses-pipeline/00-decisions.md)
- [고사실 영상 분석 배경](docs/layout-analysis-background.md)
- [실험실 실측 점검표](docs/lab-run-checklist.md) · [실측 계획](docs/lab-run-plan.md) · [실측에서 만난 문제](docs/problem/README.md)

</details>

<details>
<summary>API</summary>

- [기관 인증](docs/organization-auth.md): 기관 로그인, JWT, 역할별 범위
- [감독관 초대·등록](docs/exam-proctor-onboarding.md): 초대 코드, 개인 코드, 승인
- [시험·고사실](docs/exam-room-api.md) · [담당자·배정](docs/operator-api.md)
- [센서](docs/sensor-api.md): 조회, 설치 위치, 장비 사양
- [세션](docs/session-api.md) · [준비 완료 요청](docs/session-preparation-api.md) · [허용 기기](docs/baseline-signal-api.md)
- [사건 API 계약](docs/event-api-contract.md) · [실시간 전달(SSE)](docs/event-stream-sse.md) · [확인·메모](docs/event-action-api.md)
- [교시 시작·종료 요청](docs/period-control-api.md)
- [종료 보고서](docs/report-api.md): 생성, 개정, 목록, 상세
- [백엔드 요구사항 대조](docs/backend-requirements-audit.md)

</details>
