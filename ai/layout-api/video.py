"""휴대폰으로 교실을 돌며 찍은 영상 → 책상 배치 (POST /api/video 의 계산 부분).

모델 결과 두 가지를 받아 기하 계산만 한다. 모델 실행은 video_models.py, 테스트는 합성 장면으로 대신한다.
  - 재구성: 키프레임마다 카메라 자세(OpenCV 축, camera → world)·렌즈·깊이. 크기는 모델 단위(대략 m, 10~25% 오차)
  - 추적: 키프레임마다 책상·칠판 마스크와 추적 번호 (같은 책상은 영상 내내 같은 번호)

처리 순서
  1) 바닥 평면: 카메라 위쪽에 가까운 방향의 가장 낮은 평면 (RANSAC)
  2) 책상 추적 번호마다 마스크 × 깊이 → 3D 점 → 바닥 위 높이
  3) 크기 보정: 센서 시트 AprilTag → 책상 상판 높이 → 교실 실측 → 모델 값 그대로
  4) 상판 점 → 바닥 사각형(중심·방향). 두 책상을 한 번호로 잡았으면 나누고, 다시 보여 새 번호를 받은 같은 책상은 합친다
  5) 교실 축: 책상 방향으로 축을 맞추고 칠판 쪽이 앞, 바닥 점으로 앞-왼쪽 모서리(원점)를 정한다

결과 좌표는 사진 등록과 같다: 원점 = 칠판을 바라볼 때 앞-왼쪽 바닥, x = 칠판 따라 오른쪽, y = 교실 뒤쪽 (m)
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from desk_fit import DeskSpec
from markers import TAG_M, make_detector, marker_object


@dataclass
class View:
    """재구성 결과 키프레임 하나."""
    frame: int            # 영상 프레임 번호 (추적 결과와 맞추는 키)
    K: np.ndarray         # 3×3, depth 해상도 기준
    pose: np.ndarray      # 4×4, camera(OpenCV: x 오른쪽, y 아래, z 앞) → world
    depth: np.ndarray     # (H, W) 카메라 z 깊이, 0 이하 = 없음
    conf: np.ndarray | None = None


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
# 다시 보여 새 번호를 받은 같은 책상: 중심이 이보다 가까우면 합친다 (붙은 짝꿍 책상 중심 간격 0.6 m 보다 충분히 작게)
MERGE_DIST = 0.25
# 마커 한 변이 이보다 작게 보이면 크기 기준으로 쓰지 않는다 (px)
MARKER_MIN_PX = 20.0
# 벽으로 볼 높이(m): 책상·의자 위, 천장 아래
WALL_BAND = (1.1, 2.2)
# 카메라가 이 범위(m) 안에서만 움직였으면 제자리에서 돈 것 → 거리 계산이 약하다
MIN_PATH = 1.0


def view_points(v: View, mask: np.ndarray | None = None, stride: int = 1) -> np.ndarray:
    """키프레임 깊이 → world 점 (N×3). mask 가 있으면 그 안만 (해상도가 다르면 깊이에 맞춘다)."""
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
    return (v.pose[:3, :3] @ cam).T + v.pose[:3, 3]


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
    n = np.linalg.svd(inl - c)[2][2]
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


def scale_from_markers(views: list[View], grays: dict[int, np.ndarray], tag_m: float = TAG_M) -> list[float]:
    """센서 받침 시트 AprilTag: 실제 거리(solvePnP, m) ÷ 모델 깊이. 검출마다 하나."""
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
        for c in corners:
            c = c.reshape(4, 2).astype(float)
            side = np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)])
            if side < MARKER_MIN_PX:
                continue
            ok, _, tvec = cv2.solvePnP(obj, c, K, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
            if not ok:
                continue
            # 마커 안쪽 깊이 중앙값 (깊이 해상도로 줄인 다각형)
            poly = np.round(c * [dw / gw, dh / gh]).astype(np.int32)
            m = np.zeros((dh, dw), np.uint8)
            cv2.fillConvexPoly(m, poly, 1)
            z = v.depth[(m > 0) & (v.depth > 0)]
            if len(z):
                out.append(float(tvec.ravel()[2] / np.median(z)))
    return out


def desk_rect(xy: np.ndarray) -> tuple[np.ndarray, float, float, np.ndarray]:
    """상판 점 → 최소 사각형 (중심, 긴 변, 짧은 변, 긴 변 방향 단위벡터). 먼 점 5% 는 뺀다."""
    dist = np.linalg.norm(xy - np.median(xy, axis=0), axis=1)
    xy = xy[dist <= np.percentile(dist, 95)]
    box = cv2.boxPoints(cv2.minAreaRect(xy.astype(np.float32))).astype(float)
    e0, e1 = box[1] - box[0], box[2] - box[1]
    if np.linalg.norm(e0) < np.linalg.norm(e1):
        e0, e1 = e1, e0
    return box.mean(axis=0), float(np.linalg.norm(e0)), float(np.linalg.norm(e1)), e0 / (np.linalg.norm(e0) + 1e-12)


def split_rect(center, long, short, axis, spec: DeskSpec) -> list[np.ndarray]:
    """두 책상 이상을 한 번호로 잡았으면(붙은 짝꿍·모둠) 책상 규격으로 나눈 중심들."""
    nl, ns = max(1, round(long / spec.w)), max(1, round(short / spec.d))
    perp = np.array([-axis[1], axis[0]])
    return [center + (i - (nl - 1) / 2) * (long / nl) * axis + (j - (ns - 1) / 2) * (short / ns) * perp
            for i in range(nl) for j in range(ns)]


def merge_close(items: list[dict], dist: float = MERGE_DIST) -> list[dict]:
    """가까운 책상끼리 점 수로 가중 평균. 점이 많은(잘 보인) 것부터."""
    out: list[dict] = []
    for it in sorted(items, key=lambda q: -q["n"]):
        near = [o for o in out if np.linalg.norm(o["c"] - it["c"]) < dist]
        if near:
            o = min(near, key=lambda q: np.linalg.norm(q["c"] - it["c"]))
            w = o["n"] + it["n"]
            o["c"] = (o["c"] * o["n"] + it["c"] * it["n"]) / w
            o["score"] = max(o["score"], it["score"])
            o["n"], o["tracks"] = w, o["tracks"] | it["tracks"]
        else:
            out.append({**it, "tracks": set(it["tracks"])})
    return out


def room_axes(desks: list[dict], board: np.ndarray | None, floor_xy: np.ndarray) -> tuple[np.ndarray, bool]:
    """칠판을 바라보는 방향(바닥 좌표 단위벡터)과 칠판으로 정했는지.

    책상 긴 변(폭)은 칠판과 나란하다 → 교실 축은 책상 방향의 90° 주기 대표값, 앞쪽은 긴 변에 수직인 두 방향 중 칠판 쪽.
    """
    if desks:
        ang = np.array([np.arctan2(d["axis"][1], d["axis"][0]) for d in desks])
        w = np.array([d["n"] for d in desks], float)
        a = np.arctan2((w * np.sin(4 * ang)).sum(), (w * np.cos(4 * ang)).sum()) / 4
        d0, d1 = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
        # 긴 변이 d0 쪽인 책상이 많으면 칠판은 d1 방향(±)
        along0 = sum(abs(d["axis"] @ d0) > abs(d["axis"] @ d1) for d in desks)
        fwd = d1 if along0 >= len(desks) / 2 else d0
        center = np.mean([d["c"] for d in desks], axis=0)
    else:
        box = cv2.boxPoints(cv2.minAreaRect(floor_xy.astype(np.float32))).astype(float)
        e = box[1] - box[0]
        fwd = np.array([-e[1], e[0]]) / (np.linalg.norm(e) + 1e-12)
        center = floor_xy.mean(axis=0)
    if board is None:
        return fwd, False
    return (fwd if (board - center) @ fwd >= 0 else -fwd), True


def analyze_video(views: list[View], tracks: list[Track], spec: DeskSpec, room: dict,
                  grays: dict[int, np.ndarray] | None = None) -> dict:
    """키프레임 재구성 + 추적 마스크 → 교실 좌표 책상 목록·교실 크기·확인용 정보.

    room = {"w", "d", "h"} (w·d 는 None 이면 바닥 점으로 추정). 책상 dict 는 build_twin 입력 형식.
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
        pts.setdefault(t.id, []).append(to_floor(p, basis, d))
        info = meta.setdefault(t.id, {"label": t.label, "scores": []})
        info["scores"].append(t.score)
    desk_ids = [k for k in pts if meta[k]["label"] == "desk"]
    board_ids = [k for k in pts if meta[k]["label"] == "board"]
    desk_pts = {k: np.concatenate(pts[k]) for k in desk_ids}
    tops = {k: float(np.percentile(p[:, 2], 90)) for k, p in desk_pts.items()}

    # 2) 크기 보정 (모델 단위 → m)
    cams = to_floor(np.array([v.pose[:3, 3] for v in views]), basis, d)
    marker_s = scale_from_markers(views, grays or {})
    good_tops = [h for h in tops.values() if h > 0]
    desk_s = spec.h / float(np.median(good_tops)) if len(good_tops) >= 3 else None
    if marker_s:
        scale, source = float(np.median(marker_s)), "marker"
        if desk_s and abs(desk_s / scale - 1) > 0.15:
            warnings.append(f"센서 시트로 잰 크기와 책상 높이로 잰 크기가 {abs(desk_s / scale - 1) * 100:.0f}% 달라요. "
                            "책상 규격을 확인해 주세요.")
    elif desk_s:
        scale, source = desk_s, "desk_height"
    else:
        scale, source = 1.0, "model"

    def rects(s: float) -> list[dict]:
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
                out.append({"c": c2, "axis": axis, "n": int(sel.sum()) / len(parts), "top": top,
                            "score": float(np.mean(meta[k]["scores"])), "tracks": {k}})
        return merge_close(out)

    desks = rects(scale)
    floor_all = np.concatenate([to_floor(view_points(v, stride=4), basis, d) for v in views])
    board = None
    if board_ids:
        bp = np.concatenate([np.concatenate(pts[k]) for k in board_ids])
        board = np.median(bp[:, :2], axis=0) * scale
    floor_xy = floor_all[np.abs(floor_all[:, 2] * scale) < 0.05][:, :2] * scale
    if len(floor_xy) < 50:
        raise ValueError("바닥이 거의 보이지 않아요. 바닥이 화면에 들어오게 다시 찍어 주세요.")
    fwd, by_board = room_axes(desks, board, floor_xy)
    if not by_board:
        warnings.append("칠판을 찾지 못해 교실 앞쪽을 짐작했어요. 배치 편집에서 앞쪽을 확인해 주세요.")
    right, back = np.array([fwd[1], -fwd[0]]), -fwd
    to_room = np.array([right, back])  # 바닥 좌표 → (교실 x, 교실 y), 원점 이동 전

    # 3) 교실 범위: 책상보다 높은 벽 점의 1~99% (벽 아래 바닥은 둘레를 걸으면 등 뒤라 잘 안 보이고 먼 쪽은 책상에 가린다).
    #    벽 점이 적으면 바닥 점. 앞 벽은 칠판이 있으면 칠판 위치
    wall = floor_all[(floor_all[:, 2] * scale > WALL_BAND[0]) & (floor_all[:, 2] * scale < WALL_BAND[1])][:, :2] * scale
    uv = (wall if len(wall) >= 200 else floor_xy) @ to_room.T
    q = 1.0 if len(wall) >= 200 else 0.5
    lo, hi = np.percentile(uv, q, axis=0), np.percentile(uv, 100 - q, axis=0)
    if board is not None:
        lo[1] = min(lo[1], float(board @ to_room[1]))
    est = hi - lo
    if source == "model" and room.get("w"):
        s2 = float(np.mean([room["w"] / est[0], room["d"] / est[1]]))
        scale, source = scale * s2, "room"
        desks = rects(scale)
        uv, lo, hi, est = uv * s2, lo * s2, hi * s2, est * s2
        if board is not None:
            board = board * s2
    if source == "model":
        warnings.append("크기 기준(센서 시트·책상)이 없어 모델이 추정한 크기를 그대로 썼어요. "
                        "교실 크기를 입력하면 정확해집니다.")
    if room.get("w"):
        # 실측 크기를 쓰되, 바닥 점 범위의 가운데에 맞춘다 (앞쪽은 칠판이 있으면 칠판에)
        mid = (lo + hi) / 2
        lo = np.array([mid[0] - room["w"] / 2, lo[1] if board is not None else mid[1] - room["d"] / 2])
        out_room = {"w": room["w"], "d": room["d"], "h": room["h"]}
    else:
        out_room = {"w": round(float(est[0]), 2), "d": round(float(est[1]), 2), "h": room["h"]}

    # 4) 교실 좌표 책상 (build_twin 입력 형식)
    result = []
    for k, dk in enumerate(desks):
        x, y = to_room @ dk["c"] - lo
        ax = to_room @ dk["axis"]
        ang = np.degrees(np.arctan2(ax[1], ax[0]))
        ang = (ang + 45) % 90 - 45
        if not (-0.3 <= x <= out_room["w"] + 0.3 and -0.3 <= y <= out_room["d"] + 0.3):
            continue
        result.append({"x": float(x), "y": float(y), "angle": float(ang), "score": dk["score"],
                       "weight": 1.0, "photo": 0, "top": dk["top"]})
    if not result:
        raise ValueError("영상에서 책상을 찾지 못했어요. 책상이 화면에 크게 들어오게 다시 찍어 주세요.")

    cam_h = float(np.median(cams[:, 2]) * scale)
    if not 0.7 <= cam_h <= 2.2:
        warnings.append(f"계산된 촬영 높이가 {cam_h:.1f} m 예요. 크기가 틀렸을 수 있으니 교실 크기를 입력해 주세요.")
    path = cams[:, :2] * scale
    spread = float(np.linalg.norm(path.max(axis=0) - path.min(axis=0)))
    if spread < MIN_PATH:
        warnings.append("제자리에서 돌며 찍은 것 같아요. 벽을 따라 걸으며 찍으면 위치가 정확해집니다.")

    cam_room = path @ to_room.T - lo
    board_room = None if board is None else board @ to_room.T - lo
    info = {"keyframes": len(views), "tracks": len(desk_ids), "scale": {"source": source, "value": round(scale, 4)},
            "markers": len(marker_s), "camera_height": round(cam_h, 2), "path_m": round(spread, 2)}
    return {"desks": result, "room": out_room, "room_estimated": not room.get("w"), "warnings": warnings,
            "info": info, "calibration": [{"method": "video", **info}],
            "preview": draw_top(result, out_room, spec, cam_room, board_room)}


def draw_top(desks: list[dict], room: dict, spec: DeskSpec, cams: np.ndarray, board: np.ndarray | None,
             px: int = 60) -> np.ndarray:
    """확인용 평면도 (BGR): 교실 테두리, 책상, 카메라 경로, 칠판. 위쪽이 교실 앞."""
    pad = 20
    w, h = int(room["w"] * px) + 2 * pad, int(room["d"] * px) + 2 * pad
    img = np.full((h, w, 3), 255, np.uint8)
    to_px = lambda x, y: (int(pad + x * px), int(pad + y * px))  # noqa: E731
    cv2.rectangle(img, to_px(0, 0), to_px(room["w"], room["d"]), (90, 90, 90), 2)
    if board is not None:
        cv2.line(img, to_px(board[0] - 1.5, 0), to_px(board[0] + 1.5, 0), (40, 140, 40), 6)
    for dk in desks:
        rect = ((pad + dk["x"] * px, pad + dk["y"] * px), (spec.w * px, spec.d * px), dk["angle"])
        cv2.drawContours(img, [cv2.boxPoints(rect).astype(np.int32)], 0, (200, 120, 30), 2)
    pts = np.array([to_px(x, y) for x, y in cams], np.int32)
    cv2.polylines(img, [pts], False, (40, 40, 220), 1)
    return img
