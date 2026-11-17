# Signull Frontend

감독관 사전 세팅 화면(사용자흐름도 v2 A·B)을 목업 데이터로 구현한 웹 프론트엔드입니다. (S15P31B104-83)

## 실행

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
npm test           # 단위 테스트 (vitest)
npm run coverage   # 단위 테스트 + 커버리지 → coverage/index.html (CI frontend-test 잡과 같음)
                   # 3D 화면(components/Room3D.tsx)은 jsdom 에서 그려지지 않아 커버리지 계산에서 뺀다. 화면 캡처로 확인한다
```

목업 계정 (로그인 화면의 "목업 … 계정 채우기" 버튼):

- 감독관: **홍길동 / 7KQ2-M9XD** → 고사실 사전 세팅 (`/`, `/setup/*`)
- 본부 관리자: **이본부 / HQ2M-4TH0** → 시험장 본부 (`/hq/*`)

역할마다 시작 화면과 사이드바 메뉴가 다르고, 다른 역할의 화면으로 들어가면 내 시작 화면으로 돌아간다 (`src/app/roles.ts`).
화면 왼쪽 아래 `MOCK · 초기화` 버튼으로 목업 데이터를 처음 상태로 되돌릴 수 있습니다.

## 코드 검사 (ESLint)

**Node 22.15 이상**이 필요합니다 (`node -v`로 확인).

```bash
npm run lint       # 검사 (오류·경고가 하나라도 있으면 실패)
npm run lint:fix   # 자동으로 고칠 수 있는 것만 고침
npm run lint:prune # 기존 위반을 고친 뒤 eslint-suppressions.json 기록 줄이기
```

- 설정 파일은 `eslint.config.js`입니다.
- ESLint 도입 전부터 있던 위반은 `eslint-suppressions.json`에 파일·규칙별 개수로 기록돼 있어서 통과합니다.
  - 그 개수를 넘는 새 위반은 바로 오류가 납니다.
  - 기존 위반을 고치면 `npm run lint:prune`으로 기록을 줄여 주세요. 줄이지 않으면 lint가 실패합니다.
  - 이 파일을 손으로 늘리거나 `--suppress-all`로 다시 만들지는 마세요.
- 이 프로젝트는 TypeScript 7을 씁니다. 그런데 typescript-eslint는 아직 TS 6 API만 읽을 수 있어서, ESLint를 실행할 때만 `eslint.ts6-bridge.js`가 TS 6 API(`@typescript/typescript6`)로 연결해 줍니다.
  - build와 typecheck는 계속 TS 7을 씁니다.
  - typescript-eslint를 업그레이드할 때는 이 bridge 파일부터 확인하세요.

## 화면

| 경로 | 화면 |
|---|---|
| `/login` | A-01 로그인 (이름 + 접속 코드) |
| `/account`, `/account/edit` | A-03 마이페이지, A-04 내 정보 수정 |
| `/` | B-01 감독관 홈 (준비 5단계, 고사실 요약 2D/3D, 교시 일정) |
| `/setup/room` | B-04' 고사실 스캔 (RoomPlan ZIP·room.json 업로드 또는 예시 스캔 → 칠판 방향·물체 수정 → 배치 확정) |
| `/setup/layout` | B-06 배치 편집 (이동·추가·삭제, 번호 정렬, 책상·고정 구역 겹침 경고) |
| `/setup/sensors` | B-07 센서 연결 (heartbeat 실시간, 재연결) |
| `/setup/placement` | B-08 센서·구역 지정 (센서·수거함·감독관 드래그, 센서 높이) |
| `/setup/baseline` | B-09 기준선 측정 (빈 교실 → 입실 후 비교, 예외 등록) |
| `/setup/detect-test` | B-09b 탐지 시험 (테스트 기기를 두고 위치 표시 확인, 준비 완료 후 홈 "탐지 시험 해보기"에서 진입) |
| `/hq`, `/hq/live` | 시험장 본부 C-01 대시보드 (고사실 상태·사건·누적 기록, 고등급 경고 배너) · C-02 실시간 탐지 (전달·결과 기록·판단 보류·결과 수정) · C-03 시험 종료 (목업만) |
| `/hq/summary/:periodNo` | D-01 교시 종료 요약 (사건·확인됨·오탐·처리 대기, 고사실별) |
| `/hq/reports`, `/hq/reports/:reportId` | D-02 리포트 목록 (시험·교시 필터, 정렬) · D-03 리포트 상세 (사건·후보 좌석·처리 기록, PDF 내보내기) |

## 구조

```
src/
├── api/
│   ├── types.ts     # FE↔BE 계약 (ERD 필드를 camelCase 로)
│   ├── client.ts    # Api 인터페이스 — 화면은 이것만 쓴다
│   ├── mock/        # 목업 구현 (localStorage 저장, 센서·기준선 시뮬레이터)
│   ├── service.ts   # service-api(/api/v1) 연결. 로그인·고사실·배치·센서·감독관 관리
│   ├── server.ts    # VITE_USE_MOCK=false 일 때의 Api 구현. service.ts 에 대응 API가 없는 기능은 501
│   ├── report/      # 본부 리포트(D-01~D-03) 계약·목업·http. C 화면 API와 파일을 나눔
│   └── index.ts     # VITE_USE_MOCK 으로 mock/server 선택
├── app/             # 인증·토스트 Provider, roles.ts(역할별 시작 화면·메뉴)
├── components/      # Shell(사이드바·상단바), Stepper, FloorPlan(평면도 SVG), Room3D(3D 보기, Three.js), ui(Modal·배지·빈/오류 상태)
├── lib/grid.ts      # 번호 정렬·겹침 검사·기본 센서/구역 배치
├── lib/scan/        # LiDAR 스캔(RoomPlan room.json) → 트윈 배치 변환. 스캐너별 어댑터 + 공통 변환
└── pages/           # 화면
```

## 백엔드 붙이기

1. `frontend/.env.local` 에 `VITE_SERVICE_API=true`, `VITE_USE_MOCK=false`
2. 서버 계정으로 로그인한다. 화면은 `src/api/service.ts` 로 BE(`/api/v1`)와 주고받는다
3. 서버에 대응 API가 없는 기능(기준선 측정·탐지 시험 등)은 `src/api/server.ts` 가 501 "아직 서버와 연동되지 않은 기능" 오류를 낸다

## 아직 안 한 것

- B-09 위치 추정 — 지도 표시는 목업 값
- 회원가입(A-02), 시험·고사실 목록(B-02, B-03) — 보류
