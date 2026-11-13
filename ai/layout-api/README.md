# 고사실 사진 배치 분석 서버 (layout-api)

교실 사진에서 책상을 찾아(SAM 3) 바닥 기준점으로 실제 위치(m)를 계산한다.
프런트 "고사실 → 사진으로 등록하기"(`/setup/room/photo`)가 이 서버를 부른다.

- 좌표: 칠판을 바라볼 때 앞쪽 왼쪽 바닥 모서리가 원점, x = 칠판 따라 오른쪽, y = 교실 뒤쪽 (m)
- 책상 위치는 검출 그대로 쓴다 (행·열 격자에 옮기지 않음). 행·열은 좌석 번호(A1 …)에만 쓴다
- 좌석 배치(행 수 × 한 행 좌석 수, 짝꿍)를 입력하면 좌석을 정확히 행 × 열 칸으로 나눈다. 칸에 들어가지 않은 검출은 빼고, 못 찾은 칸은 같은 행·열 책상 위치로 채운다 (`detected: false`)

## 설치 (처음 한 번)

Python 3.12 이상이 필요하다 (`numpy>=2.5` 가 3.12 부터 설치된다).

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

## 휴대폰 영상으로 등록 (`POST /api/video`, `video.py`·`video_models.py`)

휴대폰으로 교실 둘레를 걸으며 찍은 영상에서 책상 배치를 찾는다. 바닥 기준점을 찍지 않는다.

- 프런트가 영상에서 연속 프레임(초당 2장, 최대 120장, 긴 변 768px)과 그중 키프레임 번호(16장)를 보낸다
- 몇 분 걸리므로 작업으로 돈다: `POST /api/video` → `{"job"}` → `GET /api/video/{job}` 로 `status`·`step`·`progress`, 끝나면 `result`(`/api/layout` 응답 형식 + `video`·`preview`)
- 모델
  - 추적: SAM 3 영상 모드(`Sam3VideoModel`, 사진 등록과 같은 `models/sam3`)로 연속 프레임 전체. 같은 책상은 영상 내내 같은 번호.
    다시 보여 새 번호를 받은 책상은 `video.group_detections` 가 상판 자리로 묶는다 (같은 장면에 함께 나온 검출은 묶지 않음)
    - 추적이 도중에 옆 의자로 옮겨 붙으면(실제 영상: 책상 0.73 m → 의자 등받이 0.86 m) 책상과 의자를 감싼 비스듬한 가짜 자리가 생긴다.
      `video.drop_off_desk` 가 상판 높이가 책상보다 눈에 띄게 높은 관측, 한 번호 안에서 높이가 두 무리로 갈리면 책상 높이와 먼 무리를 뺀다
    - 키프레임에만 SAM 3 사진 모드로 찾는 방식도 시험했다. 실제 교실 영상(IMG_9230, 26초·장면 52장·재구성 10장)에서
      10배 빠르지만(21초 / 203초) 경로에서 먼 가장자리 책상이 둘로 겹치거나 흩어져(위치만으로는 같은 책상을 못 묶음) 뺐다.
      키프레임만 이어 추적하면 장면 사이가 멀어 끊긴다
    - SAM 3.1(멀티플렉스)은 Hugging Face 에 transformers 형식이 없어(원본 체크포인트만) 쓰지 않는다
  - 재구성: MapAnything (키프레임마다 카메라 자세·깊이). 따로 설치한다
    그냥 설치하면 `opencv-python-headless` 4.x 가 같이 깔려 OpenCV 5 를 덮어쓴다 → 의존성 없이 설치하고 필요한 것만 넣는다
    `pip install --no-deps git+https://github.com/facebookresearch/map-anything uniception==0.1.7`
    `pip install einops hydra-core omegaconf jaxtyping natsort python-box timm torchmetrics trimesh plyfile`
    (가중치 `LAYOUT_RECON_MODEL`, 처음 실행 때 Hugging Face 에서 약 5 GB)
  - GPU 가 16 GB 보다 작으면 두 모델을 동시에 올리지 않는다: 쓸 때만 GPU 로 올리고 끝나면 CPU 로 내린다 (`LAYOUT_VIDEO_OFFLOAD`)
  - GPU 메모리 부족: 추적 중 복구 가능한 OOM(`torch.OutOfMemoryError`)이면 프레임을 반으로 줄여 한 번 더 돌린다 (경고로 알림).
    sticky 오류(`CUDA error: out of memory` 등)는 그 프로세스의 GPU 호출이 모두 실패하므로 서버를 끝내 다시 띄우게 한다
    (`/api/health` 는 `ok: false`, `gpu_error`). RTX 4070 Laptop 8 GB 에서 120프레임은 offload 를 켜도 넘쳤다 → `LAYOUT_MAX_VIDEO_FRAMES=60`
  - 추적 프레임 상한(`LAYOUT_MAX_VIDEO_FRAMES=auto`): GPU 16 GB 이상(추적 기억이 GPU 에)은 120, 아니면 60 (30초 영상을 줄이지 않는 수).
    가용 RAM 으로 24~60 을 정하던 방식은 52장 영상을 28장만 추적해 같은 책상이 여러 번 잡혀(좌석 16 → 42) 뺐다(2026-11-05).
    영상 작업 동안 쓰지 않는 모델을 내리면(`LAYOUT_VIDEO_FREE_MODELS`) 28장 추적 중 가용 RAM 이 줄지 않았다
  - 추적 기억 정리(`LAYOUT_TRACK_MEMORY`): SAM 3 추적기가 다시 읽지 않는 지난 프레임 출력을 프레임마다 지우고,
    예약 − 사용이 1 GB 를 넘으면 GPU 캐시를 비운다. 6 GB GPU 에서 공유 메모리로 넘쳐 프레임당 수 분 걸리던 것이 IMG_9562 추적 약 504초로 줄었다
  - 차례를 기다리던 작업을 그만두면 0.5초 안에 끝나 프레임을 놓는다. 앞 작업이 그만둔 뒤 정리 중이면 다음 작업 단계에 "이전 작업 정리 중" 이 보인다
  - 교실 가로·세로는 3~30 m (저장 단계와 같음, 넘으면 400)
- 계산(`video.py`): 바닥 평면 → 책상 번호마다 마스크 × 깊이로 상판 → 크기 보정(센서 시트 AprilTag → 교실 실측 → 책상 상판 높이 → 모델 값)
  → 같은 책상 검출 묶기(상판 자리)·붙은 책상 나누기(규격 1.6배 넘을 때만)·다시 보인 책상 합치기 → 책상 방향·칠판으로 교실 축과 앞쪽 → 책상 묶음 바깥 첫 벽 봉우리로 교실 범위
  - 창문: 창밖 점은 벽보다 멀어 첫 봉우리만 쓰면 빠진다. 칠판: 추적 번호별로 보고, 앞뒤 양쪽에 비슷하게 보이면 경고
- 합성 장면 테스트(`test_video.py`, 34개): 창문·의자·뒤 게시판·비대칭 배치·깊이 오차·책상 규격 오차
  - 깊이 오차 없을 때 책상 위치 중앙값 3 cm 안, 키프레임마다 1% + 픽셀 0.5% 오차면 8~11 cm
- RTX 4050 노트북(6 GB) 측정
  - SAM 3 영상 추적: 768px 장면 16장 약 80초 · 52장 203초 (모델 불러오기 60초 별도), 프레임 수에 비례
  - MapAnything: 키프레임 8장 7초(5.5 GB) · 16장 38~42초(6.2 GB) · 32장 332초(7.4 GB). 가중치만 약 4.9 GB 라
    6 GB GPU 에서 16장은 메모리가 넘칠 때가 있다 → `LAYOUT_RECON_VIEWS=10` 으로 띄운다 (bf16 가중치는 MapAnything 코드와 dtype 이 맞지 않아 못 씀)

## 환경 변수

| 변수 | 기본값 | 설명 |
|---|---:|---|
| `LAYOUT_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | 허용할 웹 origin 목록 (`null` 은 `file://`·sandbox iframe 까지 열리므로 넣지 않는다) |
| `LAYOUT_MAX_PHOTOS` | `3` | 한 번에 분석할 최대 사진 수 |
| `LAYOUT_MAX_UPLOAD_MB` | `25` | 사진 한 장의 최대 용량(MB) |
| `LAYOUT_MAX_MARKER_PHOTOS` | `40` | 센서 마커 찾기에서 한 번에 받을 최대 사진 수 |
| `LAYOUT_SAVE_LAST` | `0` | `1`일 때만 최근 업로드 원본을 `out/last_request`에 저장 |
| `LAYOUT_DETECTOR` | `auto` | `auto`(SAM 3 → 안 되면 Grounding DINO) · `sam3` · `dino` |
| `LAYOUT_MAX_VIDEO_FRAMES` | `auto` | 영상 등록에서 SAM 3 로 추적할 최대 프레임 수. 더 오면 키프레임은 남기고 고르게 골라 쓴다. `auto` = GPU 16 GB 이상(offload 끔)이면 120, 아니면 60. 숫자를 주면 그대로 |
| `LAYOUT_TRACK_MEMORY` | `auto` | 추적 중 남길 지난 프레임 수. `auto` = 추적기가 다시 읽는 수만 남기고 지움, `0` = 지우지 않음, 숫자 = 그만큼 (추적기가 읽는 수보다 작게는 안 줄임) |
| `LAYOUT_MAX_VIDEO_UPLOAD_FRAMES` | `360` | 영상 등록에서 한 번에 받을 최대 프레임 수 (넘으면 400) |
| `LAYOUT_GPU_RESERVE_MB` | `auto` | PyTorch 가 쓰지 않고 남길 GPU 메모리(MB). 넘쳐도 sticky 오류 대신 복구 가능한 OOM 이 나게 한다. `auto` = 8 GB 이상이면 512, 작으면 0 |
| `LAYOUT_EXIT_ON_CUDA_ERROR` | `1` | 복구할 수 없는 CUDA 오류(sticky)가 나면 5초 뒤 프로세스를 끝낸다 (작업 스케줄러가 다시 띄움). `0` 이면 살려 두고 사진·영상 요청에 503 |
| `LAYOUT_MAX_KEYFRAMES` | `80` | 영상 등록에서 3D 재구성에 쓸 최대 키프레임 수 |
| `LAYOUT_RECON_MODEL` | `facebook/map-anything-apache` | 영상 등록 재구성 모델 (Hugging Face 이름 또는 경로) |
| `LAYOUT_RECON_VIEWS` | `16` | 영상 등록 3D 재구성에 실제로 쓸 키프레임 수 상한 (6 GB GPU 는 10, 8 GB 이상은 그대로). 프런트가 16장만 보내 더 올려도 차이 없음 |
| `LAYOUT_VIDEO_OFFLOAD` | `auto` | 영상 모델을 쓸 때만 GPU 에 올리기. `auto` = GPU 16 GB 미만이면 · `1` · `0` |
| `LAYOUT_VIDEO_FREE_MODELS` | `auto` | 영상 작업 동안 쓰지 않는 모델을 메모리에서 아예 내리기: 사진용 SAM 3 는 작업 동안, MapAnything 은 재구성 직후 내리고 다음 작업 때 다시 불러온다(수십 초). 추적기는 남긴다. `auto` = offload 일 때 · `1` · `0`(예전처럼 CPU 로만 내림) |

개인정보 보호를 위해 업로드 원본은 기본적으로 디스크에 보관하지 않는다.

## 테스트

pytest 형식 테스트와 독립 실행 스크립트가 섞여 있다. 폴더 전체를 `pytest -q` 로 돌리면 스크립트의 `raise SystemExit` 때문에
수집 단계에서 멈추므로(INTERNALERROR, no tests ran) 나눠서 돌린다.

```powershell
# pytest 형식: test_markers.py · test_video.py
.\.venv\Scripts\python -m pytest -q test_markers.py test_video.py

# 독립 실행 스크립트: 끝에 "n/n 통과", 하나라도 실패하면 종료 코드 1
# 한글 Windows 콘솔(cp949)은 출력의 일부 문자를 못 써서 멈추므로 UTF-8 로 바꾼다
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python test_synthetic.py
.\.venv\Scripts\python test_desk_fit.py
.\.venv\Scripts\python test_photo_check.py
```
