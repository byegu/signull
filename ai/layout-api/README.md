# 고사실 사진 배치 분석 서버 (layout-api)

교실 사진에서 책상을 찾아(SAM 3) 바닥 기준점으로 실제 위치(m)를 계산한다.
프런트 "고사실 → 사진으로 등록하기"(`/setup/room/photo`)가 이 서버를 부른다.

- 좌표: 칠판을 바라볼 때 앞쪽 왼쪽 바닥 모서리가 원점, x = 칠판 따라 오른쪽, y = 교실 뒤쪽 (m)
- 책상 위치는 검출 그대로 쓴다 (행·열 격자에 옮기지 않음). 행·열은 좌석 번호(A1 …)에만 쓴다
- 좌석 배치(행 수 × 한 행 좌석 수, 짝꿍)를 입력하면 좌석을 정확히 행 × 열 칸으로 나눈다. 칸에 들어가지 않은 검출은 빼고, 못 찾은 칸은 같은 행·열 책상 위치로 채운다 (`detected: false`)

## 설치 (처음 한 번)

```powershell
cd ai/layout-api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

- NVIDIA GPU 가 있으면 CUDA 용 torch 를 따로 설치한다 (https://pytorch.org 에서 내 CUDA 버전 선택).
  GPU 없이도 돌지만 사진 한 장에 1분 가까이 걸린다 (GPU: 약 2초)
- SAM 3 가중치(약 3.4 GB): Hugging Face 에서 `facebook/sam3` 사용 승인 → `hf auth login` → `python fetch_sam3.py`
  (`models/sam3` 에 받는다. 이미 받은 PC 에서 `models` 폴더를 복사해 와도 된다)

## 실행

```powershell
.\.venv\Scripts\python -m uvicorn server:app --host 127.0.0.1 --port 8100
```

프런트는 개발 모드(`npm run dev`)에서 기본으로 `http://127.0.0.1:8100/api` 를 부른다. 다른 주소면 `frontend/.env.local` 에 `VITE_LAYOUT_API=...`.

배포 빌드는 기본 주소가 없다 (https 화면에서 `http://127.0.0.1` 은 브라우저가 막는다).
빌드할 때 `VITE_LAYOUT_API=https://…/api` 를 넣고, 그 화면의 origin 을 `LAYOUT_CORS_ORIGINS` 에 추가한다.
넣지 않으면 "사진으로 등록하기"에서 분석 서버 주소가 없다는 안내가 뜬다.

## 센서 마커 찾기 (`POST /api/markers`, `markers.py`)

프런트 "고사실 스캔"에서 Full Dataset ZIP 을 올리면, 스캔 사진에서 센서 받침 시트(AprilTag 36h11, 한 변 12 cm)를 찾아 센서 위치를 채운다.

- 프런트가 ZIP 에서 사진을 최대 360장 고르게 골라 20장씩 보낸다 (사진 원본·카메라 자세·렌즈 정보)
- 서버는 사진마다 마커 검출 → solvePnP → 카메라 자세로 월드 좌표 → 센서 = 마커 중심 + 마커 +X 13 cm
- 여러 묶음의 검출을 모아 품질 필터·중앙값을 내는 건 프런트(`frontend/src/lib/scan/markers.ts`)
- 사진은 HEIC 라 `pillow-heif` 가 필요하다. SAM 3·torch 는 쓰지 않는다
- 103_test_3(사진 1,414장 중 353장): 센서 4개 모두, 전체 사진 실험값과 0.5 cm 이내. CPU 로 약 22초

## 환경 변수

| 변수 | 기본값 | 설명 |
|---|---:|---|
| `LAYOUT_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | 허용할 웹 origin 목록 (`null` 은 `file://`·sandbox iframe 까지 열리므로 넣지 않는다) |
| `LAYOUT_MAX_PHOTOS` | `3` | 한 번에 분석할 최대 사진 수 |
| `LAYOUT_MAX_UPLOAD_MB` | `25` | 사진 한 장의 최대 용량(MB) |
| `LAYOUT_MAX_MARKER_PHOTOS` | `40` | 센서 마커 찾기에서 한 번에 받을 최대 사진 수 |
| `LAYOUT_SAVE_LAST` | `0` | `1`일 때만 최근 업로드 원본을 `out/last_request`에 저장 |
| `LAYOUT_DETECTOR` | `auto` | `auto`(SAM 3 → 안 되면 Grounding DINO) · `sam3` · `dino` |

개인정보 보호를 위해 업로드 원본은 기본적으로 디스크에 보관하지 않는다.

## 테스트

```powershell
.\.venv\Scripts\python -m pytest -q
```
