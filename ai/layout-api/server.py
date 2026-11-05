"""Signull 사진 등록 화면용 배치 분석 API (교실 등록 단계).

  .venv\\Scripts\\python -m uvicorn server:app --port 8100

처리 순서
  기준점 → 카메라 위치·방향 → 책상 검출 → 책상 규격 직육면체 피팅(높이 반영) → 좌석 영역 → 여러 사진 병합

교실 좌표계 (센서·좌석 지도 공통, m): 원점 = 칠판을 바라볼 때 앞-왼쪽 바닥 모서리,
x = 칠판을 따라 오른쪽, y = 교실 뒤쪽, 높이 = 위쪽

POST /api/layout  (multipart/form-data)
  photos: 이미지 파일 1장 이상
  meta:   JSON 문자열
    {
      "room":     {"w": 8.0, "d": 9.0, "h": 2.8},              # 가로·세로는 선택 (비우면 사진 + 책상 규격으로 추정)
      "desk":     {"w": 0.6, "d": 0.4, "h": 0.72},          # 책상 폭·깊이·높이 (생략하면 기본값)
      "photos":   [{"corners": [[x, y] | null × 4],        # 원본 이미지 픽셀, 아래 순서
                    "wall_points": [{"uv": [x, y], "wall": "front|back|left|right"}],  # 벽-바닥 경계선 위 점
                    "rect": {"x": 0, "y": 0, "w": 8.0, "d": 9.0},   # 생략하면 교실 전체
                    "size": [W, H]}],                        # 브라우저가 본 이미지 크기 (검증용)
      "template": {"rows": 5, "cols": 6, "pairs": true},     # 좌석 배치를 알면 (생략하면 검출에서 찾음)
      "objects":  true,                                      # 책상 외 객체도 찾기
      "tiled":    true                                       # Grounding DINO 일 때 뒤쪽 확대 탐지
    }
  corners 순서: 앞-왼쪽, 앞-오른쪽, 뒤-오른쪽, 뒤-왼쪽. 안 보이는 모서리는 null

응답: seats [{id, label, x, y(좌석 중심), score, desk{x, y, w, d, h, angle}, zone[[x, y]×4], detected}],
      grid, twin(트윈 JSON), 사진별 카메라·확인용 이미지, warnings
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, ImageOps

from desk_fit import (DeskSpec, camera_from_points, camera_from_refs, desk_corners, desk_score, fit_desk,
                      scale_from_desks, seat_zone)
from geometry import Desk
from main import run, suppress_contained
from markers import OFFSET_M, TAG_M, detect_frame, intrinsics_matrix, make_detector, pose_matrix, read_gray
from photo_check import marker_height, photo_problem, pick_photos
from twin import (OBJECT_CLASSES, TILT_WARN_DEG, align_photos, build_twin, dedupe, desk_tilt,
                  fits_room, place_floor_object, place_wall_object)

log = logging.getLogger("uvicorn.error")

# 1차 필터: 박스 하단 폭(m). 두 책상을 한 박스로 묶은 탐지·교탁 등 제거
DESK_WIDTH = (0.35, 1.0)
# 직육면체 피팅 잔차(박스 크기 대비)가 이보다 크면 책상 하나로 보기 어렵다
MAX_RESIDUAL = 0.45
# 대표 방향과 이 각도(도) 이상 다르면 회전은 대표 방향으로 고정
ANGLE_SNAP = 12.0
# SAM 3 책상 프롬프트 — 교실 사진 비교에서 "school desk" 는 0개, "student desk" 는 30개(실제 책상 수)
SAM3_DESK_PROMPT = "student desk"
# 여러 사진에서 같은 책상으로 볼 거리(m)
MERGE_DIST = 0.45
ROW_GAP = 0.5

@asynccontextmanager
async def lifespan(_app):
    # 첫 요청이 모델 로딩(수십 초)까지 기다리지 않도록 미리 띄운다
    threading.Thread(target=get_detector, daemon=True).start()
    yield


app = FastAPI(title="Signull layout API", lifespan=lifespan)
_cors_origins = [s.strip() for s in os.environ.get(
    "LAYOUT_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",") if s.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_cors_origins, allow_methods=["GET", "POST"], allow_headers=["*"])

MAX_PHOTOS = int(os.environ.get("LAYOUT_MAX_PHOTOS", "3"))
# 마커 검출은 스캔 사진을 여러 번에 나눠 받는다. 한 번에 받을 최대 사진 수
MAX_MARKER_PHOTOS = int(os.environ.get("LAYOUT_MAX_MARKER_PHOTOS", "40"))
MAX_UPLOAD_BYTES = int(float(os.environ.get("LAYOUT_MAX_UPLOAD_MB", "25")) * 1024 * 1024)

_detector = None
_detector_name = None
_lock = threading.Lock()


def get_detector():
    """LAYOUT_DETECTOR=auto(기본)|sam3|dino. auto 는 SAM 3 를 먼저 시도하고 안 되면 Grounding DINO."""
    global _detector, _detector_name
    with _lock:
        if _detector is None:
            from detectors import GroundingDinoDetector, Sam3Detector, TiledDetector
            choice = os.environ.get("LAYOUT_DETECTOR", "auto")
            base = None
            if choice in ("auto", "sam3"):
                try:
                    base, _detector_name = Sam3Detector(), "sam3"
                except Exception as e:  # 가중치 미승인·미설치 등
                    if choice == "sam3":
                        raise
                    log.warning("SAM 3 를 쓸 수 없어 Grounding DINO 로 대신합니다: %s", str(e).splitlines()[0])
            if base is None:
                base, _detector_name = GroundingDinoDetector(prompt="desk.", box_thr=0.15), "grounding-dino"
            _detector = TiledDetector(base, tile=400)
        return _detector


def read_image(data: bytes) -> tuple[np.ndarray, float | None]:
    """이미지와 EXIF 로 구한 초점거리(px). 메신저 등으로 EXIF 가 지워졌으면 초점거리는 None."""
    raw = Image.open(io.BytesIO(data))
    f35 = None
    try:
        f35 = raw.getexif().get_ifd(0x8769).get(0xA405)  # FocalLengthIn35mmFilm
    except Exception:
        pass
    # 휴대폰 사진의 EXIF 회전을 브라우저와 똑같이 적용해야 클릭 좌표가 맞는다
    img = cv2.cvtColor(np.asarray(ImageOps.exif_transpose(raw).convert("RGB")), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    # 35mm 환산 초점거리 → 픽셀: 35mm 필름 대각선 43.27mm 가 이미지 대각선에 대응
    f_px = float(f35) / 43.27 * np.hypot(w, h) if f35 else None
    return img, f_px


def rect_corners(rect: dict) -> np.ndarray:
    """기준 사각형의 네 모서리 교실 좌표 (앞-왼쪽, 앞-오른쪽, 뒤-오른쪽, 뒤-왼쪽)."""
    x, y, w, d = rect["x"], rect["y"], rect["w"], rect["d"]
    return np.array([[x, y], [x + w, y], [x + w, y + d], [x, y + d]], dtype=float)


def far_band(corners, shape) -> tuple[int, int, int, int]:
    """타일 추론할 영역: 가장 먼 바닥 모서리 조금 위부터 사진 중간 아래까지 (작게 보이는 책상들)."""
    h, w = shape[:2]
    inside = [c for c in corners if c is not None and 0 <= c[1] <= h] or [(0, h * 0.4)]
    y0 = int(np.clip(min(c[1] for c in inside) - 0.12 * h, 0, h - 1))
    y1 = int(np.clip(y0 + 0.5 * (h - y0), y0 + 1, h))
    return 0, y0, w, y1


def encode_preview(img: np.ndarray, max_side: int = 1100) -> str:
    s = min(1.0, max_side / max(img.shape[:2]))
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return "data:image/jpeg;base64," + base64.b64encode(buf).decode()


EDGES = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)]


def draw_preview(img, cam, fitted, rejected, corners, room_w, room_d, spec):
    """확인용 이미지: 교실 바닥 테두리(초록), 맞춘 책상 직육면체(노랑), 좌석 중심(빨강), 버린 탐지(회색)."""
    vis = img.copy()
    for d in rejected:
        x1, y1, x2, y2 = map(int, d.bbox)
        cv2.rectangle(vis, (x1, y1), (x2, y2), (150, 150, 150), 1)
    # 교실 바닥 테두리
    border = np.array([[x, y, 0] for x, y in np.linspace([0, 0], [room_w, 0], 20).tolist()
                       + np.linspace([room_w, 0], [room_w, room_d], 20).tolist()
                       + np.linspace([room_w, room_d], [0, room_d], 20).tolist()
                       + np.linspace([0, room_d], [0, 0], 20).tolist()])
    uv, z = cam.project(border)
    for k in range(len(uv) - 1):
        if z[k] > 0.1 and z[k + 1] > 0.1:
            cv2.line(vis, tuple(map(int, uv[k])), tuple(map(int, uv[k + 1])), (60, 200, 60), 2)
    for f in fitted:
        uv, z = cam.project(desk_corners(f["x"], f["y"], np.radians(f["angle"]), spec))
        if (z <= 0).any():
            continue
        for a, b in EDGES:
            cv2.line(vis, tuple(map(int, uv[a])), tuple(map(int, uv[b])), (0, 210, 255), 2)
        seat, _ = seat_zone(f, spec)
        s_uv, s_z = cam.project(np.array([[seat[0], seat[1], 0.0]]))
        if s_z[0] > 0:
            cv2.circle(vis, tuple(map(int, s_uv[0])), 5, (0, 0, 255), -1)
    for c in corners:
        if c is not None:
            cv2.circle(vis, tuple(map(int, c)), 7, (255, 80, 0), 2)
    return vis


def merge_desks(desks: list[dict]) -> list[dict]:
    """여러 사진에서 나온 같은 책상을 가까운 것끼리 묶어 평균낸다 (점수 높은 것 우선).
    한 사진 안의 두 책상은 붙어 있어도(짝꿍 책상) 합치지 않는다."""
    merged: list[dict] = []
    for p in sorted(desks, key=lambda q: -q["score"]):
        near = [m for m in merged if p["photo"] not in m["photos"]
                and np.hypot(m["x"] - p["x"], m["y"] - p["y"]) < MERGE_DIST]
        if near:
            m = min(near, key=lambda q: np.hypot(q["x"] - p["x"], q["y"] - p["y"]))
            wm, wp = m["weight"], p["weight"]
            for k in ("x", "y", "angle"):
                m[k] = (m[k] * wm + p[k] * wp) / (wm + wp)
            m["weight"] = wm + wp
            m["score"] = max(m["score"], p["score"])
            m["photos"].add(p["photo"])
        else:
            merged.append({**p, "photos": {p["photo"]}})
    return merged


# 책상 대다수(중앙값)와 나무색 비율이 이만큼 이상 다르면 학생 책상이 아닌 것으로 본다 (Grounding DINO 일 때)
WOOD_OUTLIER = 0.4
# SAM 3 로 교탁·수납장 찾기: "wooden cabinet" 이 교탁을 0.8 안팎으로 잡는다 ("lectern"·"teacher desk" 는 거의 못 잡음)
CABINET_PROMPT, CABINET_THR = "wooden cabinet", 0.6
# 책상 검출이 수납장 검출과 이만큼 겹치고, 아래쪽 절반이 나무색이면 교탁·수납장
CABINET_OVERLAP, CABINET_WOOD = 0.5, 0.6  # 교탁 몸통은 0.9 이상, 사물함 앞 먼 책상은 0.3 안팎


def overlap_ratio(a, b) -> float:
    """박스 a 넓이 중 박스 b 와 겹치는 비율."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max((a[2] - a[0]) * (a[3] - a[1]), 1e-9)


def is_furniture(img: np.ndarray, det: dict, cabinets: list[dict]) -> bool:
    """학생 책상으로 잡혔지만 교탁·나무 수납장인 것. 색만 보면 멀리 있거나 사진 끝에 잘린 나무 상판 책상(상판만 보임)과
    헷갈리므로, SAM 3 가 따로 찾은 수납장과 겹치는지 함께 본다 (책상 뒤 사물함은 겹쳐도 몸통이 회색이라 남는다)."""
    return (any(overlap_ratio(det["bbox"], c["bbox"]) >= CABINET_OVERLAP for c in cabinets)
            and wood_fraction(img, det) >= CABINET_WOOD)


def wood_fraction(img: np.ndarray, det: dict) -> float:
    """검출 영역(마스크, 없으면 박스)의 아래쪽 절반에서 나무색(주황~갈색, 채도 있음) 픽셀 비율.
    학생 책상은 상판만 나무색일 수 있고 몸통·다리는 회색 철제인데, 교탁·수납장은 몸통까지 나무다.
    위쪽까지 보면 멀리서 상판만 크게 보이는 나무 상판 책상이 교탁처럼 잡힌다."""
    m = np.zeros(img.shape[:2], np.uint8)
    if det.get("polygon") is not None:
        cv2.fillPoly(m, [np.round(det["polygon"]).astype(np.int32)], 1)
    else:
        x1, y1, x2, y2 = (int(round(v)) for v in det["bbox"])
        m[max(y1, 0):max(y2, 0), max(x1, 0):max(x2, 0)] = 1
    y1, y2 = (float(v) for v in np.asarray(det["bbox"], float)[[1, 3]])
    m[: max(int((y1 + y2) / 2), 0)] = 0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    wood = (h >= 5) & (h <= 25) & (s >= 70) & (v >= 60)
    return float((wood & (m > 0)).sum()) / max(int(m.sum()), 1)


CORNER_NAMES = {(0, 0): "앞-왼쪽 모서리", (1, 0): "앞-오른쪽 모서리", (1, 1): "뒤-오른쪽 모서리", (0, 1): "뒤-왼쪽 모서리"}
WALL_NAMES = {"front": "칠판 벽", "back": "뒷벽", "left": "왼쪽 벽", "right": "오른쪽 벽"}


def drop_bad_ref(refs, size, room, f, rect: dict | None = None, bad_px: float = 8.0):
    """기준끼리 맞지 않으면(평균 오차 bad_px 이상) 하나씩 빼 보고, 오차가 절반 이하로 줄어드는 가장 좋은 것을 뺀다.
    반환: (기준, 뺀 기준 이름 또는 None)"""
    cu, cx, wu, wn = refs
    try:
        _, _, err = camera_from_refs(cu, cx, wu, wn, size, room, f=f)
    except ValueError:
        err = np.inf
    if err < bad_px:
        return refs, None
    best = None
    for k in range(len(cu)):  # 모서리 하나 빼기
        sub = (np.delete(cu, k, 0), np.delete(cx, k, 0), wu, wn)
        try:
            _, _, e = camera_from_refs(*sub, size, room, f=f)
        except ValueError:
            continue
        r = rect or ({"x": 0, "y": 0, "w": room[0], "d": room[1]} if room else {"x": 0, "y": 0, "w": 1, "d": 1})
        key = (round((float(cx[k][0]) - r["x"]) / r["w"]), round((float(cx[k][1]) - r["y"]) / r["d"]))
        if best is None or e < best[0]:
            best = (e, sub, CORNER_NAMES.get(key, "모서리"))
    for k in range(len(wu)):  # 벽선 점 하나 빼기
        sub = (cu, cx, np.delete(wu, k, 0), wn[:k] + wn[k + 1:])
        try:
            _, _, e = camera_from_refs(*sub, size, room, f=f)
        except ValueError:
            continue
        if best is None or e < best[0]:
            best = (e, sub, f"{WALL_NAMES[wn[k]]} 경계선 점")
    if best is not None and best[0] < err / 2:
        return best[1], best[2]
    return refs, None


def focal_from_desks(refs, cands, spec: DeskSpec, size, room, f: float | None = None, n_desks: int = 12):
    """초점거리를 모를 때: 후보 초점거리마다 카메라를 다시 풀고, 검출된 책상이 입력한 책상 규격에 가장 잘 맞는
    초점거리를 고른다 (벽선만으로는 초점거리가 약하게 정해지므로, 크기를 아는 책상을 기준으로 삼는다).
    room=None(교실 크기 모름)이면 후보마다 교실 축척도 책상으로 맞춘다. f 를 주면(EXIF) 그 초점거리만 본다."""
    diag = float(np.hypot(*size))
    sample = sorted(cands, key=lambda d: -d.score)[:n_desks if room is not None else n_desks // 2]

    def evaluate(s):
        try:
            cam, _, err = camera_from_refs(*refs, size, room, f=s * diag)
        except ValueError:
            return np.inf, None, 0.0
        if room is None:
            cam, score = scale_from_desks(cam, sample, spec)
        else:
            score = desk_score(cam, sample, spec)
        score += 0.01 * err
        return (score if np.isfinite(score) else np.inf), cam, err  # 퇴화한 피팅(NaN)이 argmin 에 뽑히지 않게

    if f:
        _, cam, err = evaluate(f / diag)
        if cam is None:
            raise ValueError("카메라 위치를 계산하지 못했습니다. 기준점을 확인하세요.")
        return cam, "exif", err
    # 교실 크기를 모르면 후보마다 축척 탐색까지 하므로 후보 수를 줄인다
    grid = list(np.geomspace(0.28, 1.2, 6 if room is None else 10))
    scores = [evaluate(s) for s in grid]
    k = int(np.argmin([sc[0] for sc in scores]))
    lo, hi = grid[max(k - 1, 0)], grid[min(k + 1, len(grid) - 1)]
    for s in np.linspace(lo, hi, 5)[1:-1]:  # 가장 좋은 곳 주변을 촘촘히 (양 끝은 이미 봄)
        sc = evaluate(s)
        if sc[0] < scores[k][0]:
            scores[k] = sc
    _, cam, err = scores[k]
    if cam is None:
        raise ValueError("카메라 위치를 계산하지 못했습니다. 기준점을 확인하세요.")
    return cam, "desks", err


def signull_seats(twin: dict) -> list[dict]:
    """트윈 좌석 → Signull Seat 형식 (id·label = A1, x·y = 좌석 중심, desk, zone)."""
    desks = {o["object_id"]: o for o in twin["objects"] if o["type"] == "desk"}
    out = []
    for s in twin["seats"]:
        d = desks[s["desk_id"]]
        out.append({
            "id": s["label"], "label": s["label"], "x": round(s["center"]["x"], 2), "y": round(s["center"]["y"], 2),
            "score": s["confidence"],
            "desk": {"x": d["pose"]["x"], "y": d["pose"]["y"], "w": d["size"]["width"], "d": d["size"]["depth"],
                     "h": d["size"]["height"], "angle": d["pose"]["yaw_deg"]},
            "zone": s["zone"], "chairId": s["chair_id"], "group": s["group"], "detected": s["detected"],
        })
    return out


def detect_objects(img, cam, detector_base, room: dict, desks: list[dict], photo: int,
                   found: dict[str, list[dict]] | None = None) -> list[dict]:
    """책상 외 객체(의자·교탁·사물함·칠판·문·창문)를 찾아 교실 좌표로 놓는다. found: 미리 찾아 둔 종류별 검출."""
    out = []
    for cls, spec in OBJECT_CLASSES.items():
        if found is not None and cls in found:
            dets = found[cls]
        else:
            prompt = spec["sam3"] if _detector_name == "sam3" else spec["prompt"]
            with _lock:
                dets = detector_base.detect(img, prompt=prompt, thr=spec["thr"])
        for d in dets:
            place = place_floor_object if spec["kind"] == "floor" else place_wall_object
            o = place(cam, d["bbox"], cls, room)
            if o is None:
                continue
            x, y = o["pose"]["x"], o["pose"]["y"]
            near_desk = min((np.hypot(x - k["x"], y - k["y"]) for k in desks), default=9.0)
            # 교탁·사물함으로 잡힌 학생 책상은 버린다 (교탁은 앞쪽에만 있다)
            if cls == "teacher_desk" and (near_desk < 0.6 or y > 2.5):
                continue
            if cls == "cabinet" and near_desk < 0.5:
                continue
            o.update(confidence=round(d["score"], 3), source=_detector_name, photo=photo, bbox=[round(v) for v in d["bbox"]])
            out.append(o)
    return out


OBJ_COLOR = {"chair": (230, 140, 60), "teacher_desk": (60, 160, 60), "cabinet": (150, 110, 80),
             "board": (40, 40, 40), "door": (180, 60, 180), "window": (220, 180, 40)}


def draw_objects(vis, cam, objs, room):
    """확인용 이미지에 책상 외 객체를 실제 크기 상자로 그린다."""
    for o in objs:
        p, s = o["pose"], o["size"]
        col = OBJ_COLOR.get(o["type"], (200, 200, 200))
        if o.get("wall"):
            if o["wall"] in ("front", "back"):
                xs, ys = [p["x"] - s["width"] / 2, p["x"] + s["width"] / 2], [p["y"], p["y"]]
            else:
                xs, ys = [p["x"], p["x"]], [p["y"] - s["width"] / 2, p["y"] + s["width"] / 2]
            z0, z1 = p["z"], p["z"] + s["height"]
            pts = np.array([[xs[0], ys[0], -z0], [xs[1], ys[1], -z0], [xs[1], ys[1], -z1], [xs[0], ys[0], -z1]])
        else:
            pts = desk_corners(p["x"], p["y"], 0.0, DeskSpec(s["width"], s["depth"], s["height"]))
        uv, z = cam.project(pts)
        if (z <= 0).any():
            continue
        if len(pts) == 4:
            cv2.polylines(vis, [uv.astype(np.int32)], True, col, 2)
        else:
            for a, b in EDGES:
                cv2.line(vis, tuple(map(int, uv[a])), tuple(map(int, uv[b])), col, 1)
        cv2.putText(vis, o["type"], tuple(map(int, uv[-1])), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1)


MAX_ROWS, MAX_COLS = 26, 30  # 행 라벨 A~Z
# 교실 가로·세로 입력 범위 (m). 저장 단계(importScanLayout)와 같다. 크면 평면도 그림(교실 × 60px)이 폭증한다
ROOM_MIN_M, ROOM_MAX_M = 3.0, 30.0


def _num(v, name: str, positive: bool = False) -> float:
    x = float(v)
    if not np.isfinite(x) or (positive and x <= 0):
        raise ValueError(f"{name} 값이 올바르지 않습니다: {v}")
    return x


def _pt(v, name: str) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError(f"{name}: [x, y] 형식이어야 합니다.")
    return [_num(v[0], name), _num(v[1], name)]


def parse_meta(meta: str, n_files: int) -> dict:
    """요청 meta 를 한 번에 검사·정리한다. 형식이 틀리면 ValueError 등 (→ 400)."""
    m = json.loads(meta)
    if not isinstance(m, dict) or not isinstance(m.get("room"), dict):
        raise ValueError("room 이 필요합니다.")
    r = m["room"]
    # 가로·세로는 둘 다 넣거나 둘 다 비운다 (비우면 사진 + 책상 규격으로 추정)
    if bool(r.get("w")) != bool(r.get("d")):
        raise ValueError("교실 가로·세로는 둘 다 입력하거나 둘 다 비워 주세요.")
    room = {"w": _num(r["w"], "교실 가로", True) if r.get("w") else None,
            "d": _num(r["d"], "교실 세로", True) if r.get("d") else None,
            "h": _num(r.get("h") or 2.8, "교실 높이", True)}
    if room["w"] is not None and not all(ROOM_MIN_M <= room[k] <= ROOM_MAX_M for k in ("w", "d")):
        raise ValueError(f"교실 가로·세로는 {ROOM_MIN_M:g}~{ROOM_MAX_M:g} m 로 입력해 주세요.")
    desk = m.get("desk") or {}
    if not isinstance(desk, dict):
        raise ValueError("desk 는 {w, d, h} 여야 합니다.")
    spec = DeskSpec(**{k: _num(desk[k], f"책상 {k}", True) for k in ("w", "d", "h") if desk.get(k)})
    photos = m.get("photos")
    if not isinstance(photos, list) or len(photos) != n_files:
        raise ValueError("사진 수와 meta.photos 수가 다릅니다.")
    out = []
    for i, pm in enumerate(photos):
        no = f"{i + 1}번 사진"
        if not isinstance(pm, dict):
            raise ValueError(f"{no}: 형식이 올바르지 않습니다.")
        corners = pm.get("corners") or []
        if not isinstance(corners, list) or len(corners) != 4:
            raise ValueError(f"{no}: 바닥 기준점(4칸, 안 보이는 것은 null)이 필요합니다.")
        size, rect, walls = pm.get("size"), pm.get("rect"), pm.get("wall_points") or []
        if not isinstance(walls, list):
            raise ValueError(f"{no}: wall_points 형식이 올바르지 않습니다.")
        out.append({
            "corners": [None if c is None else _pt(c, f"{no} 모서리") for c in corners],
            "size": None if not size else [_num(s, f"{no} 크기", True) for s in _pt(size, f"{no} 크기")],
            "rect": None if not rect or room["w"] is None else {"x": _num(rect["x"], "rect.x"), "y": _num(rect["y"], "rect.y"),
                                           "w": _num(rect["w"], "rect.w", True), "d": _num(rect["d"], "rect.d", True)},
            "wall_points": [{"uv": _pt(p["uv"], f"{no} 벽선 점"), "wall": p["wall"]} for p in walls
                            if isinstance(p, dict) and p.get("wall") in ("front", "back", "left", "right")],
        })
    template = m.get("template") or None
    if template is not None:
        if not isinstance(template, dict):
            raise ValueError("template 은 {rows, cols, pairs} 여야 합니다.")
        rows, cols = int(template.get("rows") or 0), int(template.get("cols") or 0)
        if rows <= 0 or cols <= 0:
            template = None
        else:
            if rows > MAX_ROWS or cols > MAX_COLS:
                raise ValueError(f"좌석 배치는 최대 {MAX_ROWS}행 × {MAX_COLS}석까지 입력할 수 있습니다.")
            template = {"rows": rows, "cols": cols, "pairs": bool(template.get("pairs"))}
            if room["w"] is not None and not fits_room(rows, cols, template["pairs"], spec, room):
                raise ValueError(f"{rows}행 × {cols}석은 {room['w']:g} × {room['d']:g} m 교실에 들어가지 않습니다. "
                                 "교실 크기와 좌석 배치를 확인하세요.")
    return {"room": room, "spec": spec, "photos": out, "template": template,
            "objects": bool(m.get("objects", True)), "tiled": bool(m.get("tiled", True)), "raw": m}


# 벽마다 그 위에 놓인 바닥 모서리 (앞-왼쪽 0, 앞-오른쪽 1, 뒤-오른쪽 2, 뒤-왼쪽 3)
WALL_CORNERS = {"front": (0, 1), "right": (1, 2), "back": (2, 3), "left": (3, 0)}


def ref_equations(visible: list[int], wall_names: list[str]) -> int:
    """기준점이 주는 독립된 식 수 (프런트 refsStatus 와 같은 규칙).
    모서리 1곳 = 식 2개. 벽 하나의 경계선 = 사진 속 직선이라 최대 식 2개인데, 그 벽 위의 모서리가 보이면
    직선이 이미 그만큼 정해져 있으므로 모서리 수만큼 뺀다 (두 모서리가 다 보이는 벽의 점은 정보가 없다)."""
    per_wall: dict[str, int] = {}
    for n in wall_names:
        per_wall[n] = per_wall.get(n, 0) + 1
    on_wall = lambda n: sum(k in visible for k in WALL_CORNERS[n])  # noqa: E731
    return 2 * len(visible) + sum(max(0, min(c, 2) - on_wall(n)) for n, c in per_wall.items())


def walls_seen(refs) -> set[str]:
    """보정에 쓴 기준(모서리 0/1 비율 좌표 + 벽선 점)이 닿는 벽."""
    seen = set(refs[3])
    for x, y in np.asarray(refs[1], float).reshape(-1, 2):
        seen |= {"left" if x < 0.5 else "right", "front" if y < 0.5 else "back"}
    return seen


def estimate_room(estimates: list[dict], tfs: dict, desks: list[dict], objects: list[dict], spec: DeskSpec,
                  height: float) -> dict:
    """교실 크기를 모를 때 사진들을 하나의 교실 좌표로 묶고 크기를 정한다.

    사진마다 보이는 벽만 실제 위치를 안다 (앞에서 찍으면 뒷벽·옆벽, 뒤에서 찍으면 칠판 벽·반대 옆벽).
    안 보이는 벽 쪽 크기는 사전값이라, 사진마다 원점이 다르다 → 사진 간 이동량(shifts)으로 맞춘 뒤
    원점(왼쪽 벽 x=0, 칠판 벽 y=0)은 그 벽을 본 사진에서, 오른쪽·뒷벽 위치도 그 벽을 본 사진에서 가져온다.
    tfs: 사진 간 맞춤 변환 {사진: [ax, bx, ay, by]}. desks·objects 의 좌표를 그 자리에서 옮기고 교실 크기를 돌려준다."""
    tf = {e["photo"]: tfs.get(e["photo"], [1.0, 0.0, 1.0, 0.0]) for e in estimates}

    def pick(wall, axis, value):
        vals = [tf[e["photo"]][2 * axis] * value(e) + tf[e["photo"]][2 * axis + 1] for e in estimates if wall in e["seen"]]
        return float(np.median(vals)) if vals else None

    # 원점: 왼쪽 벽·칠판 벽을 본 사진 기준 (못 봤으면 기준 사진의 원점 그대로)
    g = np.array([-(pick("left", 0, lambda e: 0.0) or 0.0), -(pick("front", 1, lambda e: 0.0) or 0.0)])
    for k in desks:
        k["x"], k["y"] = k["x"] + g[0], k["y"] + g[1]
    for o in objects:  # 책상 외 객체는 사진별 변환도 함께
        ax, bx, ay, by = tf.get(o.get("photo"), [1.0, 0.0, 1.0, 0.0])
        o["pose"]["x"], o["pose"]["y"] = round(ax * o["pose"]["x"] + bx + g[0], 3), round(ay * o["pose"]["y"] + by + g[1], 3)
    w = pick("right", 0, lambda e: e["w"])
    d = pick("back", 1, lambda e: e["d"])
    w = w + g[0] if w is not None else float(np.median([e["w"] for e in estimates]))
    d = d + g[1] if d is not None else float(np.median([e["d"] for e in estimates]))
    if desks:
        w = max(w, max(k["x"] for k in desks) + spec.w / 2 + 0.3)
        d = max(d, max(k["y"] for k in desks) + spec.d / 2 + 0.9)  # 맨 뒷줄 뒤 앉을 자리
    return {"w": round(w, 2), "d": round(d, 2), "h": height}


@app.get("/api/health")
def health():
    return {"ok": _gpu_broken is None, "model_loaded": _detector is not None, "detector": _detector_name,
            **({"gpu_error": _gpu_broken} if _gpu_broken else {})}


@app.post("/api/layout")
def layout(photos: list[UploadFile] = File(...), meta: str = Form(...)):
    t0 = time.time()
    require_gpu_ok()
    try:
        meta_ok = parse_meta(meta, len(photos))
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        raise HTTPException(400, f"meta 형식 오류: {e}")
    m, room, spec, photo_meta = meta_ok["raw"], meta_ok["room"], meta_ok["spec"], meta_ok["photos"]
    free = room["w"] is None  # 교실 크기를 모름 → 사진마다 기준점으로 모양을, 책상 규격으로 축척을 구한다
    if not photos or len(photos) > MAX_PHOTOS:
        raise HTTPException(400, f"사진은 1~{MAX_PHOTOS}장까지 올릴 수 있습니다.")

    photo_data = []
    for k, f in enumerate(photos):
        data = f.file.read(MAX_UPLOAD_BYTES + 1)
        if not data:
            raise HTTPException(400, f"{k + 1}번 사진이 비어 있습니다.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{k + 1}번 사진이 너무 큽니다 (최대 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
        photo_data.append(data)
        f.file.seek(0)

    log.info("layout 요청: 사진 %d장, 교실 %s, 책상 %s, 좌석 배치 %s", len(photos), room, spec, meta_ok["template"])
    if os.environ.get("LAYOUT_SAVE_LAST", "0") == "1":
        # 개발용: 마지막 요청(사진 + 설정)을 out/last_request 에 남겨 같은 조건으로 다시 돌려 볼 수 있게 한다
        last = Path(__file__).parent / "out" / "last_request"
        last.mkdir(parents=True, exist_ok=True)
        for old in last.iterdir():
            old.unlink()
        (last / "meta.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        for k, (f, data) in enumerate(zip(photos, photo_data)):
            (last / f"photo{k}{Path(f.filename or '').suffix or '.jpg'}").write_bytes(data)
    detector = get_detector()
    all_desks, all_objects, calibration, previews, warnings, room_est = [], [], [], [], [], []
    for i, (f, pm, data) in enumerate(zip(photos, photo_meta, photo_data)):
        no = f"{i + 1}번 사진"
        try:
            img, f_px = read_image(data)
        except Exception as e:
            raise HTTPException(400, f"{no}: 이미지를 읽을 수 없습니다 ({e})")
        h, w = img.shape[:2]
        raw_corners = pm["corners"]
        scale = np.array([1.0, 1.0])
        if pm["size"] and tuple(pm["size"]) != (w, h):
            # 브라우저와 서버가 본 크기가 다르면(축소본 등) 비율로 맞춘다
            scale = np.array([w / pm["size"][0], h / pm["size"][1]])
            log.info(f"{no}: 이미지 크기가 달라 기준점을 {scale[0]:.2f}배로 맞췄습니다.")
        corners = [None if c is None else np.asarray(c, dtype=float) * scale for c in raw_corners]
        visible = [k for k, c in enumerate(corners) if c is not None]
        wall_pts = [(np.asarray(p["uv"], dtype=float) * scale, p["wall"]) for p in pm["wall_points"]]
        # 사진 밖에 찍은 모서리는 짐작이라 틀리기 쉽다 → 남은 기준으로 충분하면 계산에서 뺀다
        inside_img = lambda c: -0.02 * w <= c[0] <= 1.02 * w and -0.02 * h <= c[1] <= 1.02 * h  # noqa: E731
        outside = [k for k in visible if not inside_img(corners[k])]
        if outside:
            left = [k for k in visible if k not in outside]
            # 벽선 점이 있으면 초점거리는 책상 크기로 정하므로(focal_from_desks) 식 6개면 된다 (교실 크기를 몰라도 같음).
            # 모서리만 있으면 초점거리를 모를 때 4점, EXIF 가 있으면 3점이 필요하다
            enough = ref_equations(left, [n for _, n in wall_pts]) >= 6 if wall_pts else len(left) >= (3 if f_px else 4)
            if enough:
                visible = left
                log.info(f"{no}: 사진 밖에 찍은 모서리 {len(outside)}곳은 위치를 알 수 없어 계산에서 뺐습니다.")
        # 교실 크기를 모르면 모서리 좌표는 가로·세로에 대한 0/1 비율
        rect = pm["rect"] or ({"x": 0, "y": 0, "w": 1, "d": 1} if free else {"x": 0, "y": 0, "w": room["w"], "d": room["d"]})
        if (ref_equations(visible, [n for _, n in wall_pts]) < 6) if wall_pts else len(visible) < 3:
            raise HTTPException(400, f"{no}: 바닥 기준이 부족합니다. 모서리 3곳 이상, 또는 두 모서리로 정해지지 않은 "
                                     "다른 벽의 경계선 점을 더 찍어 주세요.")

        # 1) 책상 검출. SAM 3 는 뒤쪽 작은 책상까지 따로 나눠 잡으므로 전체 사진 한 번,
        #    Grounding DINO 는 뒤쪽을 확대 조각으로 한 번 더
        found = None
        if _detector_name == "sam3":
            # 사진 인코딩은 한 번만: 책상 + 교탁·수납장 (+ 책상 외 객체) 프롬프트를 한꺼번에
            prompts = {"desk": (SAM3_DESK_PROMPT, 0.4), "_cabinet": (CABINET_PROMPT, CABINET_THR)}
            if meta_ok["objects"]:
                prompts.update({cls: (spec["sam3"], spec["thr"]) for cls, spec in OBJECT_CLASSES.items()})
            with _lock:
                found = detector.base.detect_many(img, prompts)
            dets = found.pop("desk")
            # 교탁·나무 수납장도 "student desk" 로 잡힌다 → SAM 3 가 따로 찾은 수납장과 겹치고 몸통이 나무색이면 뺀다
            cabinets = found.pop("_cabinet")
            n_before = len(dets)
            dets = [d for d in dets if not is_furniture(img, d, cabinets)]
        else:
            roi = far_band(corners, img.shape) if meta_ok["tiled"] else None
            with _lock:
                dets = detector.detect(img, roi) if roi else detector.base.detect(img)
            # Grounding DINO: 교실마다 책상 색이 달라(흰 상판 / 나무 상판) 같은 사진 책상들의 대다수와
            # 몸통 나무색 비율이 크게 다른 것만 뺀다
            n_before = len(dets)
            if len(dets) >= 4:
                wf = [wood_fraction(img, d) for d in dets]
                med = float(np.median(wf))
                dets = [d for d, f in zip(dets, wf) if abs(f - med) <= WOOD_OUTLIER]
        masked = bool(dets) and all(d.get("polygon") is not None for d in dets)
        n_wood = n_before - len(dets)
        masked = masked and bool(dets)
        if masked:
            # 마스크는 아랫변이 가려질 수 있어 바닥점 기준 1차 필터를 쓰지 않는다 → 중복만 정리하고 피팅 뒤에 거른다
            cands = suppress_contained([Desk(id=k, bbox=tuple(d["bbox"]), score=d["score"], foot_px=(0.0, 0.0),
                                             polygon=d["polygon"]) for k, d in enumerate(dets)])

        # 2) 카메라 위치·방향 (+ 초점거리)
        ref_err, method = 0.0, None
        try:
            if not wall_pts and not free:
                cam, f_src = camera_from_points(np.array([corners[k] for k in visible]),
                                                rect_corners(rect)[visible], (w, h), f=f_px)
                method = "manual_four_points" if len(visible) == 4 else "three_points_exif"
                ref_err = cam.reprojection_error(np.array([corners[k] for k in visible]), rect_corners(rect)[visible])
            else:
                refs = (np.array([corners[k] for k in visible]).reshape(-1, 2), rect_corners(rect)[visible],
                        np.array([p for p, _ in wall_pts]), [n for _, n in wall_pts])
                method = "corners_and_wall_lines" + ("_room_estimated" if free else "")
                known = None if free else (room["w"], room["d"])
                if wall_pts:
                    refs, dropped = drop_bad_ref(refs, (w, h), known, f_px, rect)
                    if dropped:
                        log.info(f"{no}: 다른 기준과 맞지 않는 {dropped}을(를) 빼고 계산했습니다.")
                if masked and (free or not f_px):
                    # 책상 규격으로 초점거리(모르면)와 교실 축척(크기를 모르면)을 맞춘다
                    cam, f_src, ref_err = focal_from_desks(refs, cands, spec, (w, h), known, f=f_px)
                else:
                    cam, f_src, ref_err = camera_from_refs(*refs, (w, h), known, f=f_px)
                    if free:
                        warnings.append(f"{no}: 책상을 찾지 못해 교실 크기를 카메라 높이(약 1.5 m)로만 짐작했습니다. "
                                        "교실 크기를 입력하면 정확해집니다.")
        except (ValueError, cv2.error, np.linalg.LinAlgError) as e:
            raise HTTPException(400, f"{no}: {e}")
        if not 0.5 <= cam.height <= 3.5:
            warnings.append(f"{no}: 계산된 카메라 높이가 {cam.height:.1f} m 입니다. 기준점 순서·위치를 확인하세요.")
        if f_src == "default":
            log.info(f"{no}: 초점거리를 알 수 없어 일반 휴대폰 값으로 가정했습니다. 원본 사진이면 더 정확합니다.")
        if ref_err > 8:
            warnings.append(f"{no}: 기준점이 서로 잘 맞지 않습니다 (평균 {ref_err:.0f}px). 모서리·벽 지정을 확인하세요.")
        # 이 사진에서 쓸 교실 크기: 입력값, 또는 이 사진으로 추정한 값
        proom = {"w": cam.room[0], "d": cam.room[1], "h": room["h"]} if free else room
        room_w, room_d = proom["w"], proom["d"]
        if free:
            room_est.append({"photo": i, "w": room_w, "d": room_d, "seen": walls_seen(refs)})

        # 3) 1차 필터 (바닥점 기준 위치·폭, 중복 박스) → 4) 책상 규격 직육면체 피팅
        if not masked:
            H_img_to_room = np.linalg.inv(cam.floor_to_image())
            cands, _ = run(img, dets, None, room_w, room_d, ROW_GAP, 0.3, desk_width=DESK_WIDTH,
                           bounds=(room_w, room_d), H=H_img_to_room)
        fits = [fit_desk(cam, d.bbox, spec, polygon=d.polygon) for d in cands]
        # 교실 책상은 대부분 같은 방향 → 대표 방향에서 크게 벗어난 책상은 그 방향으로 고정해 위치만 다시 맞춘다
        good = [fd["angle"] for fd in fits if fd["residual"] <= MAX_RESIDUAL]
        main_angle = float(np.median(good)) if good else 0.0
        fitted, rejected = [], []
        for d, fd in zip(cands, fits):
            if abs(fd["angle"] - main_angle) > ANGLE_SNAP:
                fd = fit_desk(cam, d.bbox, spec, theta=main_angle, polygon=d.polygon)
            inside = -0.2 <= fd["x"] <= room_w + 0.2 and -0.2 <= fd["y"] <= room_d + 0.2
            if fd["residual"] <= MAX_RESIDUAL and inside:
                x1, y1, x2, y2 = d.bbox
                edge_cut = x1 < 3 or y1 < 3 or x2 > w - 3 or y2 > h - 3
                # 위치 신뢰도: 사진 가장자리에 잘린 책상, 카메라에서 먼 책상(대각선 사진의 반대편 끝)은 원근 오차가 크다
                # → 다른 사진과 합칠 때, 행·열 중심선을 정할 때 비중을 낮춘다
                dist = float(np.hypot(fd["x"] - cam.center[0], fd["y"] - cam.center[1]))
                weight = (0.25 if edge_cut else 1.0) / (1 + (dist / 6) ** 2)
                fitted.append({**fd, "score": d.score, "photo": i, "weight": weight})
            else:
                rejected.append(d)
        all_desks += fitted

        # 5) 책상 외 객체 (의자·교탁·사물함·칠판·문·창문)
        objs = detect_objects(img, cam, detector.base, proom, fitted, i, found) if meta_ok["objects"] else []
        all_objects += objs

        vis = draw_preview(img, cam, fitted, rejected, corners, room_w, room_d, spec)
        for p, _ in wall_pts:
            cv2.drawMarker(vis, tuple(map(int, p)), (255, 80, 0), cv2.MARKER_TILTED_CROSS, 14, 2)
        draw_objects(vis, cam, objs, proom)
        cx, cy = cam.center[:2]
        calibration.append({
            "photo": i, "method": method,
            # 3점·최소 기준은 정확히 맞춰지므로 오차가 0 에 가깝다 (검증력이 없음)
            "reprojection_error_px": round(ref_err, 2),
            "focal_px": round(cam.f), "focal_source": f_src,
            "camera": {"x": round(float(cx), 2), "y": round(float(cy), 2), "z": round(cam.height, 2)},
            **({"room_estimate": {"w": round(room_w, 2), "d": round(room_d, 2)}} if free else {}),
        })
        calibration[-1]["image_size"] = [w, h]
        calibration[-1]["marker_h"] = marker_height(img, cam.K)
        previews.append({"index": i, "raw": n_before, "excluded_wood": n_wood, "kept": len(fitted), "objects": len(objs),
                         "focal_px": round(cam.f),
                         "focal_src": f_src, "camera": [round(float(cx), 2), round(float(cy), 2)],
                         "camera_h": round(cam.height, 2), "image": encode_preview(vis)})
        if not fitted:
            warnings.append(f"{no}에서 책상을 찾지 못했습니다. 기준점과 사진을 확인하세요.")

    # 기준점이 틀린 사진은 빼고 합친다 (photo_check). 괜찮은 사진이 하나도 없으면 빼지 않고 경고만 남긴다
    problems = {c["photo"]: photo_problem(c, c["image_size"], None if free else (room["w"], room["d"])) for c in calibration}
    for p in sorted(pick_photos(problems, {pv["index"]: pv["kept"] for pv in previews})):
        all_desks = [d for d in all_desks if d["photo"] != p]
        all_objects = [o for o in all_objects if o.get("photo") != p]
        room_est = [e for e in room_est if e["photo"] != p]
        calibration[p]["excluded"] = problems[p]
        # 이 사진의 다른 경고(기준점 오차·카메라 높이 등)는 아래 한 줄로 대신한다
        warnings = [x for x in warnings if not x.startswith(f"{p + 1}번 사진")]
        warnings.append(f"{p + 1}번 사진은 기준점이 맞지 않아 빼고 계산했습니다 ({problems[p]}). "
                        "모서리·벽 지정을 고치면 다시 쓸 수 있습니다.")
        log.info("%d번 사진 제외: %s", p + 1, problems[p])

    # 사진마다 보정 오차로 밀린 만큼 맞춘 뒤 합친다 (같은 책상이 두 번 세어지지 않게)
    # 좌석 배치(행·열)를 입력했으면 좌석을 정확히 행 × 열 칸으로 나눈다. 위치는 어느 쪽이든 검출 그대로
    template = meta_ok["template"]
    # 사진 간 맞춤 → 사진별 축별 변환 [ax, bx, ay, by]: 가까운 책상끼리 평행이동.
    # 교실 크기를 모르면 사진마다 원점이 수 m 다를 수 있어 넓게 훑는다
    tfs = {p: [1.0, o[0], 1.0, o[1]] for p, o in align_photos(all_desks, search=3.0 if free else 0.0).items()}
    for p, tf in tfs.items():
        calibration[p]["photo_transform"] = tf
        off, scl = np.hypot(tf[1], tf[3]), max(abs(tf[0] - 1), abs(tf[2] - 1))
        if not free and (off > 0.5 or scl > 0.1):
            warnings.append(f"{p + 1}번 사진 결과가 다른 사진과 어긋나 맞췄습니다 (이동 {off:.1f} m, 축척 {scl * 100:.0f}%). "
                            "기준점을 확인하세요.")
    tilt = desk_tilt(all_desks)
    if abs(tilt) > TILT_WARN_DEG:
        warnings.append(f"책상들이 교실 벽과 {abs(tilt):.0f}° 어긋나게 계산됐습니다. "
                        "기준점(특히 벽 지정·모서리 순서)이 맞는지 확인하세요.")
    if free:
        room = estimate_room(room_est, tfs, all_desks, all_objects, spec, room["h"])
        log.info(f"교실 크기를 사진과 책상 규격으로 추정했습니다 (약 {room['w']:.1f} × {room['d']:.1f} m). "
                        "실측 크기를 넣으면 더 정확합니다.")
        if template and not fits_room(template["rows"], template["cols"], template["pairs"], spec, room):
            warnings.append(f"{template['rows']}행 × {template['cols']}석은 추정한 교실 크기보다 커서 벽 쪽 줄이 겹칠 수 있습니다. "
                            "교실 크기를 재서 넣어 주세요.")
    try:
        twin = build_twin(merge_desks(all_desks), dedupe(all_objects), spec, room, calibration, template=template)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if template:
        missing = sum(1 for s in twin["seats"] if not s["detected"])
        if missing:
            warnings.append(f"좌석 {len(twin['seats'])}칸 중 {missing}칸은 사진에서 책상을 찾지 못해 같은 행·열 책상 위치로 채웠습니다. "
                            "배치 편집에서 확인해 주세요.")
        if twin["unplaced_detections"]:
            log.info(f"{template['rows']}행 × {template['cols']}석 칸에 들어가지 않은 책상 {len(twin['unplaced_detections'])}개는 뺐습니다.")
    seats = signull_seats(twin)
    score = float(np.mean([s["score"] for s in seats])) if seats else 0.0
    return {"seats": seats, "grid": {"rows": twin["layout"]["rows"], "cols": twin["layout"]["cols"]},
            "score": round(score, 3), "photos": previews, "twin": twin,
            "detector": _detector_name, "desk": spec.__dict__, "template": template,
            "room": room, "room_estimated": free,
            "warnings": warnings, "elapsed": round(time.time() - t0, 1)}


def parse_marker_meta(meta: str, n_files: int) -> dict:
    """마커 요청 meta 검사. 형식이 틀리면 ValueError 등 (→ 400)."""
    m = json.loads(meta)
    if not isinstance(m, dict):
        raise ValueError("meta 는 객체여야 합니다.")
    frames = m.get("frames")
    if not isinstance(frames, list) or len(frames) != n_files:
        raise ValueError("사진 수와 meta.frames 수가 다릅니다.")
    out = []
    for i, fr in enumerate(frames):
        if not isinstance(fr, dict):
            raise ValueError(f"{i + 1}번 사진: 형식이 올바르지 않습니다.")
        size = fr.get("intrinsics_size")
        out.append({
            "index": fr.get("index", i),
            "pose": pose_matrix([_num(v, "pose") for v in fr["pose"]]),
            "intrinsics": [_num(v, "intrinsics") for v in fr["intrinsics"]],
            "intrinsics_size": None if not size else tuple(int(_num(v, "intrinsics_size", True)) for v in size),
        })
    return {"frames": out, "tag_m": _num(m.get("tag_m") or TAG_M, "tag_m", True),
            "offset_m": _num(m.get("offset_m") if m.get("offset_m") is not None else OFFSET_M, "offset_m")}


@app.post("/api/markers")
def markers(photos: list[UploadFile] = File(...), meta: str = Form(...)):
    """스캔 사진(Full Dataset)에서 센서 받침 시트 마커를 찾는다 (markers.py).

    photos: 사진 1~LAYOUT_MAX_MARKER_PHOTOS 장 (HEIC·JPEG·PNG)
    meta:   {"frames": [{"index": 12, "intrinsics": [행 우선 9개], "intrinsics_size": [1920, 1440],
                         "pose": [열 우선 16개, camera → ARKit world]}],
             "tag_m": 0.12, "offset_m": 0.13}
    응답:   observations [{frame, id, sensor[x,y,z], center[x,y,z], reproj_px, side_px, view_deg, dist_m}]
            사진마다 검출 하나씩. 여러 번 나눠 보낸 결과를 모아 중앙값을 내는 건 프런트가 한다
    """
    t0 = time.time()
    if not photos or len(photos) > MAX_MARKER_PHOTOS:
        raise HTTPException(400, f"사진은 한 번에 1~{MAX_MARKER_PHOTOS}장까지 보낼 수 있습니다.")
    try:
        mm = parse_marker_meta(meta, len(photos))
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        raise HTTPException(400, f"meta 형식 오류: {e}")
    detector = make_detector()
    observations, unreadable = [], 0
    for k, (f, fr) in enumerate(zip(photos, mm["frames"])):
        data = f.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{k + 1}번 사진이 너무 큽니다 (최대 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
        try:
            gray = read_gray(data)
        except Exception:
            unreadable += 1
            continue
        K = intrinsics_matrix(fr["intrinsics"], (gray.shape[1], gray.shape[0]), fr["intrinsics_size"])
        for o in detect_frame(gray, K, fr["pose"], detector, mm["tag_m"], mm["offset_m"]):
            observations.append({"frame": fr["index"], **o})
    if unreadable == len(photos):
        raise HTTPException(400, "사진을 읽지 못했습니다. HEIC 사진이면 서버에 pillow-heif 가 설치돼 있는지 확인하세요.")
    return {"observations": observations, "photos": len(photos), "unreadable": unreadable,
            "elapsed": round(time.time() - t0, 2)}


# ── 휴대폰 영상으로 등록 (video.py, video_models.py) ──────────────────────────────
# 프런트가 영상에서 고른 프레임(JPEG)을 보내면 작업으로 돌리고(수 분 걸림), 진행 상황은 GET 으로 묻는다
# SAM 3 추적에 쓸 최대 프레임 수. 더 오면 키프레임은 남기고 고르게 골라 쓴다 (거절하지 않음).
# 프런트는 최대 120장(frames.ts MAX_FRAMES)을 보낸다. auto(기본, None) = video_frame_limit() 가 GPU·RAM 을 보고 정한다.
# 숫자를 주면 그대로 쓴다
_max_video_frames = os.environ.get("LAYOUT_MAX_VIDEO_FRAMES", "auto").strip().lower()
MAX_VIDEO_FRAMES: int | None = None if _max_video_frames == "auto" else int(_max_video_frames)
# auto 일 때. 추적 기억(inference state)이 GPU 에 있으면(16 GB 이상, offload 끔) 예전 기본값 120.
# offload 면 기억이 PC RAM 에 프레임당 약 0.3 GB 쌓인다 (2026-11-05, 물체 44개). MapAnything·사진용 SAM 3 도 RAM 에
# 있어 6·8 GB 노트북은 20~30장을 넘으면 페이징돼 프레임당 몇 분씩 걸렸다 → 가용 RAM 으로 24~60 장 사이에서 정한다
AUTO_FRAMES_GPU = 120
AUTO_FRAMES_MIN, AUTO_FRAMES_MAX = 24, 60
AUTO_FRAMES_UNKNOWN = 40  # 가용 RAM 을 못 읽을 때
TRACK_RAM_PER_FRAME = 0.3 * 2**30
TRACK_RAM_MARGIN = 2 * 2**30  # 배치 계산·운영체제·다른 앱 몫
# 한 번에 받을 수 있는 프레임 수 (업로드 상한. 대기 작업이 프레임을 통째로 들고 있으므로)
MAX_VIDEO_UPLOAD_FRAMES = int(os.environ.get("LAYOUT_MAX_VIDEO_UPLOAD_FRAMES", "360"))
MAX_KEYFRAMES = int(os.environ.get("LAYOUT_MAX_KEYFRAMES", "80"))
VIDEO_JOB_TTL = 30 * 60  # 끝난 작업 결과를 들고 있는 시간 (초)
MAX_VIDEO_QUEUE = int(os.environ.get("LAYOUT_MAX_VIDEO_QUEUE", "1"))  # 돌고 있는 작업 말고 기다릴 수 있는 작업 수
_video_jobs: dict[str, dict] = {}
_video_jobs_lock = threading.Lock()  # 요청 스레드 여럿이 동시에 넣고 지운다
_video_models: dict = {}
# 영상 작업은 GPU 를 오래 쓰므로 한 번에 하나씩
_video_lock = threading.Lock()
# 차례를 기다리는 작업이 그만뒀는지 보는 간격 (초). 그만둔 대기 작업이 프레임을 든 채 줄에 남지 않게
VIDEO_WAIT_POLL = 0.5
# 지금 _video_lock 을 잡고 도는 작업 (기다리는 작업 화면에 "이전 작업 정리 중" 을 보이려고)
_video_running: dict = {"job": None}
CLEANUP_STEP = "이전 작업 정리 중"
# 3D 재구성에 실제로 쓸 키프레임 수 상한. 더 많이 오면 고르게 골라 쓴다.
# MapAnything 은 가중치만 약 4.9 GB 라 6 GB GPU 에서는 16장(최대 6.15 GB)이 넘칠 수 있다 → 8~10 으로
RECON_VIEWS = int(os.environ.get("LAYOUT_RECON_VIEWS", "16"))
# 추적 중 GPU 메모리가 넘치면(복구 가능한 OOM) 프레임을 반으로 줄여 한 번 더 돌린다.
# 키프레임만 남기면 장면 사이가 멀어 추적이 끊기므로 키프레임 수의 2배(최소 MIN_TRACK_FRAMES)보다는 줄이지 않는다
MIN_TRACK_FRAMES = 24
# sticky CUDA 오류가 나면 프로세스를 끝낸다 (GPU 장비의 작업 스케줄러가 다시 띄운다). 0 이면 살려 두고 GPU 요청에 503
EXIT_ON_CUDA_ERROR = os.environ.get("LAYOUT_EXIT_ON_CUDA_ERROR", "1") == "1"
EXIT_DELAY = 5.0  # 화면이 작업 상태(2초마다 물음)로 오류 안내를 받아 갈 시간 (초)
# sticky CUDA 오류 내용. 생기면 이 프로세스의 GPU 는 못 쓰므로 GPU 를 쓰는 요청을 503 으로 돌려보낸다
_gpu_broken: str | None = None
GPU_BROKEN_MSG = ("GPU 메모리가 부족해 분석 서버를 다시 시작해야 합니다. 잠시 뒤 영상을 더 짧게(20~30초) 찍어 다시 시도해 주세요. "
                  "계속 안 되면 분석 서버 담당자에게 알려 주세요.")
GPU_OOM_MSG = ("GPU 메모리가 부족해 분석하지 못했습니다. 영상을 더 짧게(20~30초) 찍어 다시 시도해 주세요. "
               "계속 안 되면 분석 서버 담당자에게 LAYOUT_MAX_VIDEO_FRAMES 를 낮춰 달라고 알려 주세요.")


def require_gpu_ok():
    if _gpu_broken:
        raise HTTPException(503, GPU_BROKEN_MSG)


def mark_gpu_broken(e: BaseException):
    """sticky CUDA 오류: 이후 요청은 503, LAYOUT_EXIT_ON_CUDA_ERROR=1(기본)이면 잠시 뒤 프로세스를 끝낸다."""
    global _gpu_broken
    _gpu_broken = str(e).splitlines()[0] if str(e) else type(e).__name__
    log.critical("CUDA 컨텍스트가 망가졌습니다 (%s). 분석 서버를 다시 시작해야 합니다.", _gpu_broken)
    if EXIT_ON_CUDA_ERROR:
        log.critical("%.0f초 뒤 분석 서버를 끝냅니다 (LAYOUT_EXIT_ON_CUDA_ERROR=1).", EXIT_DELAY)
        threading.Timer(EXIT_DELAY, os._exit, (3,)).start()


def pick_recon_keys(keys: list[int]) -> list[int]:
    """3D 재구성(과 추적 결과)에 쓸 키프레임. RECON_VIEWS 보다 많으면 고르게 고른다."""
    if len(keys) <= RECON_VIEWS:
        return keys
    return [keys[round(i * (len(keys) - 1) / (RECON_VIEWS - 1))] for i in range(RECON_VIEWS)]


def pick_track_frames(n: int, keys: list[int], limit: int) -> list[int]:
    """추적에 쓸 프레임 번호 (오름차순). 키프레임은 모두 넣고, 남는 자리는 영상 전체에 고르게 채운다.
    키프레임이 limit 보다 많으면 키프레임만 쓴다."""
    if limit <= 0 or n <= limit:
        return list(range(n))
    key_set = set(keys)
    rest = [i for i in range(n) if i not in key_set]
    m = min(len(rest), max(0, limit - len(keys)))
    extra = {rest[round(i * (len(rest) - 1) / (m - 1))] for i in range(m)} if m > 1 else set(rest[:m])
    return sorted(key_set | extra)


def available_ram() -> int | None:
    """지금 쓸 수 있는 PC 메모리 (bytes). Windows·Linux 만, 못 읽으면 None (psutil 없이)."""
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                    (k, ctypes.c_ulonglong) for k in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                                      "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
            s = MemoryStatus()
            s.dwLength = ctypes.sizeof(MemoryStatus)
            return int(s.ullAvailPhys) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except Exception:  # noqa: BLE001 (상한을 못 정해도 분석은 한다)
        pass
    return None


def video_frame_limit(tracker, ram: int | None = None) -> int:
    """추적에 쓸 최대 프레임 수. LAYOUT_MAX_VIDEO_FRAMES 를 숫자로 줬으면 그대로.
    auto: 추적 기억이 GPU 에 있으면 AUTO_FRAMES_GPU, CPU 에 있으면(offload·GPU 없음)
    (가용 RAM - 여유) / 프레임당 RAM 을 AUTO_FRAMES_MIN~MAX 로 자른다. 추적 직전(다른 모델이 RAM 에 올라간 뒤)에 부른다."""
    if MAX_VIDEO_FRAMES is not None:
        return MAX_VIDEO_FRAMES
    if not getattr(tracker, "offload", False) and getattr(tracker, "device", "cuda") != "cpu":
        return AUTO_FRAMES_GPU
    if ram is None:
        ram = available_ram()
    if ram is None:
        return AUTO_FRAMES_UNKNOWN
    return int(np.clip((ram - TRACK_RAM_MARGIN) // TRACK_RAM_PER_FRAME, AUTO_FRAMES_MIN, AUTO_FRAMES_MAX))


def track_shrinking(tracker, frames: list, keys: list[int], progress=None, check=None, limit: int | None = None):
    """추적. 프레임이 limit(기본 video_frame_limit) 보다 많으면 골라 쓰고, 복구 가능한 GPU 메모리 부족이면
    GPU 를 비우고 프레임을 반으로 줄여 한 번 더 돌린다 (sticky 오류는 다시 돌려도 실패하므로 그대로 낸다).
    추적기는 넘긴 프레임 안 번호로 돌려주므로 영상 프레임 번호로 되돌린다. (tracks, 실제로 쓴 프레임 수)"""
    import traceback
    from dataclasses import replace

    from video_models import free_gpu, is_cuda_broken, is_gpu_oom
    if limit is None:
        limit = video_frame_limit(tracker)
    floor =max(MIN_TRACK_FRAMES, 2 * len(keys))
    retried = False
    while True:
        idx = pick_track_frames(len(frames), keys, limit)
        local = {f: i for i, f in enumerate(idx)}
        try:
            tracks = tracker.track([frames[i] for i in idx], {local[k] for k in keys}, progress=progress, check=check)
            return [replace(t, frame=idx[t.frame]) for t in tracks], len(idx)
        except Exception as e:
            if retried or not is_gpu_oom(e) or is_cuda_broken(e) or len(idx) <= floor:
                raise
            retried = True
            traceback.clear_frames(e.__traceback__)  # 실패한 호출의 GPU 텐서를 놓아야 비워진다
            free_gpu()
            limit = max(floor, len(idx) // 2)
            log.warning("책상 추적 중 GPU 메모리가 부족해 프레임 %d장 → %d장으로 줄여 다시 돌립니다.", len(idx), limit)


def get_video_models():
    """(추적기, 재구성 모델). 첫 영상 작업 때 불러온다 (사진 등록만 쓰는 서버는 불러오지 않음).
    지난 작업이 재구성 모델을 내렸으면(_release_recon) 빠진 것만 다시 불러온다."""
    if not ("tracker" in _video_models and "recon" in _video_models):
        from video_models import MapAnythingReconstructor, Sam3VideoTracker, reserve_gpu_memory
        reserve_gpu_memory()
        # 둘 다 불러온 뒤에 넣는다 (하나만 들어가 있으면 다음 요청이 다시 불러오지 않고 KeyError 가 난다)
        tracker = _video_models.get("tracker") or Sam3VideoTracker()
        recon = _video_models.get("recon") or MapAnythingReconstructor()
        _video_models.update(tracker=tracker, recon=recon)
    return _video_models["tracker"], _video_models["recon"]


# 영상 작업 동안 쓰지 않는 모델을 메모리에서 아예 내릴지. auto(기본) = 영상 모델을 쓸 때만 GPU 에 올리는 경우(offload, GPU 16 GB 미만)
# 6 GB 노트북(2026-11-05): 서버가 MapAnything(+DINOv2-g, CPU 에 fp32 약 5 GB)·사진용 SAM 3(약 3.4 GB)를 RAM 에 쥔 채 추적해
# private 메모리 24 GB → 페이징으로 프레임당 몇 분. 추적기만 띄우면 20장 3분 25초 (프레임당 10~12초)
VIDEO_FREE_MODELS = os.environ.get("LAYOUT_VIDEO_FREE_MODELS", "auto").strip().lower()


def free_video_models(models) -> bool:
    if VIDEO_FREE_MODELS != "auto":
        return VIDEO_FREE_MODELS == "1"
    return any(getattr(m, "offload", False) for m in models)


def _release_recon():
    """재구성이 끝나면 재구성 모델을 RAM 에서도 내린다 (다음 영상 작업 때 다시 불러온다, 수십 초)."""
    from video_models import free_gpu
    if _video_models.pop("recon", None) is not None:
        free_gpu()
        log.info("재구성 모델을 메모리에서 내렸습니다 (%s).", mem_note())


def mem_note() -> str:
    """로그용 메모리 상황: GPU 에 PyTorch 가 쥔 양과 PC 가용 RAM"""
    parts = []
    try:
        import torch
        if torch.cuda.is_available():
            parts.append(f"GPU 할당 {torch.cuda.memory_allocated() / 2**30:.2f} GB · 예약 {torch.cuda.memory_reserved() / 2**30:.2f} GB")
    except Exception:  # noqa: BLE001 (로그용)
        pass
    ram = available_ram()
    if ram is not None:
        parts.append(f"가용 RAM {ram / 2**30:.1f} GB")
    return ", ".join(parts) or "알 수 없음"


from contextlib import contextmanager  # noqa: E402 (영상 등록 부분에서만 씀)


@contextmanager
def _photo_detector_parked(models):
    """GPU 가 작아 영상 모델을 쓸 때만 올리는 경우(offload), 사진 등록용 SAM 3(약 3.4 GB)도 그동안 CPU 로 내린다.
    그동안 사진 분석은 기다린다(_lock). 6 GB GPU 에서 MapAnything(최대 6 GB)과 같이 올라가면 메모리가 넘친다.
    사진 모델을 아직 안 불렀어도 _lock 은 잡는다 (그동안 사진 요청이 SAM 3 를 GPU 에 새로 올리지 않게)."""
    if not any(getattr(m, "offload", False) for m in models):
        yield
        return
    import traceback

    from video_models import free_gpu
    with _lock:
        base = getattr(_detector, "base", None)
        model = getattr(base, "model", None)
        if model is None or _detector_name != "sam3":
            yield
            return
        # 원래 자리. 지난번에 되돌리지 못해 CPU 에 남았으면 이번에 다시 GPU 로 올린다
        home = getattr(base, "home_device", base.device)
        free_gpu()
        try:
            model.to("cpu")
        except Exception:
            _restore_photo_detector(base, model, home)
            raise
        free_gpu()
        try:
            yield
        except BaseException as e:
            # 실패한 모델 호출의 중간값(GPU 텐서)을 예외가 쥐고 있으면 비워도 안 풀린다 → 먼저 놓는다
            traceback.clear_frames(e.__traceback__)
            raise
        finally:
            free_gpu()
            _restore_photo_detector(base, model, home)


def _restore_photo_detector(base, model, home: str):
    """사진용 SAM 3 를 원래 자리로. GPU 가 모자라 실패하면 반만 올라간 채 두지 않고 CPU 로 모은다
    (사진 등록은 느려도 되고, 다음 영상 작업이 끝날 때 다시 GPU 로 올려 본다)."""
    from video_models import free_gpu
    base.home_device = home
    try:
        model.to(home)
        base.device = home
    except Exception as e:
        log.warning("사진용 SAM 3 를 %s 로 되돌리지 못해 CPU 에 둡니다: %s", home, str(e).splitlines()[0])
        model.to("cpu")
        base.device = "cpu"
        free_gpu()


@contextmanager
def _photo_detector_released():
    """영상 작업 동안 사진용 모델을 메모리에서 아예 내린다 (CPU 로 내려 두기만 하면 RAM 을 약 3.4 GB 쥔다).
    그동안 사진 분석은 기다린다(_lock). 끝나면 이어서 기다리는 영상 작업이 없을 때만 뒤에서 다시 불러 둔다
    (있으면 다음 사진 요청 때 불러온다)."""
    global _detector
    from video_models import free_gpu
    try:
        with _lock:
            if _detector is not None:
                _detector = None
                free_gpu()
                log.info("영상 작업 동안 사진용 모델(%s)을 메모리에서 내렸습니다 (%s).", _detector_name, mem_note())
            yield
    finally:
        waiting = any(j["status"] == "queued" and not j["cancel"] for j in list(_video_jobs.values()))
        if not waiting and not _gpu_broken:
            threading.Thread(target=get_detector, daemon=True).start()


class VideoCancelled(Exception):
    """화면에서 분석을 그만뒀다 (POST /api/video/{job}/cancel)"""


@contextmanager
def _video_turn(job: dict):
    """_video_lock 을 잡고 그동안 이 작업을 '도는 작업' 으로 둔다. 기다리는 중에 그만두면 바로 VideoCancelled → 스레드가 끝나 프레임 bytes 를 놓는다.
    앞 작업이 그만뒀는데 아직 돌고 있으면(메모리가 넘쳐 다음 프레임까지 수 분 걸릴 수 있음) 단계를 "이전 작업 정리 중" 으로 보인다."""
    while not _video_lock.acquire(timeout=VIDEO_WAIT_POLL):
        if job.get("cancel"):
            raise VideoCancelled()
        ahead = _video_running["job"]
        if ahead is not None and ahead.get("cancel"):
            job["step"] = CLEANUP_STEP
        elif job.get("step") == CLEANUP_STEP:
            job["step"] = "대기 중"
    _video_running["job"] = job
    try:
        yield
    finally:
        _video_running["job"] = None
        _video_lock.release()


def parse_video_meta(meta: str, n_files: int) -> dict:
    """영상 요청 meta 검사. room·desk·template 은 /api/layout 과 같은 규칙. 형식이 틀리면 ValueError 등 (→ 400)."""
    m = json.loads(meta)
    if not isinstance(m, dict):
        raise ValueError("meta 는 객체여야 합니다.")
    base = parse_meta(json.dumps({**m, "photos": []}), 0)
    keys = m.get("keyframes")
    if not isinstance(keys, list) or not keys:
        raise ValueError("keyframes 가 필요합니다.")
    keys = sorted({int(_num(k, "keyframes")) for k in keys})
    if keys[0] < 0 or keys[-1] >= n_files:
        raise ValueError("keyframes 번호가 프레임 범위를 벗어났습니다.")
    if not 3 <= len(keys) <= MAX_KEYFRAMES:
        raise ValueError(f"키프레임은 3~{MAX_KEYFRAMES}장이어야 합니다.")
    return {**base, "keyframes": keys}


@app.post("/api/video")
def video(frames: list[UploadFile] = File(...), meta: str = Form(...)):
    """휴대폰으로 교실을 돌며 찍은 영상의 프레임으로 책상 배치 찾기를 시작한다.

    frames: 영상 순서대로 연속 프레임 JPEG (초당 3~5장, 긴 변 768px 안팎, 3~LAYOUT_MAX_VIDEO_UPLOAD_FRAMES 장.
            LAYOUT_MAX_VIDEO_FRAMES 보다 많으면 고르게 골라 추적한다)
    meta:   {"keyframes": [0, 6, 12, …],                 # 3D 재구성에 쓸 프레임 (frames 안 번호, 3~LAYOUT_MAX_KEYFRAMES 개)
             "room": …, "desk": …, "template": …}        # /api/layout 과 같다
    응답:   {"job": "…"} → GET /api/video/{job}
    """
    import uuid
    require_gpu_ok()
    if not frames or not 3 <= len(frames) <= MAX_VIDEO_UPLOAD_FRAMES:
        raise HTTPException(400, f"프레임은 3~{MAX_VIDEO_UPLOAD_FRAMES}장까지 보낼 수 있습니다.")
    try:
        vm = parse_video_meta(meta, len(frames))
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        raise HTTPException(400, f"meta 형식 오류: {e}")
    data = []
    for k, f in enumerate(frames):
        b = f.file.read(MAX_UPLOAD_BYTES + 1)
        if not b:
            raise HTTPException(400, f"{k + 1}번 프레임이 비어 있습니다.")
        if len(b) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{k + 1}번 프레임이 너무 큽니다 (최대 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
        data.append(b)
    now = time.time()
    with _video_jobs_lock:
        # 끝난 작업만 끝난 시각부터 센다 (오래 기다리거나 도는 작업을 지우면 화면이 404 를 받는다)
        for old in [k for k, j in _video_jobs.items() if j.get("ended") and now - j["ended"] > VIDEO_JOB_TTL]:
            _video_jobs.pop(old, None)
        # 대기 작업은 프레임을 통째로 들고 있으므로 줄 수를 막는다
        if sum(1 for j in _video_jobs.values() if j["status"] == "queued" and not j["cancel"]) >= MAX_VIDEO_QUEUE:
            raise HTTPException(429, "다른 영상 분석이 진행 중이에요. 끝난 뒤 다시 시도해 주세요.")
        job_id = uuid.uuid4().hex
        job = {"status": "queued", "step": "대기 중", "progress": 0.0, "created": now, "ended": None,
               "cancel": False, "result": None, "error": None}
        _video_jobs[job_id] = job
    log.info("video 요청: 프레임 %d장, 키프레임 %d장, 교실 %s, 책상 %s, 좌석 배치 %s",
             len(frames), len(vm["keyframes"]), vm["room"], vm["spec"], vm["template"])
    threading.Thread(target=run_video_job, args=(job, data, vm), daemon=True).start()
    return {"job": job_id}


@app.get("/api/video/{job_id}")
def video_status(job_id: str):
    """status: queued | running | done | error. done 이면 result 가 /api/layout 응답과 같은 형식 (+ video, preview)."""
    job = _video_jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다. 서버가 다시 시작됐거나 30분이 지났습니다.")
    return {k: job[k] for k in ("status", "step", "progress", "result", "error")}


@app.post("/api/video/{job_id}/cancel")
def video_cancel(job_id: str):
    """분석 그만두기 (화면을 떠나거나 다시 분석할 때). 기다리던 작업은 바로, 도는 작업은 다음 프레임에서 멈춘다.
    본문 없는 POST 라 CORS 사전 확인이 없어 페이지를 닫을 때(keepalive)도 보낼 수 있다."""
    job = _video_jobs.get(job_id)
    if job is not None and job["status"] in ("queued", "running"):
        job["cancel"] = True
    return {"ok": True}


def run_video_job(job: dict, data: list[bytes], vm: dict, models=None):
    """작업 스레드. models = (추적기, 재구성 모델), 테스트에서 가짜를 넣는다."""
    from video import analyze_video
    t0 = time.time()

    def step(name: str, p: float):
        if job.get("cancel"):
            raise VideoCancelled()
        job.update(step=name, progress=round(p, 3))

    try:
        with _video_turn(job):  # 기다리는 동안 그만두면 바로 끝 (프레임을 든 채 줄에 남지 않음)
            step("영상 읽는 중", 0.01)
            if _gpu_broken:  # 기다리는 동안 앞 작업이 GPU 를 망가뜨렸다
                raise ValueError(GPU_BROKEN_MSG)
            job["status"] = "running"
            # 프레임은 차례가 온 뒤에 푼다 (기다리는 작업이 RGB 배열을 들고 있지 않게)
            frames = []
            for k, b in enumerate(data):
                img = cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise ValueError(f"{k + 1}번 프레임을 읽을 수 없습니다.")
                frames.append(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            if len({f.shape for f in frames}) > 1:
                raise ValueError("프레임 크기가 서로 다릅니다.")
            keys = pick_recon_keys(vm["keyframes"])
            step("모델 불러오는 중", 0.02)
            tracker, recon = models or get_video_models()
            free = free_video_models((tracker, recon))
            recon_name = recon.name
            # 사진용 SAM 3 는 영상 작업 동안 메모리에서 내리거나(free) CPU 로 내려 둔다 (offload 일 때)
            with _photo_detector_released() if free else _photo_detector_parked((recon, tracker)):
                step("카메라 위치 계산 중", 0.1)
                log.info("재구성 시작 (%s)", mem_note())
                views = recon.reconstruct([frames[k] for k in keys], keys)
                if free and models is None:
                    del recon  # 지역 변수도 놓아야 RAM 이 풀린다
                    _release_recon()
                step("책상 추적 중", 0.5)
                log.info("추적 시작 (%s)", mem_note())
                t_track = time.time()
                # 상한은 추적 직전(쓰지 않는 모델을 내린 뒤) 가용 RAM 으로 정한다
                limit = video_frame_limit(tracker)
                log.info("책상 추적 프레임 상한 %d장 (LAYOUT_MAX_VIDEO_FRAMES=%s, 가용 RAM %s)", limit,
                         MAX_VIDEO_FRAMES or "auto", f"{(available_ram() or 0) / 2**30:.1f} GB")
                tracks, n_tracked = track_shrinking(tracker, frames, keys, limit=limit,
                                                    progress=lambda p: step("책상 추적 중", 0.5 + 0.4 * p),
                                                    check=lambda: step(job["step"], job["progress"]))
                log.info("추적 끝: 프레임 %d장, %.0f초 (%s)", n_tracked, time.time() - t_track, mem_note())
        step("배치 계산 중", 0.92)
        grays = {k: cv2.cvtColor(frames[k], cv2.COLOR_RGB2GRAY) for k in keys}
        spec, template = vm["spec"], vm["template"]
        res = analyze_video(views, tracks, spec, vm["room"], grays, template)
        room, warnings = res["room"], res["warnings"]
        if n_tracked < len(frames):
            log.info("책상 추적: 프레임 %d장 중 %d장 사용", len(frames), n_tracked)
        if n_tracked < min(len(frames), limit):
            warnings.append(f"GPU 메모리가 부족해 영상 {len(frames)}장 중 {n_tracked}장으로 책상을 추적했습니다. "
                            "결과가 어긋나 보이면 배치 편집에서 확인해 주세요.")
        if template and res["room_estimated"] and not fits_room(template["rows"], template["cols"], template["pairs"], spec, room):
            warnings.append(f"{template['rows']}행 × {template['cols']}석은 추정한 교실 크기보다 커서 벽 쪽 줄이 겹칠 수 있습니다. "
                            "교실 크기를 재서 넣어 주세요.")
        twin = build_twin(res["desks"], [], spec, room, res["calibration"], template=template)
        if template:
            missing = sum(1 for s in twin["seats"] if not s["detected"])
            if missing:
                warnings.append(f"좌석 {len(twin['seats'])}칸 중 {missing}칸은 영상에서 책상을 찾지 못해 같은 행·열 책상 위치로 채웠습니다. "
                                "배치 편집에서 확인해 주세요.")
        seats = signull_seats(twin)
        score = float(np.mean([s["score"] for s in seats])) if seats else 0.0
        job["result"] = {"seats": seats, "grid": {"rows": twin["layout"]["rows"], "cols": twin["layout"]["cols"]},
                         "score": round(score, 3), "twin": twin, "detector": f"{tracker.name} + {recon_name}",
                         "desk": spec.__dict__, "template": template, "room": room,
                         "room_estimated": res["room_estimated"], "video": res["info"],
                         "preview": encode_preview(res["preview"]), "cloud": res["cloud"],
                         "extra_desks": [{k: round(d[k], 2) for k in ("x", "y", "angle")} for d in res["extra"]],
                         "sensors": res["sensors"],
                         "warnings": warnings,
                         "elapsed": round(time.time() - t0, 1)}
        job.update(status="done", step="완료", progress=1.0)
    except VideoCancelled:
        job.update(status="error", error="분석을 그만뒀습니다.")
        log.info("영상 분석을 그만뒀습니다 (%s).", job.get("step"))
    except ValueError as e:
        job.update(status="error", error=str(e))
    except Exception as e:  # 모델 미설치·GPU 메모리 부족 등
        from video_models import is_cuda_broken, is_gpu_oom
        log.exception("영상 분석 실패")
        if is_cuda_broken(e):
            mark_gpu_broken(e)
            job.update(status="error", error=GPU_BROKEN_MSG)
        elif is_gpu_oom(e):
            job.update(status="error", error=GPU_OOM_MSG)
        else:
            first = str(e).splitlines()[0] if str(e) else type(e).__name__
            job.update(status="error", error=f"영상 분석 중 오류가 났습니다: {first}")
    finally:
        # 실패한 작업의 중간값이 GPU 에 남아 다음 작업이 넘치지 않게 비운다
        job["ended"] = time.time()
        from video_models import free_gpu
        free_gpu()
        log.info("영상 작업 정리 끝 (%s)", mem_note())
