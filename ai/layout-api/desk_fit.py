"""카메라 자세 복원 + 책상 규격 직육면체 피팅.

교실 좌표계 (센서·좌석 지도와 공통, 단위 m)
  원점: 칠판 쪽 왼쪽 바닥 모서리 (칠판을 바라보고 섰을 때)
  x: 칠판을 따라 오른쪽,  y: 교실 뒤쪽,  높이: 바닥에서 위로
내부 계산은 오른손 좌표계라 z 축이 아래(-높이)를 향한다.

바닥 호모그래피만 쓰면 책상 상판(약 0.7 m 높이)이 카메라 쪽으로 밀린다.
그래서 카메라 자세를 구한 뒤, 실제 크기의 책상 직육면체를 (x, y, θ) 로 움직여
투영한 박스가 탐지 박스와 맞도록 피팅한다.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Camera:
    K: np.ndarray
    R: np.ndarray  # 교실 → 카메라 회전
    t: np.ndarray  # 교실 → 카메라 이동 (3,)
    room: tuple[float, float] | None = None  # 교실 크기를 기준점으로 추정했을 때 (가로, 세로)

    def scaled(self, s: float) -> "Camera":
        """교실 전체를 s 배 했을 때의 카메라. 사진에 찍히는 모습은 그대로다 (축척은 사진만으로 정해지지 않음)."""
        return Camera(self.K, self.R, self.t * s, None if self.room is None else (self.room[0] * s, self.room[1] * s))

    @property
    def center(self) -> np.ndarray:
        return -self.R.T @ self.t

    @property
    def height(self) -> float:
        return float(-self.center[2])

    @property
    def f(self) -> float:
        return float(self.K[0, 0])

    def project(self, pts3: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(N, 3) 교실 좌표 → 이미지 (N, 2), 깊이 (N,)."""
        cam = pts3 @ self.R.T + self.t
        q = cam @ self.K.T
        return q[:, :2] / q[:, 2:3], cam[:, 2]

    def floor_to_image(self) -> np.ndarray:
        """바닥(높이 0) 교실 좌표 → 이미지 호모그래피."""
        return self.K @ np.c_[self.R[:, 0], self.R[:, 1], self.t]

    def ray_to_plane(self, uv, height: float = 0.0) -> np.ndarray:
        """이미지 점을 지나는 광선이 높이 height 인 수평면과 만나는 교실 좌표 (x, y)."""
        d = self.R.T @ np.linalg.solve(self.K, [uv[0], uv[1], 1.0])
        c = self.center
        s = (-height - c[2]) / d[2]
        return (c + s * d)[:2]

    def ray(self, uv) -> tuple[np.ndarray, np.ndarray]:
        """이미지 점을 지나는 광선 (시작점 = 카메라 중심, 방향) — 교실 좌표."""
        d = self.R.T @ np.linalg.solve(self.K, [uv[0], uv[1], 1.0])
        return self.center, d / np.linalg.norm(d)

    def reprojection_error(self, img_pts: np.ndarray, room_pts: np.ndarray) -> float:
        """기준점을 다시 투영했을 때 클릭한 위치와의 평균 차이 (px)."""
        uv, _ = self.project(np.c_[room_pts, np.zeros(len(room_pts))])
        return float(np.linalg.norm(uv - img_pts, axis=1).mean())


def default_focal(w: int, h: int) -> float:
    # 휴대폰 기본(1×) 카메라 ≈ 35mm 환산 26mm
    return 26 / 43.27 * np.hypot(w, h)


def estimate_focal(H: np.ndarray, w: int, h: int) -> float | None:
    """바닥→이미지 호모그래피의 두 열이 직교·같은 길이라는 조건으로 초점거리 추정 (주점 = 이미지 중심)."""
    T = np.array([[1, 0, -w / 2], [0, 1, -h / 2], [0, 0, 1]])
    (a1, b1, c1), (a2, b2, c2) = (T @ H)[:, 0], (T @ H)[:, 1]
    cands, weights = [], []
    for num, den in (((a1 * a2 + b1 * b2), c1 * c2), ((a1 ** 2 + b1 ** 2 - a2 ** 2 - b2 ** 2), (c1 ** 2 - c2 ** 2))):
        if abs(den) > 1e-12 and -num / den > 0:
            cands.append(np.sqrt(-num / den))
            weights.append(abs(den))
    if not cands:
        return None
    f = float(np.average(cands, weights=weights))
    diag = np.hypot(w, h)
    return f if 0.25 * diag < f < 3 * diag else None


def camera_from_points(img_pts: np.ndarray, room_pts: np.ndarray, size: tuple[int, int],
                       f: float | None = None) -> tuple[Camera, str]:
    """바닥 기준점(이미지 ↔ 교실 좌표)으로 카메라 자세를 구한다.

    f(EXIF)가 있으면 3점 이상으로 PnP. 없으면 4점 호모그래피에서 f 를 추정한 뒤 PnP.
    반환: (Camera, f 출처 'exif' | 'estimated' | 'default')
    """
    w, h = size
    src = "exif"
    if f is None:
        if len(img_pts) < 4:
            raise ValueError("모서리 3개로 계산하려면 원본 사진(EXIF 초점거리)이 필요합니다. 4번째 모서리를 지정하세요.")
        Hf, _ = cv2.findHomography(room_pts.astype(np.float32), img_pts.astype(np.float32))
        f = estimate_focal(Hf, w, h) if Hf is not None else None
        src = "estimated" if f else "default"
        f = f or default_focal(w, h)
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]])
    obj = np.c_[room_pts, np.zeros(len(room_pts))].astype(np.float64)
    img = img_pts.astype(np.float64)
    # 평면 위 3~4점은 해가 여러 개다 (바닥 아래 거울상 카메라 등) → 전부 구해 그럴듯한 것을 고른다
    if len(obj) == 3:
        _, rvecs, tvecs = cv2.solveP3P(obj, img, K, None, flags=cv2.SOLVEPNP_P3P)
    else:
        _, rvecs, tvecs, _ = cv2.solvePnPGeneric(obj, img, K, None, flags=cv2.SOLVEPNP_IPPE)
    best = None
    for rvec, tvec in zip(rvecs, tvecs):
        R, _ = cv2.Rodrigues(rvec)
        cam = Camera(K, R, tvec.ravel())
        uv, z = cam.project(obj)
        if cam.height <= 0 or (z <= 0).any():
            continue
        err = float(np.abs(uv - img).mean())
        # 사진은 똑바로 들고 찍는다: 이미지 아래(y)가 실제 아래(+z)를 향하고, 좌우 기울기(roll)는 작다
        score = err / 10 + abs(R[0, 2]) + (5.0 if R[1, 2] <= 0 else 0.0)
        if best is None or score < best[0]:
            best = (score, cam)
    if best is None:
        raise ValueError("카메라 위치를 계산하지 못했습니다. 기준점 순서(앞-왼, 앞-오, 뒤-오, 뒤-왼)를 확인하세요.")
    return best[1], src


def height_at(cam: Camera, xy, uv) -> float:
    """바닥 위 (x, y) 에 선 수직선에서, 이미지 점 uv 의 광선과 가장 가까운 점의 높이 (m)."""
    c, d = cam.ray(uv)
    # 수직선 위 점 (x, y, -h) 와 광선 c + s·d 사이 거리 최소 → 수평 성분으로 s 결정
    dh = d[:2]
    s = float(np.dot(np.asarray(xy) - c[:2], dh) / max(np.dot(dh, dh), 1e-9))
    return float(-(c[2] + s * d[2]))


WALLS = {  # 벽 이름 → (고정 축, 값 함수)
    "front": (1, lambda w, d: 0.0), "back": (1, lambda w, d: d),
    "left": (0, lambda w, d: 0.0), "right": (0, lambda w, d: w),
}


def wall_hit(cam: Camera, uv, room_w: float, room_d: float, room_h: float, wall: str | None = None):
    """광선이 처음 닿는 벽과 교차점 (x, y, 높이). wall 을 주면 그 벽만 본다."""
    c, d = cam.ray(uv)
    best = None
    for name, (axis, val) in WALLS.items():
        if wall and name != wall or abs(d[axis]) < 1e-9:
            continue
        # 벽에 붙어 서서(또는 살짝 밖에서) 찍으면 카메라 바로 옆 벽이 먼저 맞는다 → 그 벽은 사진에 없는 벽
        if abs(c[axis] - val(room_w, room_d)) < 0.3:
            continue
        s = (val(room_w, room_d) - c[axis]) / d[axis]
        if s <= 0:
            continue
        p = c + s * d
        h = -p[2]
        if -0.05 <= p[0] <= room_w + 0.05 and -0.05 <= p[1] <= room_d + 0.05 and -0.2 <= h <= room_h + 0.2:
            if best is None or s < best[0]:
                best = (s, name, np.array([p[0], p[1], h]))
    return (best[1], best[2]) if best else (None, None)


def look_at(pos, target) -> np.ndarray:
    """카메라 위치에서 target 을 보는 회전 (교실 → 카메라). 사진은 똑바로(롤 0) 든다고 본다."""
    z = np.asarray(target, float) - pos
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, -1.0])  # 오른쪽 = 정면 × 위(-z)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(z, x), z])


def _wall_line(name: str, w: float, d: float):
    return {"front": ((0, 0), (w, 0)), "back": ((0, d), (w, d)),
            "left": ((0, 0), (0, d)), "right": ((w, 0), (w, d))}[name]


# 교실 크기를 모를 때 출발값 (일반 교실 9 × 7.5 m). 축척은 나중에 책상 크기로 다시 맞춘다
NOMINAL_ROOM = (9.0, 7.5)


def camera_from_refs(corner_uv, corner_xy, wall_uv, wall_names, size: tuple[int, int],
                     room: tuple[float, float] | None, f: float | None = None) -> tuple[Camera, str, float]:
    """보이는 바닥 모서리 + 벽-바닥 경계선 위 점들로 카메라 자세(와 초점거리)를 푼다.

    교실 안에서 찍으면 내 쪽 모서리는 뒤·옆이라 보통 먼 모서리 2곳만 보인다. 대신 옆 벽의 바닥 경계선은
    대부분 보이므로, 그 선 위 아무 곳이나 찍은 점을 "그 벽 위에 있다"는 조건으로 쓴다.
    미지수: 회전 3 + 위치 3 (+ 초점거리 1). 모서리 1곳 = 식 2개, 벽선 점 1개 = 식 1개.
    room=None 이면 교실 가로·세로도 미지수로 풀고(corner_xy 는 0/1 비율), 결과 카메라의 .room 에 담는다.
    이때 축척(전체 크기)은 카메라 높이 1.5 m 가정으로만 정해지므로 scale_from_desks 로 다시 맞춘다.
    반환: (Camera, 초점거리 출처, 기준점 평균 오차 px)
    """
    from scipy.optimize import least_squares

    free = room is None
    W0, D0 = NOMINAL_ROOM if free else room
    w, h = size
    diag = float(np.hypot(w, h))
    cu, cx = np.asarray(corner_uv, float).reshape(-1, 2), np.asarray(corner_xy, float).reshape(-1, 2)
    wu = np.asarray(wall_uv, float).reshape(-1, 2)
    n_eq = 2 * len(cu) + len(wu)
    # 교실 크기를 모를 때 가로·세로는 약한 사전값이 받쳐 준다 (안 보이는 벽 쪽 크기는 원래 사진으로 정할 수 없다)
    if n_eq < (6 if f else 7):
        raise ValueError(f"기준이 부족합니다 (식 {n_eq}개). 모서리 2곳 + 벽선 위 점 3~4개 이상을 찍어 주세요.")
    nf = 0 if f else 1  # p = [회전 3, 이동 3, (log 초점거리), (log 가로, log 세로)]
    # 벽선은 바닥 위 촘촘한 점들로 표현 (카메라 뒤로 넘어가는 부분을 빼고 투영하기 위해) — 0~1 비율로 만들어 두고 곱한다
    unit = {n: np.c_[np.linspace(*_wall_line(n, 1.0, 1.0)[0:2], 40)] for n in set(wall_names)}

    def dims(p):
        return (W0 * np.exp(p[6 + nf]), D0 * np.exp(p[7 + nf])) if free else (W0, D0)

    def unpack(p):
        R, _ = cv2.Rodrigues(p[:3])
        ff = f if f else diag * np.exp(p[6])
        K = np.array([[ff, 0, w / 2], [0, ff, h / 2], [0, 0, 1]])
        return Camera(K, R, p[3:6], dims(p) if free else None)

    def residuals(p):
        cam = unpack(p)
        W, D = dims(p)
        res = []
        if len(cu):
            xy = cx * [W, D] if free else cx
            uv, z = cam.project(np.c_[xy, np.zeros(len(xy))])
            res += list(((uv - cu) / 3.0).ravel() * np.where(np.repeat(z, 2) > 0, 1, 30))
        for q, n in zip(wu, wall_names):
            uv, z = cam.project(np.c_[unit[n] * [W, D], np.zeros(40)])
            ok = z > 0.1
            if ok.sum() < 2:
                res.append(50.0)
                continue
            a, b = uv[ok][0], uv[ok][-1]
            dvec = b - a
            e = q - a
            res.append(abs(dvec[0] * e[1] - dvec[1] * e[0]) / (np.linalg.norm(dvec) + 1e-9) / 3.0)  # 점-직선 거리
        c = cam.center
        res.append(cam.R[0, 2] / 0.05)  # 롤 ≈ 0
        res.append((-c[2] - 1.5) / 1.0)  # 카메라 높이 1.5 m 근처
        out = max(0, -c[0] - 0.3, c[0] - W - 0.3, 0) + max(0, -c[1] - 0.3, c[1] - D - 0.3, 0)
        res.append(out / 0.1)  # 교실 안(벽 근처까지)에서 찍는다
        if not f:
            res.append(np.log(np.exp(p[6]) / 0.6) / 0.7)  # 일반 폰 카메라 화각 근처 (약하게)
        if free:
            res += [p[6 + nf] / 0.5, p[7 + nf] / 0.5]  # 보이지 않는 벽 쪽 크기가 떠돌지 않게 (약하게)
        return np.array(res)

    W, D = W0, D0
    best, last_err = None, None
    for px in (0.3, W / 2, W - 0.3):
        for py in (0.3, D / 2, D - 0.3):
            if px == W / 2 and py == D / 2:
                continue
            pos = np.array([px, py, -1.5])
            R = look_at(pos, [W - px if px != W / 2 else W / 2, D - py if py != D / 2 else D / 2, -0.5])
            rvec, _ = cv2.Rodrigues(R)
            for fs in ((0.35, 0.6, 0.9) if not f else (1.0,)):
                p0 = np.r_[rvec.ravel(), -R @ pos] if f else np.r_[rvec.ravel(), -R @ pos, np.log(fs)]
                if free:
                    p0 = np.r_[p0, 0.0, 0.0]
                try:
                    sol = least_squares(residuals, p0, max_nfev=400)
                except (ValueError, np.linalg.LinAlgError) as e:  # 퇴화한 시작점
                    last_err = e
                    continue
                if best is None or sol.cost < best.cost:
                    best = sol
    if best is None:
        raise ValueError(f"카메라 위치를 계산하지 못했습니다. 기준점을 확인하세요. ({last_err})")
    cam = unpack(best.x)
    if cam.height <= 0:
        raise ValueError("카메라 위치를 계산하지 못했습니다. 모서리 순서와 벽 지정을 확인하세요.")
    # 기준점 오차 (px): 모서리는 위치 차이, 벽선 점은 선까지 거리
    r = residuals(best.x)[: 2 * len(cu) + len(wu)] * 3.0
    err = float(np.sqrt(np.mean(r ** 2))) if len(r) else 0.0
    return cam, ("exif" if f else "estimated"), err


# ---------------------------------------------------------------- 책상 피팅

@dataclass
class DeskSpec:
    w: float = 0.6   # 폭 (칠판과 나란한 방향)
    d: float = 0.4   # 깊이
    h: float = 0.72  # 상판 높이


def desk_corners(x: float, y: float, theta: float, spec: DeskSpec) -> np.ndarray:
    """책상 직육면체 8 꼭짓점 (교실 좌표, z 아래가 +)."""
    c, s = np.cos(theta), np.sin(theta)
    half = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * [spec.w / 2, spec.d / 2]
    foot = half @ np.array([[c, s], [-s, c]]) + [x, y]
    return np.r_[np.c_[foot, np.zeros(4)], np.c_[foot, np.full(4, -spec.h)]]


def _bbox(cam: Camera, x, y, theta, spec):
    uv, z = cam.project(desk_corners(x, y, theta, spec))
    if (z <= 0.05).any():
        return None
    return np.r_[uv.min(0), uv.max(0)]


# 박스 윗변은 의자 등받이가 상판보다 높이 올라와 믿기 어렵다 → 가중치 낮춤
EDGE_W = np.array([1.0, 0.3, 1.0, 1.0])  # 왼, 위, 오른, 아래


# 박스만으로는 회전이 잘 정해지지 않는다 → 교실 기준 방향(prior)에서 벗어나는 만큼 벌점
THETA_W = 0.15


def _loss(p, cam, box, spec, scale, prior, wts=EDGE_W, bottom_open=False):
    b = _bbox(cam, p[0], p[1], p[2], spec)
    if b is None:
        return 1e6
    diff = np.abs(b - box)
    if bottom_open:
        # 마스크 아랫변은 앞 책상에 가려 일찍 끝날 수 있다 → 책상보다 아래로 나간 만큼만 벌점
        diff[3] = max(0.0, box[3] - b[3])
    return float(np.sum(wts * diff) / scale) + THETA_W * (p[2] - prior) ** 2


def _edge_weights(cam: Camera, box) -> np.ndarray:
    """사진 가장자리에 잘린 책상은 그 쪽 박스 변이 실제 모서리가 아니다 → 가중치 0."""
    w, h = 2 * cam.K[0, 2], 2 * cam.K[1, 2]
    cut = np.array([box[0] < 3, box[1] < 3, box[2] > w - 3, box[3] > h - 3])
    return np.where(cut, 0.0, EDGE_W)


def _nelder_mead(fn, x0, steps, iters=120):
    pts = [np.asarray(x0, float)] + [np.asarray(x0, float) + np.eye(len(x0))[i] * steps[i] for i in range(len(x0))]
    vals = [fn(p) for p in pts]
    for _ in range(iters):
        order = np.argsort(vals)
        pts, vals = [pts[i] for i in order], [vals[i] for i in order]
        centroid = np.mean(pts[:-1], axis=0)
        xr = centroid + (centroid - pts[-1])
        fr = fn(xr)
        if fr < vals[0]:
            xe = centroid + 2 * (centroid - pts[-1])
            fe = fn(xe)
            pts[-1], vals[-1] = (xe, fe) if fe < fr else (xr, fr)
        elif fr < vals[-2]:
            pts[-1], vals[-1] = xr, fr
        else:
            xc = centroid + 0.5 * (pts[-1] - centroid)
            fc = fn(xc)
            if fc < vals[-1]:
                pts[-1], vals[-1] = xc, fc
            else:
                pts = [pts[0] + 0.5 * (p - pts[0]) for p in pts]
                vals = [fn(p) for p in pts]
    i = int(np.argmin(vals))
    return pts[i], vals[i]


def fit_desk(cam: Camera, box, spec: DeskSpec, theta: float | None = None, prior: float = 0.0,
             polygon: np.ndarray | None = None) -> dict:
    """탐지 박스(x1, y1, x2, y2)에 맞는 책상 중심 (x, y), 회전 θ(도), 잔차(박스 크기 대비).

    theta(도)를 주면 회전은 고정하고 위치만 맞춘다. prior(도)는 회전 벌점의 기준 방향.
    polygon(책상 인스턴스 마스크)이 있으면 박스를 마스크 외곽에서 다시 잡는다. 마스크에는 의자가 섞이지 않아
    윗변(상판 먼 모서리)·좌우를 그대로 믿고, 아랫변은 앞 책상에 가려 상판만 보이는 경우가 있어 한쪽으로만 맞춘다.
    → 상판 높이 h 에서 위치가 정해지므로, 다리가 안 보이는 뒷줄 책상도 바닥점 없이 맞출 수 있다.
    """
    has_mask = polygon is not None and len(polygon) >= 3
    if has_mask:
        polygon = np.asarray(polygon, float)
        box = np.r_[polygon.min(0), polygon.max(0)]
    box = np.asarray(box, float)
    scale = max(box[2] - box[0], box[3] - box[1])
    pr = np.radians(prior)
    if has_mask:
        # 초기값: 마스크 윗변 가운데 = 상판 먼 모서리 → 높이 h 평면에서 카메라 쪽으로 깊이 절반
        top = cam.ray_to_plane(((box[0] + box[2]) / 2, box[1]), height=spec.h)
        toward = cam.center[:2] - top
        start = top + toward / (np.linalg.norm(toward) + 1e-9) * spec.d / 2
    else:
        # 초기값: 박스 하단 중앙 = 카메라 쪽 책상 다리 → 카메라 반대 방향으로 깊이 절반 이동
        foot = cam.ray_to_plane(((box[0] + box[2]) / 2, box[3]))
        away = foot - cam.center[:2]
        start = foot + away / (np.linalg.norm(away) + 1e-9) * spec.d / 2
    wts = _edge_weights(cam, box)
    if has_mask:
        wts = np.where(wts > 0, 1.0, 0.0)  # 마스크 박스는 윗변까지 믿는다 (사진에 잘린 변은 그대로 0)
    if theta is not None:
        th = np.radians(theta)
        p, v = _nelder_mead(lambda q: _loss([q[0], q[1], th], cam, box, spec, scale, th, wts, has_mask), start, [0.15, 0.15])
        best = (np.r_[p, th], v)
    else:
        best = None
        for th0 in pr + np.radians([-20, 0, 20]):
            p, v = _nelder_mead(lambda q: _loss(q, cam, box, spec, scale, pr, wts, has_mask), [start[0], start[1], th0],
                                [0.15, 0.15, 0.15])
            if best is None or v < best[1]:
                best = (p, v)
    (x, y, th), v = best
    # 책상은 앞뒤 대칭이라 θ 는 -90~90 으로 정규화
    th = (th + np.pi / 2) % np.pi - np.pi / 2
    return {"x": float(x), "y": float(y), "angle": float(np.degrees(th)), "residual": float(v)}


def desk_score(cam: Camera, cands, spec: DeskSpec, theta: float | None = None) -> float:
    """검출된 책상들이 입력한 책상 규격 직육면체에 얼마나 잘 맞는지 (중앙값 잔차, 작을수록 좋음).
    theta(도)를 주면 회전을 고정해 빨리 맞춘다 (후보를 많이 비교할 때)."""
    res = np.array([fit_desk(cam, d.bbox, spec, theta=theta, polygon=d.polygon)["residual"] for d in cands], float)
    return float(np.nanmedian(res)) if np.isfinite(res).any() else np.inf


def scale_from_desks(cam: Camera, cands, spec: DeskSpec, lo: float = 0.5, hi: float = 2.0) -> tuple[Camera, float]:
    """교실 크기를 모를 때: 교실 전체 축척을 바꿔 가며 책상 규격에 가장 잘 맞는 축척을 고른다.
    (사진의 모습은 축척과 무관하므로, 크기를 아는 책상이 유일한 길이 기준이다)
    후보가 많아 책상은 벽과 나란하다(회전 0)고 두고 맞춘다 — 결과는 어차피 벽 방향으로 정렬된다."""
    grid = np.geomspace(lo, hi, 7)
    scores = [desk_score(cam.scaled(s), cands, spec, theta=0.0) for s in grid]
    k = int(np.argmin(scores))
    best_s, best = grid[k], scores[k]
    for s in np.geomspace(grid[max(k - 1, 0)], grid[min(k + 1, len(grid) - 1)], 5)[1:-1]:  # 가장 좋은 곳 주변을 촘촘히
        sc = desk_score(cam.scaled(s), cands, spec, theta=0.0)
        if sc < best:
            best_s, best = s, sc
    return cam.scaled(best_s), best


def seat_zone(desk: dict, spec: DeskSpec, side_offset: float = 0.25, zone: tuple[float, float] = (0.6, 0.6)):
    """학생 좌석 중심과 영역. 학생은 책상 뒤쪽(칠판 반대편)에 앉는다고 본다."""
    th = np.radians(desk["angle"])
    c, s = np.cos(th), np.sin(th)
    back = np.array([-s, c])  # 책상 기준 +y (교실 뒤쪽)
    center = np.array([desk["x"], desk["y"]]) + back * (spec.d / 2 + side_offset)
    half = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * [zone[0] / 2, zone[1] / 2]
    poly = half @ np.array([[c, s], [-s, c]]) + center
    return center, poly
