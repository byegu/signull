"""휴대폰으로 교실을 돌며 찍은 영상 → 책상 배치 (POST /api/video 의 계산 부분).

모델 결과 두 가지를 받아 기하 계산만 한다. 모델 실행은 video_models.py, 테스트는 합성 장면으로 대신한다.
  - 재구성: 키프레임마다 카메라 자세(OpenCV 축, camera → world)·렌즈·깊이. 크기는 모델 단위(대략 m, 10~25% 오차)
  - 추적: 키프레임마다 책상·칠판 마스크와 추적 번호 (같은 책상은 영상 내내 같은 번호)

처리 순서
  1) 바닥 평면: 카메라 위쪽에 가까운 방향의 가장 낮은 평면 (RANSAC)
  2) 책상 추적 번호마다 마스크 × 깊이 → 3D 점 → 바닥 위 높이
  3) 크기 보정: 센서 시트 AprilTag → 책상 상판 높이 → 교실 실측 → 모델 값 그대로
     센서 시트가 보이면 마커 번호 = 센서 번호로 센서 자리(마커 중심 +X 13 cm)도 교실 좌표로 낸다
     시트 값이 책상 높이 값과 크게 다르면(바닥만 보이는 접사는 재구성 깊이가 2배쯤 틀린다) 책상 높이 값을 쓰고,
     고른 값으로 책상이 하나도 안 남으면 다음 후보로 다시 해 본다
  4) 상판 점 → 바닥 사각형(중심·방향). 두 책상을 한 번호로 잡았으면 나누고, 다시 보여 새 번호를 받은 같은 책상은 합친다
  5) 교실 축: 책상 방향으로 축을 맞추고 칠판 쪽이 앞, 바닥 점으로 앞-왼쪽 모서리(원점)를 정한다

결과 좌표는 사진 등록과 같다: 원점 = 칠판을 바라볼 때 앞-왼쪽 바닥, x = 칠판 따라 오른쪽, y = 교실 뒤쪽 (m)
"""
from __future__ import annotations

import base64
import logging
from dataclasses import dataclass

import cv2
import numpy as np

from desk_fit import DeskSpec
from markers import OFFSET_M, TAG_M, make_detector, marker_object

log = logging.getLogger("uvicorn.error")


@dataclass
class View:
    """재구성 결과 키프레임 하나."""
    frame: int            # 영상 프레임 번호 (추적 결과와 맞추는 키)
    K: np.ndarray         # 3×3, depth 해상도 기준
    pose: np.ndarray      # 4×4, camera(OpenCV: x 오른쪽, y 아래, z 앞) → world
    depth: np.ndarray     # (H, W) 카메라 z 깊이, 0 이하 = 없음
    conf: np.ndarray | None = None
    rgb: np.ndarray | None = None  # (H, W, 3) uint8, depth 해상도 — 3D 점군 색 (없으면 높이로 칠함)


@dataclass
class Track:
    """추적 마스크 한 프레임분."""
    frame: int
    id: int
    label: str            # "desk" | "board"
    score: float
    mask: np.ndarray      # bool, 프레임 해상도 (깊이와 다르면 맞춰 줄인다)


# 바닥 후보: 카메라 위쪽과 이 각도(도) 안쪽 법선만
FLOOR_TILT = 30.0
# 상판으로 볼 높이 범위: 대표 상판 높이 아래 6 cm ~ 위 3 cm
TOP_BAND = (0.06, 0.03)
# 상판 높이가 이 범위(m) 밖이면 학생 책상이 아니다 (사물함·바닥에 잘못 잡힌 것)
DESK_TOP = (0.5, 1.0)
# 한 번호의 상판이 책상 규격의 이 배수를 넘을 때만 여러 책상으로 나눈다 (점 잡음으로 조금 커진 책상 하나는 그대로)
SPLIT_RATIO = 1.6
# 다시 보여 새 번호를 받은 같은 책상: 책상 방향 기준 폭 방향은 폭의 절반, 깊이 방향은 깊이만큼 안이면 합친다.
# 붙은 짝꿍 책상은 폭 방향으로 폭만큼 떨어져 있어 합쳐지지 않는다
MERGE_W, MERGE_D = 0.5, 1.0
# 한 번도 같은 장면에 함께 나온 적 없는 두 책상은 이 범위(폭·깊이 배수)까지 같은 책상으로 본다.
# 장면마다 재구성이 0.4~0.5 m 어긋나 같은 책상이 두 자리로 잡힌다 (103_test_6-4: 앞뒤 0.42~0.51 m, IMG_9562: 0.45 m).
# 붙은 짝꿍·마주 보는 책상은 거의 항상 한 장면에 같이 보이므로 MERGE_W·MERGE_D 로만 합친다.
UNSEEN_W, UNSEEN_D = 0.8, 1.4
# 마커 한 변이 이보다 작게 보이면 크기 기준으로 쓰지 않는다 (px)
MARKER_MIN_PX = 20.0
# 센서 시트로 잰 크기가 책상 높이로 잰 크기와 이만큼 넘게 다르면 시트 값을 버린다.
# 실제 영상(시트를 1 m 위에서 내려다본 접사 6장): 시트 0.40 · 책상 높이 0.75 → 상판이 0.39 m 로 계산돼 책상이 모두 걸러졌다
MARKER_REJECT = 0.25
# 키프레임 중 센서 시트 장면은 이 비율까지만 (나머지는 교실이 보이는 장면)
SHEET_SHARE = 0.5
# 센서 자리가 교실 밖으로 이만큼(m) 넘으면 다른 물건에 붙은 마커로 보고 뺀다 (스캔 등록 MARKER_MARGIN 과 같은 뜻)
SENSOR_MARGIN = 0.5
# 벽 찾기는 두 번: 먼저 책상·의자보다 높은 점(WALL_HIGH)으로 책상 묶음 바로 바깥(WALL_NEAR)부터 → 벽에 붙은 책상도 된다.
# 못 찾으면(창문 벽 등) 창문 아래 벽까지 넣은 점(WALL_LOW)으로, 의자를 넘어선 WALL_MARGIN 부터
WALL_HIGH = (0.9, 2.5)
WALL_LOW = (0.3, 2.5)
WALL_NEAR, WALL_MARGIN = 0.05, 0.6
# 벽 찾기 히스토그램 칸(m), 뚜렷한 봉우리 = 그 방향 최대 칸의 이 비율 이상
WALL_BIN, WALL_PEAK = 0.05, 0.2
# 추적 관측 중 상판 높이가 책상 관측 중앙값의 이 배수를 넘으면 의자 등을 잡은 것으로 보고 뺀다 (의자 등받이 ≈ 1.18배)
TRACK_TOP_MAX = 1.15
# 한 번호 안의 관측 높이가 이만큼(중앙값 대비) 넘게 벌어진 두 무리면 다른 물체 (책상 0.73 · 의자 등받이 0.86 m)
TRACK_TOP_GAP = 0.06
# 같은 책상으로 묶을 검출: 상판이 바닥에서 차지하는 칸(약 5 cm)이 작은 쪽의 이 비율 이상 겹치면
GROUP_SHARE = 0.3
# 상판 띠가 사각형 넓이의 이 비율 미만만 채운 관측은 뺀다 (멀리서 본 듬성한 점, drop_sparse)
SPARSE_FILL = 0.3
# 한 추적 번호의 관측이 이만큼(m) 넘게 떨어지면 다른 책상으로 나눈다 (split_jumps)
TRACK_JUMP = 1.0
# 묶은 상판의 긴 변이 책상 폭의 이 배수를 넘으면 다른 책상 (붙은 짝꿍 = 2배)
GROUP_MAX = 1.4
# 3D 점군: 3 cm 격자마다 점 하나, 최대 점 수 (positions int16 mm + colors uint8 → base64 약 1 MB)
CLOUD_VOXEL, CLOUD_MAX = 0.03, 80000
# 앞뒤 양쪽에 칠판이 보일 때, 작은 쪽이 큰 쪽의 이 비율 이상이면 앞쪽이 확실하지 않다고 알린다
BOARD_AMBIGUOUS = 0.6
# 교실 실측으로 잰 크기와 책상 높이로 잰 크기가 이만큼 다르면 알린다
SCALE_MISMATCH = 0.1
# 카메라가 이 범위(m) 안에서만 움직였으면 제자리에서 돈 것 → 거리 계산이 약하다
MIN_PATH = 1.0


def view_points(v: View, mask: np.ndarray | None = None, stride: int = 1, colors: bool = False):
    """키프레임 깊이 → world 점 (N×3). mask 가 있으면 그 안만 (해상도가 다르면 깊이에 맞춘다).
    colors 면 (점, 그 픽셀 색 N×3 또는 None)."""
    h, w = v.depth.shape
    ok = v.depth > 0
    if v.conf is not None and ok.any():
        ok &= v.conf >= np.quantile(v.conf[ok], 0.1)
    if mask is not None:
        if mask.shape != (h, w):
            mask = cv2.resize(mask.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST).astype(bool)
        ok &= mask
    if stride > 1:
        sub = np.zeros_like(ok)
        sub[::stride, ::stride] = True
        ok &= sub
    vs, us = np.nonzero(ok)
    z = v.depth[vs, us]
    cam = (np.linalg.inv(v.K) @ np.vstack([us, vs, np.ones_like(us)])) * z
    pts = (v.pose[:3, :3] @ cam).T + v.pose[:3, 3]
    if colors:
        return pts, None if v.rgb is None else v.rgb[vs, us]
    return pts


def camera_up(views: list[View]) -> np.ndarray:
    """카메라 위쪽(-y) 평균. 휴대폰을 대략 세워 들고 찍으면 실제 위쪽에 가깝다."""
    up = -np.mean([v.pose[:3, 1] for v in views], axis=0)
    return up / np.linalg.norm(up)


def fit_floor(views: list[View], seed: int = 0, iters: int = 400) -> tuple[np.ndarray, float]:
    """바닥 평면 (n, d): 높이 = n·p + d, 카메라 쪽이 +."""
    pts = np.concatenate([view_points(v, stride=4) for v in views])
    if len(pts) < 50:
        raise ValueError("깊이를 거의 얻지 못했어요. 영상을 다시 찍어 주세요.")
    up = camera_up(views)
    h = pts @ up
    low = np.percentile(h, 2)
    cams = np.array([v.pose[:3, 3] for v in views])
    cam_h = float(np.median(cams @ up) - low)  # 대략 카메라 높이 (모델 단위)
    if cam_h <= 0:
        raise ValueError("카메라 높이를 계산하지 못했어요. 바닥이 보이게 다시 찍어 주세요.")
    cand = pts[h < low + 0.3 * cam_h]
    tol = 0.02 * cam_h
    rng = np.random.default_rng(seed)
    best, best_n = None, 0
    cos_tilt = np.cos(np.radians(FLOOR_TILT))
    for _ in range(iters):
        a, b, c = cand[rng.choice(len(cand), 3, replace=False)]
        n = np.cross(b - a, c - a)
        if np.linalg.norm(n) < 1e-12:
            continue
        n /= np.linalg.norm(n)
        if n @ up < 0:
            n = -n
        if n @ up < cos_tilt:
            continue
        cnt = int((np.abs((cand - a) @ n) < tol).sum())
        if cnt > best_n:
            best, best_n = (n, a), cnt
    if best is None:
        raise ValueError("바닥을 찾지 못했어요. 바닥이 화면에 들어오게 다시 찍어 주세요.")
    n, a = best
    inl = cand[np.abs((cand - a) @ n) < tol]
    c = inl.mean(axis=0)
    # 3×3 공분산의 최소 고유벡터 = 법선. 전체 SVD는 N×N 행렬을 만들어 점이 많으면 매우 느리다.
    x = (inl - c).astype(np.float64)
    n = np.linalg.eigh(x.T @ x)[1][:, 0]
    if n @ up < 0:
        n = -n
    return n, float(-n @ c)


def floor_basis(n: np.ndarray) -> np.ndarray:
    """바닥 좌표축 (행: e1, e2, n). e1·e2 는 바닥 위 아무 직교 방향, (e1, e2, n) 은 오른손 좌표계."""
    e1 = np.cross(n, [1.0, 0, 0] if abs(n[0]) < 0.9 else [0, 1.0, 0])
    e1 /= np.linalg.norm(e1)
    return np.array([e1, np.cross(n, e1), n])


def to_floor(pts: np.ndarray, basis: np.ndarray, d: float) -> np.ndarray:
    """world → 바닥 좌표 (바닥 위 두 축, 높이). 크기는 world 그대로."""
    out = pts @ basis.T
    out[:, 2] += d
    return out


def marker_hits(views: list[View], grays: dict[int, np.ndarray], tag_m: float = TAG_M,
                offset_m: float = OFFSET_M) -> list[dict]:
    """센서 받침 시트 AprilTag 검출마다 크기 보정값(실제 거리 ÷ 모델 깊이)과 센서 자리 world 좌표(모델 단위).
    센서 자리는 카메라 기준 실제 위치(m)를 그 검출의 보정값으로 나눠 모델 단위로 맞춘 뒤 카메라 자세로 올린다."""
    detector, obj, out = make_detector(), marker_object(tag_m), []
    for v in views:
        gray = grays.get(v.frame)
        if gray is None:
            continue
        gh, gw = gray.shape[:2]
        dh, dw = v.depth.shape
        K = np.diag([gw / dw, gh / dh, 1.0]) @ v.K
        corners, ids, _ = detector.detectMarkers(gray)
        if ids is None:
            continue
        for c, tag_id in zip(corners, ids.ravel()):
            c = c.reshape(4, 2).astype(float)
            side = np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)])
            if side < MARKER_MIN_PX:
                continue
            ok, rvec, tvec = cv2.solvePnP(obj, c, K, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
            if not ok:
                continue
            # 마커 안쪽 깊이 중앙값 (깊이 해상도로 줄인 다각형)
            poly = np.round(c * [dw / gw, dh / gh]).astype(np.int32)
            m = np.zeros((dh, dw), np.uint8)
            cv2.fillConvexPoly(m, poly, 1)
            z = v.depth[(m > 0) & (v.depth > 0)]
            if not len(z):
                continue
            s = float(tvec.ravel()[2] / np.median(z))
            cam = (tvec.ravel() + offset_m * cv2.Rodrigues(rvec)[0][:, 0]) / s
            out.append({"id": int(tag_id), "scale": s, "sensor": v.pose[:3, :3] @ cam + v.pose[:3, 3]})
    return out


def scale_from_markers(views: list[View], grays: dict[int, np.ndarray], tag_m: float = TAG_M) -> list[float]:
    """센서 받침 시트 AprilTag: 실제 거리(solvePnP, m) ÷ 모델 깊이. 검출마다 하나."""
    return [h["scale"] for h in marker_hits(views, grays, tag_m)]


def sharpness(gray: np.ndarray, long: int = 192) -> float:
    """선명도: 긴 변 long 으로 줄인 흑백의 라플라시안 분산 (프런트 frames.ts sharpness 와 같은 값)."""
    h, w = gray.shape[:2]
    s = min(1.0, long / max(h, w))
    g = cv2.resize(gray, (max(2, round(w * s)), max(2, round(h * s))), interpolation=cv2.INTER_AREA).astype(np.float64)
    lap = 4 * g[1:-1, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:] - g[:-2, 1:-1] - g[2:, 1:-1]
    return float(lap.var())


def sheet_keyframes(grays: list[np.ndarray], count: int) -> list[int] | None:
    """센서 시트가 보이는 영상이면 3D 재구성 키프레임을 다시 고른다 → 프레임 번호(오름차순). 시트가 없으면 None.

    프런트는 구간마다 가장 선명한 프레임을 키프레임으로 고르는데, 시트 앞에서 멈춘 장면은 카펫 질감 때문에 선명도가 높아
    키프레임 절반 가까이가 바닥 접사가 된다 (실제 영상 16장 중 6장). 접사는 교실이 안 보여 재구성이 약해지므로
      - 시트 장면: 마커 번호마다 1장, 마커가 가장 작게(멀리) 보인 장면 (주변이 같이 보여 깊이가 덜 틀린다)
      - 나머지: 시트가 안 보이는 프레임을 시간 순으로 나눠 구간마다 가장 선명한 장면
    """
    if len(grays) <= count:
        return None
    detector = make_detector()
    best: dict[int, tuple[float, int]] = {}  # 마커 번호 → (한 변 px, 프레임)
    sheet = set()
    for i, g in enumerate(grays):
        corners, ids, _ = detector.detectMarkers(g)
        if ids is None:
            continue
        sheet.add(i)
        for c, tag_id in zip(corners, ids.ravel()):
            c = c.reshape(4, 2)
            side = float(np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)]))
            if side >= MARKER_MIN_PX and (int(tag_id) not in best or side < best[int(tag_id)][0]):
                best[int(tag_id)] = (side, i)
    if not best:
        return None
    picked = sorted({i for _, i in best.values()})
    cap = max(1, int(count * SHEET_SHARE))
    if len(picked) > cap:
        picked = [picked[int(k)] for k in np.linspace(0, len(picked) - 1, cap).round()]
    # 시트가 안 보이는 프레임부터 채우고, 그래도 모자라면(시트가 거의 내내 보이는 영상) 남은 시트 프레임으로 채워
    # 언제나 count 장을 돌려준다 (재구성은 3장 이상 필요)
    for pool in ([i for i in range(len(grays)) if i not in sheet],
                 [i for i in range(len(grays)) if i in sheet and i not in picked]):
        m = min(len(pool), count - len(picked))
        for k in range(m):
            seg = pool[k * len(pool) // m:(k + 1) * len(pool) // m]
            picked.append(max(seg, key=lambda i: sharpness(grays[i])))
    return sorted(set(picked))


def sensor_positions(hits: list[dict], basis: np.ndarray, d: float, scale: float, to_room: np.ndarray,
                     lo: np.ndarray, room: dict, warnings: list[str]) -> list[dict]:
    """마커별 센서 자리 → 교실 좌표 (x, y, 바닥 위 높이 m). 검출들의 축별 중앙값, 흩어짐은 중앙값까지 거리의 중앙값."""
    out = []
    for tag_id in sorted({h["id"] for h in hits}):
        q = to_floor(np.array([h["sensor"] for h in hits if h["id"] == tag_id]), basis, d) * scale
        p = np.c_[q[:, :2] @ to_room.T - lo, q[:, 2]]
        x, y, h = np.median(p, axis=0)
        if not (-SENSOR_MARGIN <= x <= room["w"] + SENSOR_MARGIN and -SENSOR_MARGIN <= y <= room["d"] + SENSOR_MARGIN):
            warnings.append(f"마커 {tag_id}번이 교실 밖에 있어 센서 위치로 쓰지 않았어요")
            continue
        spread = float(np.median(np.linalg.norm(p - [x, y, h], axis=1)))
        out.append({"id": tag_id, "x": round(float(np.clip(x, 0, room["w"])), 2),
                    "y": round(float(np.clip(y, 0, room["d"])), 2), "h": round(float(max(h, 0.0)), 2),
                    "detections": len(p), "spread_cm": round(spread * 100, 1)})
    return out


def desk_rect(xy: np.ndarray) -> tuple[np.ndarray, float, float, np.ndarray]:
    """상판 점 → 사각형 (중심, 긴 변, 짧은 변, 긴 변 방향 단위벡터).
    방향은 최소 사각형으로, 길이·중심은 그 두 축 위 3~97% 범위로 잰다 (점 잡음·튀는 점에 덜 부풀게)."""
    box = cv2.boxPoints(cv2.minAreaRect(xy.astype(np.float32))).astype(float)
    e0, e1 = box[1] - box[0], box[2] - box[1]
    if np.linalg.norm(e0) < np.linalg.norm(e1):
        e0 = e1
    a = e0 / (np.linalg.norm(e0) + 1e-12)
    b = np.array([-a[1], a[0]])
    (a_lo, a_hi), (b_lo, b_hi) = np.percentile(xy @ a, [3, 97]), np.percentile(xy @ b, [3, 97])
    center = a * (a_lo + a_hi) / 2 + b * (b_lo + b_hi) / 2
    long, short = a_hi - a_lo, b_hi - b_lo
    if short > long:
        long, short, a = short, long, b
    return center, float(long), float(short), a


def split_rect(center, long, short, axis, spec: DeskSpec) -> list[np.ndarray]:
    """두 책상 이상을 한 번호로 잡았으면(붙은 짝꿍·모둠) 책상 규격으로 나눈 중심들.
    규격의 SPLIT_RATIO 배를 넘는 방향만 나눈다 (잡음으로 조금 커진 책상 하나는 그대로)."""
    nl = max(1, round(long / spec.w)) if long > SPLIT_RATIO * spec.w else 1
    ns = max(1, round(short / spec.d)) if short > SPLIT_RATIO * spec.d else 1
    perp = np.array([-axis[1], axis[0]])
    return [center + (i - (nl - 1) / 2) * (long / nl) * axis + (j - (ns - 1) / 2) * (short / ns) * perp
            for i in range(nl) for j in range(ns)]


def merge_close(items: list[dict], spec: DeskSpec) -> list[dict]:
    """같은 책상끼리 점 수로 가중 평균. 점이 많은(잘 보인) 것부터.
    책상 방향 기준 폭 방향 MERGE_W × 폭, 깊이 방향 MERGE_D × 깊이 안이면 같은 책상 (붙은 짝꿍은 폭만큼 떨어져 있어 따로).
    두 책상이 한 번도 같은 장면에 나온 적 없으면(item["frames"]) UNSEEN_W·UNSEEN_D 까지 넓혀 같은 책상으로 본다."""
    def same(o, it):
        dv = o["c"] - it["c"]
        ax = o["axis"]
        along, across = abs(dv @ ax), abs(dv @ np.array([-ax[1], ax[0]]))
        if along < MERGE_W * spec.w and across < MERGE_D * spec.d:
            return True
        apart = o.get("frames") is not None and it.get("frames") is not None and not (o["frames"] & it["frames"])
        return apart and along < UNSEEN_W * spec.w and across < UNSEEN_D * spec.d

    out: list[dict] = []
    for it in sorted(items, key=lambda q: -q["n"]):
        near = [o for o in out if same(o, it)]
        if near:
            o = min(near, key=lambda q: np.linalg.norm(q["c"] - it["c"]))
            w = o["n"] + it["n"]
            o["c"] = (o["c"] * o["n"] + it["c"] * it["n"]) / w
            o["score"] = max(o["score"], it["score"])
            o["n"], o["tracks"] = w, o["tracks"] | it["tracks"]
            if o.get("frames") is not None and it.get("frames") is not None:
                o["frames"] = o["frames"] | it["frames"]
        else:
            out.append({**it, "tracks": set(it["tracks"])})
    return out


def drop_off_desk(obs: dict) -> dict:
    """추적 번호마다 장면별 관측 [(장면, 점수, 점)] 중 책상이 아닌 물체를 잡은 관측을 뺀다. 바닥 좌표, 모델 단위.

    SAM 3 영상 추적은 도중에 번호를 옆 의자로 옮겨 붙이기도 한다 (실제 영상: 책상 → 사무용 의자, 상판 높이 0.73 → 0.86).
    그대로 두면 책상과 의자 점을 감싼 비스듬한 사각형이 책상(길면 나뉘어 두 자리)이 된다.
    - 관측의 상판 높이가 모든 책상 관측 중앙값의 TRACK_TOP_MAX 배를 넘으면(의자 등받이 ≈ 1.18배) 뺀다
    - 한 번호 안의 관측 높이가 TRACK_TOP_GAP(중앙값 대비) 넘게 벌어진 두 무리로 갈리면, 책상 높이(중앙값)에 가까운
      무리만 남긴다. 의자를 비스듬히·일부만 본 장면은 높이가 덜 높게 잡혀 첫 기준을 빠져나가기 때문
    낮은 쪽은 빼지 않는다: 비스듬히·멀리서 본 책상은 상판이 낮게 잡히기도 해서, 빼면 벽 쪽 책상 줄이 흐트러졌다.
    위치가 튀는 관측을 나누는 것도 시험했지만 장면마다 재구성이 조금씩 어긋나(같은 책상도 0.4 m 안팎) 진짜 책상이 흩어졌다.
    """
    def top(p):
        return float(np.percentile(p[:, 2], 90))

    heights = [top(p) for ob in obs.values() for _, _, p in ob]
    heights = [h for h in heights if h > 0]
    if not heights:
        return obs
    unit = float(np.median(heights))
    out = {}
    for k, ob in obs.items():
        hs = [(top(p), o) for o in ob for p in (o[2],)]
        hs = sorted([(h, o) for h, o in hs if h <= TRACK_TOP_MAX * unit], key=lambda x: x[0])
        if len(hs) >= 2:
            gaps = np.diff([h for h, _ in hs])
            i = int(np.argmax(gaps))
            if gaps[i] > TRACK_TOP_GAP * unit:
                low, high = hs[:i + 1], hs[i + 1:]
                hs = min((low, high), key=lambda g: abs(np.median([h for h, _ in g]) - unit))
        if hs:
            out[k] = [o for _, o in hs]
    return out


def _top_xy(p: np.ndarray, unit: float) -> np.ndarray:
    """관측 점 → 상판 띠(90% 높이 아래 0.1·위 0.05 × 책상 높이)의 바닥 xy."""
    top = np.percentile(p[:, 2], 90)
    return p[(p[:, 2] >= top - 0.1 * unit) & (p[:, 2] <= top + 0.05 * unit)][:, :2]


def _desk_unit(obs: dict) -> float | None:
    heights = [float(np.percentile(p[:, 2], 90)) for ob in obs.values() for _, _, p in ob if len(p)]
    heights = [h for h in heights if h > 0]
    return float(np.median(heights)) if heights else None


def drop_sparse(obs: dict, spec: DeskSpec) -> dict:
    """멀리서·비스듬히 본 책상은 상판 점이 듬성듬성 넓게 흩어진다 (IMG_9562: 3.4 m 넘게 떨어진 관측, 채움 0.17~0.27).
    그런 관측으로 사각형을 만들면 책상보다 훨씬 커져 split_rect 가 가짜 책상 여러 개로 나눈다.
    상판 띠가 사각형 넓이(5 cm 칸)의 SPARSE_FILL 미만만 채우면서 사각형이 나눌 만큼 크면(split_rect 기준) 뺀다.
    책상 크기의 듬성한 관측(해상도가 낮거나 조금 먼 책상)은 남긴다. 같은 책상을 가까이서 본 관측도 남는다."""
    unit = _desk_unit(obs)
    if unit is None:
        return obs
    cell = 0.05 / spec.h * unit
    big_w, big_d = SPLIT_RATIO * spec.w / spec.h * unit, SPLIT_RATIO * spec.d / spec.h * unit
    out = {}
    for k, ob in obs.items():
        keep = []
        for o in ob:
            xy = _top_xy(o[2], unit)
            if len(xy) < 10:
                keep.append(o)
                continue
            _, long, short, _ = desk_rect(xy)
            cells = len(set(map(tuple, np.floor(xy / cell).astype(np.int64))))
            if cells >= SPARSE_FILL * long * short / cell ** 2 or (long <= big_w and short <= big_d):
                keep.append(o)
        if keep:
            out[k] = keep
    return out


def split_jumps(obs: dict, spec: DeskSpec) -> dict:
    """SAM 3 는 추적 번호를 다른 책상으로 옮겨 붙이기도 한다 (IMG_9562: 같은 번호가 장면에 따라 1.8 m·4.6 m 떨어진 책상).
    번호대로 점을 합치면 두 책상을 감싼 큰 사각형이 되어 엉뚱한 자리에 나뉜 책상이 생긴다.
    한 번호의 관측 상판 중심이 서로 TRACK_JUMP(m) 넘게 떨어진 무리로 갈리면 다른 책상으로 나눈다 → (번호, 무리) 키.
    같은 책상의 장면 간 어긋남(약 0.4 m)보다 충분히 커서 진짜 책상은 나뉘지 않고, 나뉜 것도 group_detections 가 상판 겹침으로 다시 묶는다."""
    unit = _desk_unit(obs)
    if unit is None:
        return obs
    jump = TRACK_JUMP / spec.h * unit
    out = {}
    for k, ob in obs.items():
        centers = []
        for o in ob:
            xy = _top_xy(o[2], unit)
            centers.append(xy.mean(axis=0) if len(xy) else o[2][:, :2].mean(axis=0))
        label = list(range(len(ob)))  # 단일 연결로 무리 짓기

        def root(i):
            while label[i] != i:
                i = label[i]
            return i

        for i in range(len(ob)):
            for j in range(i + 1, len(ob)):
                if np.linalg.norm(centers[i] - centers[j]) <= jump:
                    label[root(j)] = root(i)
        roots = sorted({root(i) for i in range(len(ob))})
        if len(roots) == 1:
            out[k] = ob
            continue
        for n, r in enumerate(roots):
            out[(k, n)] = [o for i, o in enumerate(ob) if root(i) == r]
    return out


def group_detections(desk_pts: dict, frames: dict, spec: DeskSpec) -> dict[int, list]:
    """같은 책상의 검출(번호)끼리 묶는다 → {묶음 번호: [검출 번호]}. 바닥 좌표, 모델 단위 점.

    추적은 화면 밖으로 나갔다가 다시 보인 책상에 새 번호를 준다. 한 장면에서는 책상 일부만 보이기도 한다.
    두 검출(묶음)의 상판이 바닥에서 차지하는 칸이 작은 쪽의 GROUP_SHARE 이상 겹치면 같은 책상으로 묶되,
      - 같은 장면에 함께 나온 것은 묶지 않는다 (SAM 3 는 한 장면에서 책상마다 따로 잡는다 → 붙은 짝꿍도 따로)
      - 묶었을 때 긴 변이 책상 폭의 GROUP_MAX 배를 넘으면 묶지 않는다
    """
    keys = list(desk_pts)
    if len(keys) < 2:
        return {k: [k] for k in keys}
    tops = {k: np.percentile(p[:, 2], 90) for k, p in desk_pts.items()}
    unit = float(np.median([t for t in tops.values() if t > 0] or [1.0]))  # ≈ 책상 높이 (모델 단위)
    cell = 0.07 * unit  # ≈ 5 cm
    cells = {}
    for k, p in desk_pts.items():
        top = p[(p[:, 2] >= tops[k] - 0.1 * unit) & (p[:, 2] <= tops[k] + 0.05 * unit)]
        cells[k] = set(map(tuple, np.floor(top[:, :2] / cell).astype(np.int64)))
    owners: dict[tuple, list] = {}
    for k, cs in cells.items():
        for c in cs:
            owners.setdefault(c, []).append(k)
    shared: dict[tuple, int] = {}
    for ks in owners.values():
        for i in range(len(ks)):
            for j in range(i + 1, len(ks)):
                pair = (ks[i], ks[j]) if str(ks[i]) < str(ks[j]) else (ks[j], ks[i])
                shared[pair] = shared.get(pair, 0) + 1

    parent = {k: k for k in keys}
    group = {k: {"members": {k}, "cells": set(cells[k]), "frames": set(frames[k])} for k in keys}
    limit = GROUP_MAX * spec.w / spec.h * unit  # 책상 폭 (모델 단위, 높이 비율로 환산)

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def long_side(cs) -> float:
        xy = np.array(list(cs), np.float32) * cell
        return max(cv2.minAreaRect(xy)[1]) + cell if len(xy) >= 3 else cell

    # 많이 겹치는 쌍부터
    for (a, b), n in sorted(shared.items(), key=lambda kv: -kv[1]):
        ra, rb = root(a), root(b)
        if ra == rb or n < GROUP_SHARE * max(1, min(len(cells[a]), len(cells[b]))):
            continue
        ga, gb = group[ra], group[rb]
        if ga["frames"] & gb["frames"] or long_side(ga["cells"] | gb["cells"]) > limit:
            continue
        parent[ra] = rb
        gb["members"] |= ga["members"]
        gb["cells"] |= ga["cells"]
        gb["frames"] |= ga["frames"]
        del group[ra]
    return {i: sorted(g["members"], key=str) for i, g in enumerate(group.values())}


def desk_axes(desks: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    """책상 긴 변(폭)은 칠판과 나란하다 → (칠판 쪽 후보 방향(부호 미정), 책상 묶음 중심). 바닥 좌표."""
    ang = np.array([np.arctan2(d["axis"][1], d["axis"][0]) for d in desks])
    w = np.array([d["n"] for d in desks], float)
    a = np.arctan2((w * np.sin(4 * ang)).sum(), (w * np.cos(4 * ang)).sum()) / 4
    d0, d1 = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    # 긴 변이 d0 쪽인 책상이 많으면 칠판은 d1 방향(±)
    along0 = sum(abs(d["axis"] @ d0) > abs(d["axis"] @ d1) for d in desks)
    return (d1 if along0 >= len(desks) / 2 else d0), np.mean([d["c"] for d in desks], axis=0)


def choose_front(fwd: np.ndarray, center: np.ndarray, boards: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray | None, bool]:
    """칠판 추적 번호별 점(바닥 좌표 m) → (칠판을 바라보는 방향, 앞 칠판 위치, 앞뒤가 애매한지).

    번호마다 따로 본다: 뒤 벽 게시판·뒤칠판이 같이 잡혀도 섞지 않는다. 옆 벽에 붙은 것은 뺀다.
    앞뒤 중 점이 많은 쪽이 앞, 다른 쪽도 BOARD_AMBIGUOUS 이상이면 애매하다고 알린다.
    """
    perp = np.array([-fwd[1], fwd[0]])
    side: dict[int, list[np.ndarray]] = {1: [], -1: []}
    for p in boards:
        c = np.median(p, axis=0) - center
        if abs(c @ fwd) <= abs(c @ perp):
            continue
        side[1 if c @ fwd > 0 else -1].append(p)
    count = {s: sum(len(p) for p in ps) for s, ps in side.items()}
    if not count[1] and not count[-1]:
        return fwd, None, False
    s = 1 if count[1] >= count[-1] else -1
    main = max(side[s], key=len)
    return s * fwd, np.median(main, axis=0), count[-s] >= BOARD_AMBIGUOUS * count[s]


def wall_bounds(vals: np.ndarray, lo: float, hi: float, margin: float = WALL_MARGIN) -> tuple[float | None, float | None]:
    """한 축 위 벽 높이 점 좌표 → (안쪽 벽, 바깥쪽 벽). 책상 묶음 [lo, hi] 바깥 margin 부터 바깥으로 가며
    처음 나오는 뚜렷한 봉우리. 창문 너머 점은 벽보다 멀리 있어 첫 봉우리만 쓰면 빠진다. 못 찾으면 None."""
    def first(dist: np.ndarray) -> float | None:
        if len(dist) < 30:
            return None
        hist, edges = np.histogram(dist, bins=np.arange(0, dist.max() + 2 * WALL_BIN, WALL_BIN))
        idx = np.nonzero(hist >= max(15, WALL_PEAK * hist.max()))[0]
        if not len(idx):
            return None
        # 깊이 잡음으로 벽 봉우리가 퍼지면 첫 칸은 봉우리 앞자락이다 → 0.4 m 안 가장 높은 칸으로 옮겨 그 둘레 중앙값
        k = idx[0]
        k += int(np.argmax(hist[k:k + int(round(0.4 / WALL_BIN)) + 1]))
        mid = (edges[k] + edges[k + 1]) / 2
        near = dist[np.abs(dist - mid) < 0.15]
        return float(np.median(near))

    a, b = lo - margin, hi + margin
    d_lo, d_hi = first(a - vals[vals < a]), first(vals[vals > b] - b)
    return (None if d_lo is None else a - d_lo), (None if d_hi is None else b + d_hi)


def _groups(vals: np.ndarray, gap: float) -> int:
    """1차원 값들을 gap 보다 넓게 벌어진 곳에서 끊었을 때 묶음 수 (행·열 개수 세기)."""
    v = np.sort(vals)
    return int(1 + (np.diff(v) > gap).sum()) if len(v) else 0


def _split_widest(vals: np.ndarray, k: int, min_gap: float) -> np.ndarray | None:
    """1차원 값들을 가장 넓은 틈 k − 1 곳에서 끊어 k 묶음 번호(작은 값부터 0)로. 끊는 틈이 min_gap 보다 좁으면 None."""
    if k <= 1:
        return np.zeros(len(vals), int)
    if len(vals) < k:
        return None
    order = np.argsort(vals, kind="stable")
    gaps = np.diff(vals[order])
    cuts = np.sort(np.argsort(gaps, kind="stable")[-(k - 1):])
    if gaps[cuts].min() < min_gap:
        return None
    lab = np.zeros(len(vals), int)
    for c in cuts:
        lab[c + 1:] += 1
    out = np.empty(len(vals), int)
    out[order] = lab
    return out


def pick_template_cells(desks: list[dict], template: dict, spec: DeskSpec) -> tuple[list[dict], list[dict]] | None:
    """좌석 배치(행 × 열)에 맞는 책상 묶음을 칸 기준으로 고른다 → (좌석 책상, 바깥 책상). 칸으로 못 나누면 None.

    책상 좌표로 만들 수 있는 직사각형마다 안쪽 책상을 가장 넓은 틈에서 행 × 열 칸으로 나누고
    ① 빈 칸이 가장 적고 ② 한 칸에 둘 이상 잡힌 중복이 가장 적고 ③ 가장 작은 것을 고른다.
    한 칸의 중복은 그 행·열 중앙에 가장 가까운 책상 하나만 남기고 버린다 (같은 책상을 두 번 잡은 것이라 바깥 책상도 아님)."""
    rows, cols = template["rows"], template["cols"]
    n = rows * cols
    xy = np.array([[d["x"], d["y"]] for d in desks])
    xs, ys = np.unique(xy[:, 0]), np.unique(xy[:, 1])
    best, best_key = None, None
    for i, x0 in enumerate(xs):
        for x1 in xs[i:]:
            in_x = (xy[:, 0] >= x0 - 1e-6) & (xy[:, 0] <= x1 + 1e-6)
            if in_x.sum() < n / 2:
                continue
            for j, y0 in enumerate(ys):
                for y1 in ys[j:]:
                    inside = np.nonzero(in_x & (xy[:, 1] >= y0 - 1e-6) & (xy[:, 1] <= y1 + 1e-6))[0]
                    if not n / 2 <= len(inside) <= 2 * n:
                        continue
                    r = _split_widest(xy[inside, 1], rows, spec.d / 2)
                    c = _split_widest(xy[inside, 0], cols, spec.w / 2)
                    if r is None or c is None:
                        continue
                    filled = len(set(zip(r.tolist(), c.tolist())))
                    key = (n - filled, len(inside) - filled, (x1 - x0) * (y1 - y0))
                    if best_key is None or key < best_key:
                        best, best_key = (inside, r, c), key
    if best is None:
        return None
    inside, r, c = best
    pts = xy[inside]
    row_y = {k: float(np.median(pts[r == k, 1])) for k in set(r.tolist())}
    col_x = {k: float(np.median(pts[c == k, 0])) for k in set(c.tolist())}
    keep: dict[tuple[int, int], tuple[int, float]] = {}
    for idx, rk, ck in zip(inside.tolist(), r.tolist(), c.tolist()):
        dist = abs(xy[idx, 0] - col_x[ck]) + abs(xy[idx, 1] - row_y[rk])
        if (rk, ck) not in keep or dist < keep[(rk, ck)][1]:
            keep[(rk, ck)] = (idx, dist)
    seats = sorted(idx for idx, _ in keep.values())
    in_block = set(inside.tolist())
    return [desks[i] for i in seats], [d for i, d in enumerate(desks) if i not in in_block]


def pick_template_block(desks: list[dict], template: dict, spec: DeskSpec) -> tuple[list[dict], list[dict]] | None:
    """좌석 배치(행 × 열)를 넣었을 때, 그에 맞는 책상 묶음만 좌석으로 쓴다 → (묶음 안, 밖). 맞는 묶음이 없으면 None.

    영상은 교실 전체를 훑어 벽 쪽 책상·교탁·보조 책상까지 책상으로 잡는다. 이것까지 행 × 열 격자에 넣으면
    격자가 끌려가 좌석 책상이 칸에 못 들어간다. 책상 좌표로 만들 수 있는 모든 직사각형 중
    ① 책상 수가 행 × 열에 가장 가깝고 ② 행·열 묶음 수가 맞고 ③ 가장 작은 것을 고른다.

    같은 책상이 둘로 잡힌 중복이 있으면 좌석 묶음의 책상 수가 행 × 열보다 많아져 위 기준으로는 고를 수 없다
    (IMG_9562: 가운데 3 × 3 에 중복 2개 → 11개라 빠지고, 앞쪽 벽 책상이 섞인 9개 묶음을 골랐다).
    그래서 먼저 칸 기준으로 고른다 (pick_template_cells). 칸으로 나눌 수 있는 묶음이 없을 때만 위 기준을 쓴다.
    """
    n = template["rows"] * template["cols"]
    if len(desks) <= n:
        return None
    by_cells = pick_template_cells(desks, template, spec)
    if by_cells is not None:
        return by_cells
    xy = np.array([[d["x"], d["y"]] for d in desks])
    xs, ys = np.unique(xy[:, 0]), np.unique(xy[:, 1])
    best, best_key = None, None
    for i, x0 in enumerate(xs):
        for x1 in xs[i:]:
            in_x = (xy[:, 0] >= x0 - 1e-6) & (xy[:, 0] <= x1 + 1e-6)
            if in_x.sum() < n / 2:
                continue
            for j, y0 in enumerate(ys):
                for y1 in ys[j:]:
                    inside = in_x & (xy[:, 1] >= y0 - 1e-6) & (xy[:, 1] <= y1 + 1e-6)
                    cnt = int(inside.sum())
                    if cnt < n / 2 or cnt > n:
                        continue
                    shape = (abs(_groups(xy[inside, 1], spec.d / 2) - template["rows"])
                             + abs(_groups(xy[inside, 0], spec.w / 2) - template["cols"]))
                    key = (n - cnt, shape, (x1 - x0) * (y1 - y0))
                    if best_key is None or key < best_key:
                        best, best_key = inside, key
    if best is None:
        return None
    return [d for d, k in zip(desks, best) if k], [d for d, k in zip(desks, best) if not k]


def analyze_video(views: list[View], tracks: list[Track], spec: DeskSpec, room: dict,
                  grays: dict[int, np.ndarray] | None = None, template: dict | None = None) -> dict:
    """키프레임 재구성 + 추적 마스크 → 교실 좌표 책상 목록·교실 크기·확인용 정보.

    room = {"w", "d", "h"} (w·d 는 None 이면 영상으로 추정). 책상 dict 는 build_twin 입력 형식.
    template = {"rows", "cols", "pairs"} 를 주면 그에 맞는 책상 묶음만 좌석 책상으로 돌려준다 (나머지는 extra).
    """
    if len(views) < 3:
        raise ValueError("영상에서 쓸 수 있는 장면이 너무 적어요. 30초 이상 천천히 찍어 주세요.")
    warnings: list[str] = []
    by_frame = {v.frame: v for v in views}
    n, d = fit_floor(views)
    basis = floor_basis(n)

    # 1) 추적 번호마다 3D 점 (바닥 좌표, 모델 단위). 마스크 가장자리는 뒤 배경 깊이가 섞이므로 한 칸 깎는다
    kernel = np.ones((3, 3), np.uint8)
    pts: dict[int, list[np.ndarray]] = {}
    meta: dict[int, dict] = {}
    obs: dict[int, list[tuple[int, float, np.ndarray]]] = {}  # 책상 번호 → [(장면, 점수, 점)]
    for t in tracks:
        v = by_frame.get(t.frame)
        if v is None:
            continue
        m = t.mask
        if m.sum() > 200:
            m = cv2.erode(m.astype(np.uint8), kernel).astype(bool)
        p = view_points(v, m)
        if len(p) < 10:
            continue
        if t.label == "desk":
            obs.setdefault(t.id, []).append((t.frame, t.score, to_floor(p, basis, d)))
            continue
        pts.setdefault(t.id, []).append(to_floor(p, basis, d))
        meta.setdefault(t.id, {"label": t.label, "scores": [], "frames": set()})
    # 추적이 도중에 옆 의자로 옮겨 간 관측은 뺀다 (상판 높이가 책상보다 눈에 띄게 높음)
    desk_pts = {}
    # 듬성한(멀리서 본) 관측을 빼고, 다른 책상으로 옮겨 간 번호는 나눈다
    for k, ob in split_jumps(drop_sparse(drop_off_desk(obs), spec), spec).items():
        desk_pts[k] = np.concatenate([p for _, _, p in ob])
        meta[k] = {"label": "desk", "scores": [sc for _, sc, _ in ob], "frames": {f for f, _, _ in ob}}
    # 같은 책상 묶기 (추적 번호가 같으면 이미 한 검출, 다시 보여 새 번호를 받은 책상은 상판 자리로 묶는다)
    groups = group_detections(desk_pts, {k: meta[k]["frames"] for k in desk_pts}, spec)
    for g, members in groups.items():
        meta[("desk", g)] = {"label": "desk", "scores": [x for m in members for x in meta[m]["scores"]],
                             "frames": set().union(*[meta[m]["frames"] for m in members])}
    desk_pts = {("desk", g): np.concatenate([desk_pts[m] for m in members]) for g, members in groups.items()}
    board_pts = [np.concatenate(v)[:, :2] for k, v in pts.items() if meta[k]["label"] == "board"]
    tops = {k: float(np.percentile(p[:, 2], 90)) for k, p in desk_pts.items()}
    scene_pts = np.concatenate([to_floor(view_points(v, stride=4), basis, d) for v in views])
    cams = to_floor(np.array([v.pose[:3, 3] for v in views]), basis, d)

    def rects(s: float) -> list[dict]:
        """크기 s(모델 단위 → m)로 책상 상판 사각형 → 나누기 → 같은 책상 합치기. 바닥 좌표 m."""
        out = []
        for k, p in desk_pts.items():
            top = tops[k] * s
            if not DESK_TOP[0] <= top <= DESK_TOP[1]:
                continue
            q = p * s
            sel = (q[:, 2] >= top - TOP_BAND[0]) & (q[:, 2] <= top + TOP_BAND[1])
            if sel.sum() < 10:
                continue
            c, long, short, axis = desk_rect(q[sel, :2])
            parts = split_rect(c, long, short, axis, spec)
            for c2 in parts:
                out.append({"c": c2, "axis": axis, "n": int(sel.sum()) / len(parts),
                            "score": float(np.mean(meta[k]["scores"])), "tracks": {k}, "frames": meta[k]["frames"]})
        return merge_close(out, spec)

    def place(s: float) -> dict:
        """크기 s 로 책상·교실 축·앞쪽·벽을 정한다. 좌표는 교실 축(원점 이동 전) m."""
        desks = rects(s)
        if not desks:
            raise ValueError("영상에서 책상을 찾지 못했어요. 책상이 화면에 크게 들어오게 다시 찍어 주세요.")
        fwd0, center = desk_axes(desks)
        fwd, board, ambiguous = choose_front(fwd0, center, [b * s for b in board_pts])
        to_room = np.array([[fwd[1], -fwd[0]], -fwd])  # 바닥 좌표 → (교실 x = 칠판 따라 오른쪽, 교실 y = 뒤쪽)
        q = scene_pts * s
        high_uv = q[(q[:, 2] > WALL_HIGH[0]) & (q[:, 2] < WALL_HIGH[1])][:, :2] @ to_room.T
        low_uv = q[(q[:, 2] > WALL_LOW[0]) & (q[:, 2] < WALL_LOW[1])][:, :2] @ to_room.T
        floor_uv = q[np.abs(q[:, 2]) < 0.05][:, :2] @ to_room.T
        desk_uv = np.array([to_room @ dk["c"] for dk in desks])
        half = np.array([spec.w, spec.d]) / 2
        block_lo, block_hi = desk_uv.min(axis=0) - half, desk_uv.max(axis=0) + half
        walls, found = [], []
        for ax in range(2):
            near = wall_bounds(high_uv[:, ax], block_lo[ax], block_hi[ax], WALL_NEAR)
            far = wall_bounds(low_uv[:, ax], block_lo[ax], block_hi[ax])
            # 둘 다 찾으면 책상에 더 가까운 쪽 (창문 벽은 높은 점에 창밖 건물이 잡히고, 창문 아래 벽은 낮은 점에만 있다)
            w_lo = max((x for x in (near[0], far[0]) if x is not None), default=None)
            w_hi = min((x for x in (near[1], far[1]) if x is not None), default=None)
            found.append((w_lo is not None, w_hi is not None))
            # 벽을 못 찾은 쪽은 바닥 점 범위, 그것도 없으면 책상 묶음 + 0.5 m
            if len(floor_uv) >= 50:
                f_lo, f_hi = np.percentile(floor_uv[:, ax], [0.5, 99.5])
            else:
                f_lo, f_hi = block_lo[ax] - 0.5, block_hi[ax] + 0.5
            walls.append([w_lo if w_lo is not None else min(f_lo, block_lo[ax]),
                          w_hi if w_hi is not None else max(f_hi, block_hi[ax])])
        board_uv = None if board is None else to_room @ board
        if board_uv is not None:
            walls[1][0] = float(board_uv[1])  # 앞 벽 = 칠판
            found[1] = (True, found[1][1])
        return {"desks": desks, "to_room": to_room, "board": board_uv, "ambiguous": ambiguous,
                "walls": np.array(walls), "found": found}

    # 2) 크기 보정 (모델 단위 → m): 센서 시트 → 교실 실측 → 책상 상판 높이 → 모델 값
    hits = marker_hits(views, grays or {})
    marker_s = [h["scale"] for h in hits]
    good_tops = [h for h in tops.values() if h > 0]
    desk_s = spec.h / float(np.median(good_tops)) if len(good_tops) >= 3 else None
    sheet_s = float(np.median(marker_s)) if marker_s else None
    if sheet_s and desk_s and abs(desk_s / sheet_s - 1) > MARKER_REJECT:
        warnings.append(f"센서 시트로 잰 크기가 책상 높이로 잰 크기와 {abs(desk_s / sheet_s - 1) * 100:.0f}% 달라 책상 높이로 쟀어요. "
                        "시트는 선 채로 주변 책상이 같이 보이게 찍어 주세요.")
        sheet_s = None
    # 고른 크기로 책상이 하나도 안 남으면(상판 높이가 범위 밖) 다음 후보로 다시 해 본다
    tried = []
    for s0 in dict.fromkeys(s for s in (sheet_s, desk_s, 1.0) if s):
        try:
            P = place(s0)
            break
        except ValueError:
            tried.append(round(s0, 3))
    else:
        log.info("영상 책상 못 찾음: 책상 추적 %d개 → 묶음 %d개, 상판 높이(모델 단위) %s, 시도한 크기 %s (시트 %s, 책상 높이 %s)",
                 len(obs), len(desk_pts), np.round(np.percentile(good_tops, [10, 50, 90]), 3).tolist() if good_tops else [],
                 tried, None if not marker_s else round(float(np.median(marker_s)), 3), desk_s and round(desk_s, 3))
        raise ValueError("영상에서 책상을 찾지 못했어요. 책상이 화면에 크게 들어오게 다시 찍어 주세요.")
    if tried:
        log.info("영상 크기 보정: %s 로는 책상이 없어 %.3f 로 계산했습니다.", tried, s0)
    if sheet_s and s0 == sheet_s:
        scale, source = s0, "marker"
        if desk_s and abs(desk_s / scale - 1) > 0.15:
            warnings.append(f"센서 시트로 잰 크기와 책상 높이로 잰 크기가 {abs(desk_s / scale - 1) * 100:.0f}% 달라요. "
                            "책상 규격을 확인해 주세요.")
    else:
        # 양쪽 벽을 다 찾은 축만 교실 실측과 비교한다 (못 찾은 축은 바닥 점 범위라 믿기 어렵다)
        ratios = [size / (P["walls"][ax][1] - P["walls"][ax][0])
                  for ax, size in enumerate((room.get("w"), room.get("d"))) if size and all(P["found"][ax])]
        if ratios:
            scale, source = s0 * float(np.mean(ratios)), "room"
            if desk_s and abs(desk_s / scale - 1) > SCALE_MISMATCH:
                warnings.append(f"교실 실측으로 잰 크기와 책상 높이로 잰 크기가 {abs(desk_s / scale - 1) * 100:.0f}% 달라요. "
                                "책상 높이(규격)나 교실 크기를 확인해 주세요.")
        elif desk_s and s0 == desk_s:
            scale, source = desk_s, "desk_height"
        else:
            scale, source = s0, "model"
            warnings.append("크기 기준(센서 시트·책상·교실 크기)이 없어 모델이 추정한 크기를 그대로 썼어요. "
                            "교실 크기를 입력하면 정확해집니다.")
    if scale != s0:
        try:
            P = place(scale)
        except ValueError:  # 교실 실측으로 맞춘 크기에서 책상이 다 걸러지면 처음 크기로 둔다
            log.info("영상 크기 보정: 교실 실측 %.3f 로는 책상이 없어 %.3f 로 계산했습니다.", scale, s0)
            scale, source = s0, "desk_height" if s0 == desk_s else "model"
            warnings.append("교실 크기로 맞추면 책상이 모두 걸러져 영상에서 잰 크기를 그대로 썼어요. 교실 크기를 확인해 주세요.")
    if P["board"] is None:
        warnings.append("칠판을 찾지 못해 교실 앞쪽을 짐작했어요. 배치 편집에서 앞쪽을 확인해 주세요.")
    elif P["ambiguous"]:
        warnings.append("칠판(게시판)이 교실 앞뒤 양쪽에서 보여 앞쪽이 확실하지 않아요. 배치 편집에서 앞쪽을 확인해 주세요.")

    # 3) 교실 범위·원점: 찾은 벽. 실측 크기를 넣었으면 크기는 실측, 위치는 찾은 벽에 맞춘다
    walls, found, to_room = P["walls"], P["found"], P["to_room"]
    lo = walls[:, 0].copy()
    if room.get("w"):
        size = np.array([room["w"], room["d"]])
        for ax in range(2):
            has_lo, has_hi = found[ax]
            if has_lo and has_hi and not (ax == 1 and P["board"] is not None):
                lo[ax] = walls[ax].mean() - size[ax] / 2
            elif has_hi and not has_lo:
                lo[ax] = walls[ax][1] - size[ax]
        out_room = {"w": room["w"], "d": room["d"], "h": room["h"]}
    else:
        est = walls[:, 1] - walls[:, 0]
        out_room = {"w": round(float(est[0]), 2), "d": round(float(est[1]), 2), "h": room["h"]}

    # 4) 교실 좌표 책상 (build_twin 입력 형식)
    result, outside = [], 0
    for dk in P["desks"]:
        x, y = to_room @ dk["c"] - lo
        ax = to_room @ dk["axis"]
        ang = (np.degrees(np.arctan2(ax[1], ax[0])) + 45) % 90 - 45
        if not (-0.3 <= x <= out_room["w"] + 0.3 and -0.3 <= y <= out_room["d"] + 0.3):
            outside += 1
            continue
        result.append({"x": float(x), "y": float(y), "angle": float(ang), "score": dk["score"],
                       "weight": 1.0, "photo": 0})
    if outside:
        warnings.append(f"교실 범위 밖으로 계산된 책상 {outside}개는 뺐어요. 교실 크기를 확인해 주세요.")
    if not result:
        raise ValueError("영상에서 책상을 찾지 못했어요. 책상이 화면에 크게 들어오게 다시 찍어 주세요.")
    extra: list[dict] = []
    if template:
        picked = pick_template_block(result, template, spec)
        if picked:
            dup = len(result) - len(picked[0]) - len(picked[1])
            result, extra = picked
            if extra:
                warnings.append(f"좌석 배치({template['rows']}행 × {template['cols']}석)에 맞는 책상 묶음 바깥 책상 {len(extra)}개"
                                "(벽 쪽 책상·교탁 등)는 좌석에서 뺐어요. 평면 미리보기에 회색으로 표시했어요.")
            if dup:
                warnings.append(f"한 자리에 겹쳐 잡힌 책상 {dup}개는 같은 책상으로 보고 하나만 남겼어요.")

    cam_h = float(np.median(cams[:, 2]) * scale)
    if not 0.7 <= cam_h <= 2.2:
        warnings.append(f"계산된 촬영 높이가 {cam_h:.1f} m 예요. 크기가 틀렸을 수 있으니 교실 크기를 입력해 주세요.")
    path = cams[:, :2] * scale
    spread = float(np.linalg.norm(path.max(axis=0) - path.min(axis=0)))
    if spread < MIN_PATH:
        warnings.append("제자리에서 돌며 찍은 것 같아요. 벽을 따라 걸으며 찍으면 위치가 정확해집니다.")

    cam_room = path @ to_room.T - lo
    board_room = None if P["board"] is None else P["board"] - lo
    info = {"keyframes": len(views), "tracks": len(obs), "desk_groups": len(desk_pts), "scale": {"source": source, "value": round(scale, 4)},
            "markers": len(marker_s), "camera_height": round(cam_h, 2), "path_m": round(spread, 2),
            "extra_desks": len(extra)}
    sensors = sensor_positions(hits, basis, d, scale, to_room, lo, out_room, warnings)
    cloud = room_cloud(views, basis, d, scale, to_room, lo, out_room)
    cloud["path"] = [[round(float(x), 2), round(float(y), 2), round(float(z * scale), 2)]
                     for (x, y), z in zip(cam_room, cams[:, 2])]
    cloud["board"] = None if board_room is None else [round(float(board_room[0]), 2), round(float(board_room[1]), 2)]
    return {"desks": result, "extra": extra, "room": out_room, "room_estimated": not room.get("w"),
            "sensors": sensors, "warnings": warnings, "info": info, "calibration": [{"method": "video", **info}],
            "preview": draw_top(result, out_room, spec, cam_room, board_room, extra), "cloud": cloud}


def room_cloud(views: list[View], basis: np.ndarray, d: float, scale: float, to_room: np.ndarray, lo: np.ndarray,
               room: dict, seed: int = 0) -> dict:
    """결과 확인용 3D 점군: 키프레임 점을 교실 좌표(x 오른쪽, y 뒤쪽, z 위, m)로 옮겨 3 cm 격자로 줄인다.
    창밖 등 교실 범위 0.5 m 밖·천장 위 점은 뺀다. positions = int16 mm (x, y, z), colors = uint8 RGB, 둘 다 base64."""
    pts, cols = [], []
    for v in views:
        p, c = view_points(v, stride=2, colors=True)
        q = to_floor(p, basis, d) * scale
        pts.append(np.c_[q[:, :2] @ to_room.T - lo, q[:, 2]])
        cols.append(c if c is not None else np.full((len(p), 3), -1))
    p, c = np.concatenate(pts), np.concatenate(cols)
    keep = ((p[:, 0] > -0.5) & (p[:, 0] < room["w"] + 0.5) & (p[:, 1] > -0.5) & (p[:, 1] < room["d"] + 0.5)
            & (p[:, 2] > -0.05) & (p[:, 2] < room["h"] + 0.1))
    p, c = p[keep], c[keep]
    _, first = np.unique(np.floor(p / CLOUD_VOXEL).astype(np.int64), axis=0, return_index=True)
    if len(first) > CLOUD_MAX:
        first = np.random.default_rng(seed).choice(first, CLOUD_MAX, replace=False)
    p, c = p[first], c[first]
    # 색이 없으면(합성 테스트 등) 높이로 회색 단계
    gray = c[:, 0] < 0
    c[gray] = (np.clip(80 + p[gray, 2:3] / room["h"] * 150, 0, 255)).astype(int)
    return {"count": int(len(p)),
            "positions": base64.b64encode(np.clip(np.round(p * 1000), -32768, 32767).astype("<i2").tobytes()).decode(),
            "colors": base64.b64encode(c.astype(np.uint8).tobytes()).decode()}


def draw_top(desks: list[dict], room: dict, spec: DeskSpec, cams: np.ndarray, board: np.ndarray | None,
             extra: list[dict] = (), px: int = 60) -> np.ndarray:
    """확인용 평면도 (BGR): 교실 테두리, 좌석 책상(파랑), 좌석에서 뺀 책상(회색), 카메라 경로, 칠판. 위쪽이 교실 앞."""
    pad = 20
    w, h = int(room["w"] * px) + 2 * pad, int(room["d"] * px) + 2 * pad
    img = np.full((h, w, 3), 255, np.uint8)
    to_px = lambda x, y: (int(pad + x * px), int(pad + y * px))  # noqa: E731
    cv2.rectangle(img, to_px(0, 0), to_px(room["w"], room["d"]), (90, 90, 90), 2)
    if board is not None:
        cv2.line(img, to_px(board[0] - 1.5, 0), to_px(board[0] + 1.5, 0), (40, 140, 40), 6)
    for group, color in ((extra, (175, 175, 175)), (desks, (200, 120, 30))):
        for dk in group:
            rect = ((pad + dk["x"] * px, pad + dk["y"] * px), (spec.w * px, spec.d * px), dk["angle"])
            cv2.drawContours(img, [cv2.boxPoints(rect).astype(np.int32)], 0, color, 2)
    pts = np.array([to_px(x, y) for x, y in cams], np.int32)
    cv2.polylines(img, [pts], False, (40, 40, 220), 1)
    return img
