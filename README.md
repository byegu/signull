# Signull — 스마트 글래스 무선 신호 탐지 시스템

SSAFY 15기 자율 프로젝트(IoT) · 팀 B104 **안경잡이**

시험 중 AI 스마트 글래스가 내보내는 무선 신호를 고사실 센서가 잡아, 어느 좌석 근처인지 추정하고 감독관·본부 화면에 바로 알립니다.

## 1. 프로젝트 소개

| 구분 | 내용 |
|---|---|
| 문제 | AI 안경은 일반 안경과 겉모습이 비슷해 감독관이 육안으로 식별하기 어렵습니다. 의심이 들어도 어느 좌석인지 특정하기 어렵고, 시험 중 본부와 감독관이 실시간으로 대응하기도 어렵습니다. |
| 해결 | ① 고사실 센서가 무선 신호(BLE 광고)를 수신하고 서버가 안경 신호를 가려냅니다. ② 고사실을 디지털 트윈(2D 평면도·3D 점군)으로 등록해 두고 신호 세기로 좌석 후보를 추정합니다. ③ 시험 중 사건을 SSE로 본부·감독관 화면에 실시간 전달합니다. |
| 원칙 | 기기 주소(MAC)를 저장하지 않고 센서 안에서 비식별 토큰으로 바꿉니다. 무선 신호만으로 안경 모델·부정행위·정확한 좌석을 확정하지 않으며, 화면의 위치는 **추정**이고 최종 확인은 감독관이 현장에서 합니다. |

배경·목표·범위는 [`docs/project-overview.md`](docs/project-overview.md)를 봅니다.

## 2. 참여자

| 이름 | 역할 |
|---|---|
| 강병구 | BE, DB |
| 김민석 | IoT, 센서 탐지 |
| 김태은 | 팀장, FE |
| 양해미 | Infra, DB, FE |
| 이가영 | AI(공간 모델링), FE |
| 장민식 | AI, 발표 |

## 3. 시스템 아키텍처

```mermaid
flowchart LR
  subgraph ROOM["고사실 현장"]
    C3["ESP32-C3 · node_ble<br/>BLE 광고 수신"]
    C5["ESP32-C5 · node_wifi<br/>Wi-Fi 관측"]
    NGW["ESP32-C5 · node_gw<br/>BLE 게이트웨이"]
    GW["현장 게이트웨이(노트북, Python)<br/>signull_sensor.pyw · 로컬 JSONL 먼저 기록"]
    C3 -- "UDP 7777 (노트북 핫스팟)" --> GW
    C5 -- "BLE GATT" --> NGW
    NGW -. "USB (실험실 make live 경로)" .-> GW
  end

  subgraph EC2["AWS EC2"]
    NGINX["nginx (호스트)<br/>HTTPS 443 운영 · 8443 개발"]
    subgraph DC["Docker Compose"]
      MQ["Mosquitto 2<br/>TLS 8883 · 게이트웨이별 계정·ACL"]
      BR["sensor-bridge<br/>원본 저장 중계"]
      GA["glasses-analyzer<br/>LightGBM 탐지 · HMM 좌석 추정"]
      API["service-api<br/>Spring Boot 3.5 · Java 21"]
      DB[("PostgreSQL 16<br/>Flyway")]
    end
  end

  GPU["layout-api (GPU PC)<br/>SAM 3 · MapAnything"]
  WEB["감독관 웹 · 본부 대시보드<br/>React 19 · Vite · three.js"]

  GW -- "MQTT 5 · QoS 1<br/>signull/{env}/v1/gw/{id}/up · status" --> MQ
  GW -- "HTTPS: 로그인 · 센서 상태 · 브로커 계정 발급" --> NGINX
  MQ -- "1883 내부망" --> BR
  MQ -- "1883 내부망" --> GA
  BR -- "REST: 관측 묶음 저장" --> API
  GA -- "REST: 사건 생성·갱신 / 활성 고사실 조회" --> API
  API --- DB
  NGINX -- "/api/" --> API
  WEB -- "REST · SSE" --> NGINX
  NGINX -- "/layout/ (Tailscale)" --> GPU
```

| 구성 | 위치 | 역할 | 근거 |
|---|---|---|---|
| 센서 펌웨어 | `Iot/firmware/` | `node_ble`(C3, BLE 수동 스캔 → Wi-Fi UDP), `node_wifi`(C5, Wi-Fi 관측 → BLE 업링크), `node_gw`(C5, BLE 중앙 → USB). 센서는 MQTT를 쓰지 않습니다. | [`Iot/firmware/README.md`](Iot/firmware/README.md) |
| 현장 게이트웨이 | `infra/sensor-forwarder/` | 감독관 노트북의 "Signull 센서 연결" 프로그램. 센서 데이터그램을 받아 로컬 JSONL에 먼저 쓰고 1초 묶음으로 MQTT 발행, 센서 상태(heartbeat)는 HTTPS로 보고 | [`infra/sensor-forwarder/README.md`](infra/sensor-forwarder/README.md) |
| MQTT 브로커 | `infra/mosquitto/` | 외부 TLS 8883만 엽니다. 게이트웨이 계정은 자기 토픽에만 쓰기(ACL `%u`). 노트북 계정은 서비스 서버가 dynamic security로 자동 발급 | [`docs/sensor-mqtt-contract.md`](docs/sensor-mqtt-contract.md) |
| sensor-bridge | `infra/sensor-bridge/` | `up`을 구독해 `PUT /internal/v1/sensor-batches`로 넘깁니다(원본 저장). 임시 중계기 | [README](infra/sensor-bridge/README.md) |
| glasses-analyzer | `ai/glasses-pipeline/`, `infra/glasses-analyzer/` | `up`을 따로 구독해 안경 판별·좌석 추정 후 `PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}`로 사건 전달. 진행 중 고사실은 `GET /internal/v1/analysis/active-rooms`를 폴링 | [`docs/glasses-pipeline/`](docs/glasses-pipeline/00-decisions.md) |
| service-api | `backend/` | 인증·시험·고사실·센서·사건·리포트 API, SSE 실시간 전달 | [`docs/backend-bootstrap.md`](docs/backend-bootstrap.md) |
| 웹 | `frontend/` | 감독관 준비·실시간 탐지 화면, 본부 대시보드·리포트 | [`frontend/README.md`](frontend/README.md) |
| layout-api | `ai/layout-api/` | 고사실 영상·사진에서 책상 배치를 계산. EC2에 GPU가 없어 팀원 GPU PC에서 실행하고 nginx가 `/layout/`을 Tailscale로 넘깁니다 | [README](ai/layout-api/README.md), [`docs/infra-setup.md`](docs/infra-setup.md) 10장 |

상세 그림: [`docs/architecture/system-architecture.html`](docs/architecture/system-architecture.html)(밝은/어두운 PNG 포함).

**발표 자료와 저장소의 차이**

- nginx는 Compose 컨테이너가 아니라 EC2 호스트에서 돕니다(`infra/nginx/signull.conf`). API는 `127.0.0.1`의 포트로만 열려 nginx를 거쳐야 닿습니다.
- ESP32-C5 → `node_gw` → USB 경로는 실험실 도구(`Iot`의 `make live`)만 받습니다. 현장 노트북 프로그램 `signull_sensor.pyw`는 UDP 7777(ESP32-C3)만 받습니다.
- 탐지 모델은 BLE 관측으로 학습했습니다(`ai/ble-detect`). Wi-Fi 관측(C5)을 운영 분석기가 판정에 쓰는지는 확인 필요입니다.
- Mosquitto·sensor-bridge·glasses-analyzer는 Compose profile로 켜고 끕니다. `infra/deploy.sh`가 개발 서버에서는 필요한 파일·값이 있을 때만 켜고, 운영 서버 브로커는 기본으로 끕니다.

## 4. 센서 탐지 원리

```
신호 수집 → 서버 전송 → 안경 판별 → 좌석 추정 → 감독관 알림
(ESP32)     (MQTT TLS)   (LightGBM)   (신호 지도 + HMM)   (SSE · 좌석 색)
```

### (1) 신호 수집

- AI 안경은 폰과 연결되기 전 BLE 광고(주변에 자신을 알리는 짧은 신호)를 내보냅니다. 고사실 모서리에 둔 ESP32 센서가 이 신호를 **듣기만** 합니다. 센서가 기기에 먼저 연결하지 않습니다.
- ESP32-C3(`node_ble`)는 BLE 광고를, ESP32-C5(`node_wifi`)는 Wi-Fi 관리 프레임을 관측합니다.
- 센서가 기기 주소를 HMAC 토큰으로 바꿔 보냅니다. 게이트웨이도 금지 키(`mac`·`name`·`ssid` 등)나 MAC 형태 값이 든 줄은 기록·발행하지 않습니다.

### (2) 서버 전송

- 게이트웨이가 받은 줄을 로컬 JSONL에 먼저 쓰고, 1초마다 묶어 MQTT 5 over TLS(8883), QoS 1로 발행합니다.
- 게이트웨이는 PUBACK을 받은 뒤에만 다음 묶음 번호(`seq`)로 넘어가고, 끊기면 같은 묶음부터 다시 보냅니다. 서버는 `(게이트웨이, 파일, 줄)` 키로 중복을 걸러 한 번만 저장합니다.
- 계약: [`docs/sensor-mqtt-contract.md`](docs/sensor-mqtt-contract.md), 수신 API: [`docs/sensor-ingest-api.md`](docs/sensor-ingest-api.md).

### (3) 스마트 안경 판별

- 분석기가 송신원별 신호의 형식·내용·빈도 같은 특징으로 안경과 다른 기기를 구분합니다.
- 팀은 같은 데이터·분할·평가 조건에서 규칙 기반(시그니처 매칭), LightGBM, GRU, TCN을 비교했고, 오경보가 가장 적고 계산이 가벼운 **LightGBM**을 운영 분석기에 넣었습니다.
- 팀 실험 결과: 시험 세션 5개(TEST 분할) 기준으로 LightGBM이 비교한 모든 오경보 예산에서 **5/5 세션을 탐지**했습니다. 탐지까지 걸린 시간 중앙값은 예산에 따라 3~6초였습니다.
- 한계: 안경 1종·1대, 같은 연구실·같은 주간 데이터의 비교입니다. 다른 기기를 안경으로 잘못 짚는 경우가 아직 남아 있고, 운영 번들(`lab-v0`)의 정확도는 확정되지 않았습니다.
- 한 번의 판단으로 알리지 않고, 최근 5번 중 3번 이상 안경으로 판단될 때 경보를 엽니다.
- 근거: [`docs/glasses-detection-pipeline.md`](docs/glasses-detection-pipeline.md), [`ai/ble-detect/docs/RESULTS.md`](ai/ble-detect/docs/RESULTS.md).

### (4) 좌석 추정

- 신호는 가까운 센서일수록 세게 잡힙니다. 실험실 도구(`Iot`의 `make locate`)에서 거리 모델 기반 위치 계산(삼각측량 계열 `pathloss`), 가중 중심, kNN 지문을 비교했고, 같은 데이터로 MLP·GNB·WKNN도 비교했습니다.
- 운영 분석기는 **자리별 신호 지도**(fingerprint map, `fpmap`: 자리마다 센서별 신호 세기 기록)와 새 관측을 비교해 자리별 확률을 갱신하는 **HMM 필터**를 씁니다. 최고 확률이 임계(잠정 0.85)를 넘을 때만 자리를 확정합니다.
- 팀 실험(좌석 4개, 센서 4대, 다른 날 녹화): 신호를 받은 시간이 5·10·20·25초일 때 자리 정확도는 0.69·0.76·0.81·0.84였습니다.

| 상태 | 뜻 |
|---|---|
| `CONFIRMED` | 최고 확률이 임계 이상이고 최근 관측 센서 수가 충분해 자리를 확정 |
| `HOLD` | 신호가 적거나 확률이 임계 미만이라 판단 보류 |
| `PRESUMED_CONNECTED` | 확정 뒤 신호가 끊김 → 폰에 연결된 것으로 **추정**하고 마지막 확정 자리를 유지(전원 끔·퇴실과 구분 불가) |
| `UNAVAILABLE` | 신호 지도가 없거나 세션 구성과 맞지 않아 위치를 계산하지 않음 |

### (5) 감독관 알림

- 분석기가 사건을 service-api 내부 콜백으로 보내면, service-api가 PostgreSQL에 저장한 뒤 SSE(`GET /api/v1/events/stream`)로 본부·감독관 화면에 보냅니다. 형식: [`docs/event-stream-sse.md`](docs/event-stream-sse.md).
- 화면은 후보 좌석을 색으로 표시합니다. 위험(`HIGH`, 화면 표기 "높음")은 빨강, 의심(`SUSPICIOUS`)은 주황입니다.
- 현재 분석기는 경보를 `SUSPICIOUS`로 보냅니다(잠정, [`docs/event-api-contract.md`](docs/event-api-contract.md)). `HIGH`를 만드는 경로는 정해지지 않았습니다.

## 5. 공간 모델링

1. 감독관이 휴대폰으로 교실 둘레를 걸으며 영상을 찍습니다.
2. 감독관이 웹 "영상 등록"(`/setup/room`)에서 영상을 올립니다. 브라우저가 프레임을 뽑아 layout-api로 보냅니다.
3. layout-api가 **SAM 3** 영상 모드로 책상을 추적하고, **MapAnything**으로 카메라 자세·깊이를 재구성해 책상 위치(m)와 교실 크기를 계산합니다.
4. 감독관이 "배치 편집"(`/setup/layout`)에서 좌석 배치를 고치고, "센서·구역 지정"(`/setup/placement`)에서 센서 위치를 둡니다. 결과는 2D 평면도와 3D 점군으로 봅니다.

- 사진 등록(`/setup/room/photo`, SAM 3 + 바닥 기준점)과 LiDAR 스캔 등록(`/setup/room/lidar`)도 있습니다.
- layout-api는 GPU PC에서 돌고, 배포 화면은 `VITE_LAYOUT_API=/layout/api`로 nginx를 거쳐 부릅니다. GPU 장비가 꺼져 있으면 502가 납니다.
- 근거: [`ai/layout-api/README.md`](ai/layout-api/README.md), [`docs/layout-analysis-background.md`](docs/layout-analysis-background.md).

## 6. 저장소 구조

| 경로 | 내용 |
|---|---|
| `backend/` | service-api. Java 21, Spring Boot, PostgreSQL, Flyway(`src/main/resources/db/migration/`가 스키마 원본), 테스트 |
| `frontend/` | React 19 · TypeScript · Vite 웹. 감독관·본부 화면, 목업 API |
| `infra/` | 로컬·서버 Compose, nginx, Mosquitto, sensor-bridge, sensor-forwarder(현장 노트북 프로그램), glasses-analyzer 이미지, 배포 스크립트, GitLab 알림 중계기 |
| `ai/glasses-pipeline/` | 운영 안경 탐지 분석기(`python -m glasspipe`) |
| `ai/ble-detect/` | 탐지 모델 비교 실험(rule·LightGBM·GRU·TCN) |
| `ai/layout-api/` | 고사실 영상·사진·마커 분석 서버(FastAPI, SAM 3, MapAnything) |
| `Iot/` | ESP32 펌웨어, 실험실 수집·분석 도구(`make`), 실험 문서. 실험실 저장소에서 `make export-iot`로 내보낸 폴더입니다 |
| `docs/` | API·데이터 계약, 인프라, 탐지 파이프라인, 아키텍처, DB 문서 |
| `.githooks/` | commit-msg 훅, 초기 설정 스크립트 |

## 7. 역할별 사용법

- [개발자 사용법](docs/guide/developer.md) — 현장 게이트웨이·센서 실행, 기록 재생, 로컬 실행, 테스트, 배포·로그
- [시험장 본부(기관) 사용법](docs/guide/hq.md) — 기관 로그인부터 시험 진행, 실시간 탐지, 리포트까지

## 8. 시작하기

클론 후 1회 실행합니다.

```bash
sh .githooks/setup.sh
```

이 스크립트가 commit-msg 훅 경로, push 시 MR 자동 생성 옵션(target `develop`), `git feat <번호> <요약>` 별칭(최신 `origin/develop`에서 `feature/S15P31B104-<번호>-<요약>` 생성)을 설정합니다. 브랜치·커밋·MR 규칙은 [`docs/git-convention.md`](docs/git-convention.md)를 따릅니다.

## 9. 문서

**작업 안내·인프라**

- [`AGENTS.md`](AGENTS.md) — 개발 작업 시작 시 읽는 안내
- [`docs/development-workflow.md`](docs/development-workflow.md) — Jira·계약·검증 체크리스트와 과거 PJT 참고 근거
- [`docs/git-convention.md`](docs/git-convention.md) — 브랜치·커밋·MR 규칙
- [`docs/infra-setup.md`](docs/infra-setup.md) — 인프라 구성, CI/CD, 서버 1회 설정, 트러블슈팅
- [`docs/backend-bootstrap.md`](docs/backend-bootstrap.md) — 백엔드 실행·테스트·미정 정책·후속 구현
- [`docs/backend-ci.md`](docs/backend-ci.md) — 실제 PostgreSQL CI·러너 진단·검증 결과와 임시 운영 설정
- [`docs/db/erd.md`](docs/db/erd.md) — DB 모델과 제약

**센서·탐지**

- [센서 MQTT 계약](docs/sensor-mqtt-contract.md) — 게이트웨이→sensor-bridge→서비스 서버 v1 계약(토픽·페이로드·시각·heartbeat)과 남은 미정 항목
- [센서 메시지 수신 API](docs/sensor-ingest-api.md) · [센서 상태 보고](docs/sensor-heartbeat-api.md) · [게이트웨이 브로커 계정 발급](docs/sensor-gateway-credential-api.md)
- [실측 로그 재생](docs/sensor-replay.md) — 저장된 JSONL을 서버로 다시 넣고 추적
- [안경 탐지·자리 안내 파이프라인](docs/glasses-detection-pipeline.md) · [분석기 설계·결정·검증](docs/glasses-pipeline/00-decisions.md)
- [실험실 실측 점검표](docs/lab-run-checklist.md) · [실측 계획](docs/lab-run-plan.md)

**API**

- 시험·고사실 API: [구현·배치 계약·미정 항목](docs/exam-room-api.md)
- 기관 인증: [기관 로그인·JWT·역할별 범위 가드와 미정 담당자 인증 경계](docs/organization-auth.md)
- 감독관 초대·등록: [초대 코드·개인 코드·승인](docs/exam-proctor-onboarding.md)
- 담당자·배정 API: [등록·권한·미정 교시 제한](docs/operator-api.md)
- 센서 API: [조회·설치 위치·장비 사양과 미정 정책](docs/sensor-api.md)
- 세션 API: [교시별 생성·조회·명시적 데이터 구분·미정 준비 기준](docs/session-api.md)
- 준비 완료 요청: [검증·버전·미정 기준 blocker](docs/session-preparation-api.md)
- 허용 기기: [세션별 수동 허용 등록·해제·조회](docs/baseline-signal-api.md)
- 사건: [사건 API 계약](docs/event-api-contract.md) · [실시간 전달(SSE)](docs/event-stream-sse.md) · [확인·메모](docs/event-action-api.md)
- 종료 보고서: [생성·개정·목록·상세와 FE 초안 차이](docs/report-api.md)
- 교시 시작·종료 요청: [본부 권한·교시/세션 검증과 미정 제어 정책 차단](docs/period-control-api.md)
- 팀원 구현 대조: [백엔드 후속 요구사항·연동 범위](docs/backend-requirements-audit.md)
