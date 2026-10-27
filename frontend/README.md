# Signull Frontend

감독관 사전 세팅 화면(사용자흐름도 v2 A·B)을 목업 데이터로 구현한 웹 프론트엔드입니다. (S15P31B104-83)

## 실행

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
npm test           # 단위 테스트 (vitest)
```

목업 계정: **홍길동 / 7KQ2-M9XD** (로그인 화면의 "목업 계정 채우기" 버튼).
화면 왼쪽 아래 `MOCK · 초기화` 버튼으로 목업 데이터를 처음 상태로 되돌릴 수 있습니다.

## 화면

| 경로 | 화면 |
|---|---|
| `/login` | A-01 로그인 (이름 + 접속 코드) |
| `/account`, `/account/edit` | A-03 마이페이지, A-04 내 정보 수정 |
| `/` | B-01 감독관 홈 (준비 5단계, 고사실 요약, 교시 일정) |
| `/setup/room` | B-04' 고사실 정보 (크기 + 행·열 → 격자 생성). 사진 등록 대체 |
| `/setup/scan` | 스캔 가져오기 (RoomPlan ZIP·room.json 업로드 → 칠판 방향·물체 수정 → 배치 확정) |
| `/setup/layout` | B-06 배치 편집 (이동·추가·삭제, 행·열 재생성, 번호 정렬) |
| `/setup/sensors` | B-07 센서 연결 (heartbeat 실시간, 재연결) |
| `/setup/placement` | B-08 센서·구역 지정 (센서·수거함·감독관 드래그, 센서 높이) |
| `/setup/baseline` | B-09 기준선 측정 (빈 교실 → 입실 후 비교, 예외 등록) |

## 구조

```
src/
├── api/
│   ├── types.ts     # FE↔BE 계약 (ERD 필드를 camelCase 로)
│   ├── client.ts    # Api 인터페이스 — 화면은 이것만 쓴다
│   ├── mock/        # 목업 구현 (localStorage 저장, 센서·기준선 시뮬레이터)
│   ├── http.ts      # 실제 백엔드 구현 (경로는 BE 합의 전 초안)
│   └── index.ts     # VITE_USE_MOCK 으로 mock/http 선택
├── components/      # Shell(사이드바·상단바), Stepper, FloorPlan(평면도 SVG)
├── lib/grid.ts      # 격자 생성·번호 정렬·기본 센서/구역 배치
├── lib/scan/        # LiDAR 스캔(RoomPlan room.json) → 트윈 배치 변환. 스캐너별 어댑터 + 공통 변환
└── pages/           # 화면
```

## 백엔드 붙이기

1. `frontend/.env.local` 에 `VITE_USE_MOCK=false`
2. `src/api/http.ts` 의 경로를 BE 와 맞춘다 (요청·응답 형태는 `types.ts`)
3. 실시간(센서 heartbeat, 기준선 측정)은 WebSocket `/api/ws/sensors`, `/api/ws/baseline?type=` 을 가정

## 아직 안 한 것

- 사진으로 행·열 추천 (버튼만 비활성으로 둠)
- B-09 위치 추정 — 지도 표시는 목업 값
- 회원가입(A-02), 시험·고사실 목록(B-02, B-03) — 보류
