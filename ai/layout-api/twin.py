"""시맨틱 디지털 트윈: 검출한 객체에 교실 좌표를 붙이고, 좌석·모둠을 만들고, 원본 JSON 을 조립한다.

JSON 이 원본이다. 2D 배치도·3D 화면·GLB 는 모두 이 JSON 을 그린 결과일 뿐이다.
좌표계: 원점 = 칠판을 바라볼 때 앞-왼쪽 바닥, x = 칠판을 따라 오른쪽, y = 교실 뒤쪽, z = 위, 단위 m
"""
from __future__ import annotations

import numpy as np

from desk_fit import Camera, DeskSpec, height_at, wall_hit

# 책상 외 객체: 검출 프롬프트(Grounding DINO 는 "a. b." 목록, SAM 3 는 개념 하나), 임계값, 바닥/벽 종류,
# 기본 크기(폭, 깊이, 높이)
OBJECT_CLASSES = {
    "chair": {"prompt": "chair.", "sam3": "chair", "thr": 0.3, "kind": "floor", "size": (0.42, 0.42, 0.8), "width": (0.25, 0.8)},
    "teacher_desk": {"prompt": "teacher desk. lectern.", "sam3": "lectern", "thr": 0.3, "kind": "floor",
                     "size": (1.0, 0.6, 1.0), "width": (0.5, 2.0)},
    "cabinet": {"prompt": "cabinet. locker. shelf.", "sam3": "cabinet", "thr": 0.3, "kind": "floor",
                "size": (1.0, 0.45, 1.8), "width": (0.4, 6.0)},
    "board": {"prompt": "blackboard. whiteboard.", "sam3": "whiteboard", "thr": 0.3, "kind": "wall"},
    "door": {"prompt": "door.", "sam3": "door", "thr": 0.3, "kind": "wall"},
    "window": {"prompt": "window.", "sam3": "window", "thr": 0.3, "kind": "wall"},
}
WALL_YAW = {"front": 0.0, "back": 0.0, "left": 90.0, "right": 90.0}
# 벽 객체 크기 범위 (폭, 높이 m) — 사물함 문 하나하나가 "문"으로 잡히는 것 등을 거른다
# 검출된 책상 기울기가 이보다 크면 기준점(특히 벽 지정)이 틀렸을 가능성이 높다 → 경고
TILT_WARN_DEG = 8.0


def desk_tilt(desks: list[dict]) -> float:
    """검출된 책상들의 대표 기울기(도). 결과는 항상 교실 축에 맞추지만, 크면 기준점 확인을 안내한다."""
    if not desks:
        return 0.0
    w = np.array([d["score"] * d.get("weight", 1.0) for d in desks])
    return _wmedian([d["angle"] for d in desks], w)
WALL_SIZE = {"door": ((0.6, 2.4), (1.6, 2.7)), "window": ((0.4, 4.5), (0.5, 2.6)), "board": ((1.0, 7.0), (0.6, 1.8))}


def place_floor_object(cam: Camera, box, cls: str, room: dict) -> dict | None:
    """바닥에 닿는 객체: 박스 하단 = 카메라 쪽 접지선 → 바닥 좌표, 폭은 접지선 길이, 높이는 박스 윗변."""
    x1, y1, x2, y2 = box
    spec = OBJECT_CLASSES[cls]
    left, right = cam.ray_to_plane((x1, y2)), cam.ray_to_plane((x2, y2))
    foot = (left + right) / 2
    width = float(np.linalg.norm(right - left))
    lo, hi = spec["width"]
    if not lo <= width <= hi:
        return None
    depth = spec["size"][1]
    away = foot - cam.center[:2]
    away /= np.linalg.norm(away) + 1e-9
    c = foot + away * depth / 2
    if not (0 <= c[0] <= room["w"] and 0 <= c[1] <= room["d"]):
        return None
    height = float(np.clip(height_at(cam, foot, ((x1 + x2) / 2, y1)), 0.3, room["h"]))
    return {"type": cls, "pose": {"x": float(c[0]), "y": float(c[1]), "z": 0.0, "yaw_deg": 0.0},
            "size": {"width": round(width, 2), "depth": depth, "height": round(height, 2)}}


def place_wall_object(cam: Camera, box, cls: str, room: dict) -> dict | None:
    """벽에 붙은 객체: 박스 가운데 광선이 처음 닿는 벽을 찾고, 네 변을 그 벽 평면에 투영."""
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    wall, _ = wall_hit(cam, (cx, cy), room["w"], room["d"], room["h"])
    if wall is None:
        return None
    hits = {k: wall_hit(cam, uv, room["w"], room["d"], room["h"], wall)[1]
            for k, uv in {"l": (x1, cy), "r": (x2, cy), "t": (cx, y1), "b": (cx, y2)}.items()}
    if any(v is None for v in hits.values()):
        return None
    along = 0 if wall in ("front", "back") else 1
    a0, a1 = sorted([hits["l"][along], hits["r"][along]])
    limit = room["w"] if along == 0 else room["d"]
    a0, a1 = max(a0, 0.0), min(a1, limit)
    z0, z1 = max(hits["b"][2], 0.0), min(hits["t"][2], room["h"])
    (wl, wh), (hl, hh) = WALL_SIZE.get(cls, ((0.3, 99), (0.3, 99)))
    if not (wl <= a1 - a0 <= wh and hl <= z1 - z0 <= hh):
        return None
    fixed = {"front": 0.0, "back": room["d"], "left": 0.0, "right": room["w"]}[wall]
    mid = (a0 + a1) / 2
    x, y = (mid, fixed) if along == 0 else (fixed, mid)
    return {"type": cls, "wall": wall, "pose": {"x": float(x), "y": float(y), "z": round(float(z0), 2), "yaw_deg": WALL_YAW[wall]},
            "size": {"width": round(float(a1 - a0), 2), "depth": 0.05, "height": round(float(z1 - z0), 2)}}


def dedupe(objs: list[dict], dist: float = 0.4) -> list[dict]:
    """같은 종류가 가까이 겹치면 신뢰도 높은 것만 남긴다 (여러 사진·여러 프롬프트 중복 제거)."""
    out: list[dict] = []
    for o in sorted(objs, key=lambda q: -q["confidence"]):
        p = o["pose"]
        if not any(q["type"] == o["type"] and q.get("wall") == o.get("wall")
                   and np.hypot(q["pose"]["x"] - p["x"], q["pose"]["y"] - p["y"]) < max(dist, o["size"]["width"] / 2)
                   for q in out):
            out.append(o)
    return out


def line_centers(vs, weights, bw: float, min_sep: float, min_mass: float) -> np.ndarray:
    """1차원 값들의 가중 밀도 봉우리 = 줄(행 또는 열)의 중심.

    간격 기준 클러스터링은 오차가 큰 책상이 줄 사이를 이어 여러 줄이 하나로 합쳐진다.
    봉우리는 가중치 높은(정확한) 책상이 정하고, 흔들리는 책상은 가장 가까운 줄로 들어간다.
    min_mass: 이보다 약한 봉우리(흩어진 책상 하나가 만든 가짜 줄)는 버린다.
    """
    vs, w = np.asarray(vs, float), np.asarray(weights, float)
    grid = np.arange(vs.min() - 0.5, vs.max() + 0.5, 0.01)
    dens = (w[None, :] * np.exp(-0.5 * ((grid[:, None] - vs[None, :]) / bw) ** 2)).sum(1)
    peaks = [i for i in range(1, len(grid) - 1) if dens[i] >= dens[i - 1] and dens[i] > dens[i + 1] and dens[i] >= min_mass]
    centers: list[float] = []
    for i in sorted(peaks, key=lambda i: -dens[i]):  # 높은 봉우리부터, 너무 가까운 봉우리는 버림
        if all(abs(grid[i] - c) >= min_sep for c in centers):
            centers.append(float(grid[i]))
    return np.sort(centers) if centers else np.array([float(np.average(vs, weights=w))])


def _wmedian(v, w) -> float:
    o = np.argsort(v)
    v, w = np.asarray(v, float)[o], np.asarray(w, float)[o]
    cw = np.cumsum(w)
    return float(v[np.searchsorted(cw, cw[-1] / 2)])


def regularize_grid(desks: list[dict], spec: DeskSpec, snap: bool = True) -> tuple[list[dict], int, int]:
    """책상을 행·열 격자에 맞춘다: 같은 행은 같은 y, 같은 열은 같은 x, 방향은 하나로.
    snap=False 면 위치·방향은 검출 그대로 두고 행·열 번호(좌석 번호용)만 붙인다.

    사진(특히 대각선 사진)마다 원근이 달라 책상 위치에 오차가 있지만, 실제 교실은 행·열로 놓여 있다.
    교실 좌표(원근이 이미 풀린 평면도)에서 행·열 중심선을 찾고, 각 중심선의 위치는 정확한 책상
    (가깝고, 온전히 보이고, 점수 높은) 위주의 가중 중앙값으로 정한 뒤 모든 책상을 그 선 위로 옮긴다.
    한 칸에 둘이 겹치면 비어 있는 이웃 칸으로 보내거나(짝꿍 책상) 약한 쪽을 버린다.
    반환: (정렬된 책상들 — row, col 은 0부터, 행 수, 열 수, 자리를 못 찾은 검출들)
    """
    if not desks:
        return [], 0, 0, []
    w = np.array([d["score"] * d.get("weight", 1.0) for d in desks])
    # 고사실 책상은 벽과 나란히 놓인다 → 계산된 기울기는 검출·기준점 오차로 보고 항상 교실 축에 맞춘다
    main = 0.0
    th = np.radians(main)
    c, s = np.cos(th), np.sin(th)
    # 대표 방향으로 돌린 좌표계 (u = 행 방향, v = 칠판에서 멀어지는 방향)
    u = np.array([c * d["x"] + s * d["y"] for d in desks])
    v = np.array([-s * d["x"] + c * d["y"] for d in desks])

    # 줄이 "있는지"는 책상 개수로 정하고(가장자리에 잘린 책상이 많은 열도 사라지지 않게),
    # 줄의 "위치"는 아래에서 가중 중앙값으로 정한다
    ones = np.ones(len(desks))
    # 행 간격은 책상 깊이 + 의자 자리 이상 (고사실 줄 간격은 보통 0.9 m 이상)
    rows_c = line_centers(v, ones, 0.2, max(0.85, spec.d + 0.4), 0.8)
    r_idx = np.abs(v[:, None] - rows_c[None, :]).argmin(1)
    # 열은 여러 행에서 같은 x 에 놓인 책상들이 만든다 → 행이 여럿이면 책상 2개 몫 가까이 모인 곳만 열로 인정
    # 짝꿍 책상은 폭(0.6 m)만큼 떨어져 있지만, 사진 끝에 잘린 책상은 0.4 m 대까지 좁게 잡히기도 한다
    cols_c = line_centers(u, ones, 0.12, max(0.38, spec.w * 0.6), 1.5 if len(rows_c) > 1 else 0.8)
    c_idx = np.abs(u[:, None] - cols_c[None, :]).argmin(1)
    # 옆쪽으로 멀리 있는 짝꿍 책상은 좌우 오차가 커서 두 열이 하나로 뭉친다.
    # 한 열에 같은 행 책상이 둘씩 들어가는 일이 여러 행에서 생기면, 그 열은 짝꿍 두 열이다 → 둘로 나눈다
    split = []
    for j in range(len(cols_c)):
        mem = np.where(c_idx == j)[0]
        crowded = sum(1 for r in set(r_idx[mem]) if (r_idx[mem] == r).sum() >= 2)
        if crowded >= max(2, int(np.ceil(0.3 * len(rows_c)))):
            med = np.median(u[mem])
            lo, hi = mem[u[mem] <= med], mem[u[mem] > med]
            if len(lo) and len(hi):
                cl, cr = _wmedian(u[lo], w[lo]), _wmedian(u[hi], w[hi])
                if cr - cl < spec.w:  # 짝꿍 책상은 최소 책상 폭만큼 떨어져 있다
                    mid = (cl + cr) / 2
                    cl, cr = mid - spec.w / 2, mid + spec.w / 2
                split += [cl, cr]
                continue
        split.append(cols_c[j])
    cols_c = np.sort(split)
    c_idx = np.abs(u[:, None] - cols_c[None, :]).argmin(1)

    # 한 칸에 둘 이상: 가중치 큰 책상이 차지, 나머지는 같은 행의 빈 이웃 칸(책상 폭 안)으로, 없으면 버림
    taken: dict[tuple[int, int], int] = {}
    keep = np.zeros(len(desks), bool)
    for k in np.argsort(-w):
        cell = (int(r_idx[k]), int(c_idx[k]))
        if cell in taken:
            near = sorted(range(len(cols_c)), key=lambda j: abs(cols_c[j] - u[k]))
            cell = next(((cell[0], j) for j in near if (cell[0], j) not in taken and abs(cols_c[j] - u[k]) < spec.w), None)
            if cell is None:
                continue
            c_idx[k] = cell[1]
        taken[cell] = k
        keep[k] = True

    # 줄 위치 = 그 줄 책상들의 가중 중앙값 (봉우리보다 실제 책상에 충실)
    row_v = {r: _wmedian(v[(r_idx == r) & keep], w[(r_idx == r) & keep]) for r in set(r_idx[keep])}
    col_u = {j: _wmedian(u[(c_idx == j) & keep], w[(c_idx == j) & keep]) for j in set(c_idx[keep])}
    rows_used = sorted(row_v, key=row_v.get)
    cols_used = sorted(col_u, key=col_u.get)
    out = []
    for k in np.where(keep)[0]:
        uu, vv = col_u[c_idx[k]], row_v[r_idx[k]]
        d = dict(desks[k])
        d["detected"] = {"x": round(d["x"], 3), "y": round(d["y"], 3), "angle": round(d["angle"], 1)}
        if snap:
            d["x"], d["y"], d["angle"] = c * uu - s * vv, s * uu + c * vv, main
        d["row"], d["col"] = rows_used.index(r_idx[k]), cols_used.index(c_idx[k])
        out.append(d)
    unplaced = [{"x": round(desks[k]["x"], 3), "y": round(desks[k]["y"], 3), "score": round(desks[k]["score"], 3),
                 "near_row": int(rows_used.index(r_idx[k])) + 1 if r_idx[k] in row_v else None}
                for k in np.where(~keep)[0]]
    return out, len(rows_used), len(cols_used), unplaced


def _coarse_shift(P, R, wts, search: float, step: float = 0.1, tol: float = 0.3) -> np.ndarray:
    """두 책상 묶음이 크게(수 m) 어긋났을 때: 이동량을 격자로 훑어 가장 많은 책상이 겹치는 이동량.
    책상 줄이 등간격이라 한 줄 밀린 이동량도 꽤 겹치지만, 제대로 맞으면 겹치는 책상이 가장 많다."""
    best, best_s = np.zeros(2), -1.0
    steps = np.arange(-search, search + 1e-9, step)
    for sx in steps:
        for sy in steps:
            d = np.linalg.norm(P[:, None, :] + [sx, sy] - R[None, :, :], axis=2).min(1)
            s = float((wts * (d < tol)).sum()) - 1e-3 * np.hypot(sx, sy)  # 같으면 작은 이동
            if s > best_s:
                best, best_s = np.array([sx, sy]), s
    return best


def align_photos(desks: list[dict], radius: float = 1.0, search: float = 0.0) -> dict[int, list[float]]:
    """사진마다 보정 오차로 교실 좌표가 조금씩 밀린다 → 책상이 가장 많은 사진을 기준으로 나머지 사진의
    책상 묶음을 평행이동해 맞춘다 (가까운 책상끼리 짝지어 차이의 가중 중앙값만큼). 반환: 사진별 이동량.
    search(m): 교실 크기를 몰라 사진마다 원점이 크게 다를 수 있을 때, 먼저 이 범위를 훑어 대강 맞춘다."""
    photos = sorted({d["photo"] for d in desks})
    if len(photos) < 2:
        return {}
    ref = max(photos, key=lambda p: sum(d["weight"] for d in desks if d["photo"] == p))
    R = np.array([[d["x"], d["y"]] for d in desks if d["photo"] == ref])
    shifts = {}
    for p in photos:
        if p == ref:
            continue
        mine = [d for d in desks if d["photo"] == p]
        P = np.array([[d["x"], d["y"]] for d in mine])
        wts = np.array([d["weight"] for d in mine])
        off = _coarse_shift(P, R, wts, search) if search > 0 else np.zeros(2)
        for r in np.linspace(radius, radius / 2, 8):  # 점점 좁혀 가며 짝짓기
            Q = P + off
            dist = np.linalg.norm(Q[:, None, :] - R[None, :, :], axis=2)
            j = dist.argmin(1)
            ok = dist[np.arange(len(Q)), j] < r
            if ok.sum() < 3:
                break
            diff = R[j[ok]] - Q[ok]
            off = off + [_wmedian(diff[:, 0], wts[ok]), _wmedian(diff[:, 1], wts[ok])]
        for d, q in zip(mine, P + off):
            d["x"], d["y"] = float(q[0]), float(q[1])
        shifts[p] = [round(float(off[0]), 3), round(float(off[1]), 3)]
    return shifts


def _fit_lattice(v, w, n: int, pitch_range: tuple[float, float], offsets=(0.0,),
                 bounds: tuple[float, float] | None = None, spare: str = "center") -> np.ndarray:
    """등간격 n 묶음(중심 a, a+p, …, a+(n-1)p)을 값들에 맞춘다. 묶음마다 줄은 중심+offsets
    (짝꿍이면 ±책상 폭/2 두 줄). 각 점은 가장 가까운 줄까지 거리(최대 p/2)만큼 벌점.
    줄 간격이 일정한 고사실에서는 k-묶음보다 안정적이다 (줄 두 개가 한곳에 뭉치지 않는다).
    bounds: 줄이 들어가야 할 범위 (교실 안). spare: 검출보다 줄이 많아 맞춤이 여럿일 때 남는 줄을 둘 곳
    ("back" = 큰 쪽 — 뒷줄은 가려져 덜 잡힌다, "center" = 검출 양쪽에 고르게).
    반환: 묶음 중심 n 개."""
    v, w = np.asarray(v, float), np.asarray(w, float)
    off = np.asarray(offsets, float)
    k = np.arange(n)
    mid = float(np.average(v, weights=w)) if w.sum() > 0 else float(v.mean())
    pitches = np.arange(pitch_range[0], pitch_range[1] + 1e-9, 0.02) if n > 1 else [pitch_range[1]]
    if bounds is not None and not any(bounds[0] - off.min() <= bounds[1] - (n - 1) * p - off.max() for p in pitches):
        bounds = None  # 교실에 다 안 들어가는 배치면 범위 없이 맞춘다 (입력 검사에서 먼저 걸러짐)
    best = (np.inf, np.inf, None, None)
    for p in pitches:
        a0, a1 = v.min() - (n - 1) * p - off.max(), v.max() - off.min()
        if bounds is not None:
            a0, a1 = max(a0, bounds[0] - off.min()), min(a1, bounds[1] - (n - 1) * p - off.max())
        for a in np.arange(a0, a1 + 1e-9, 0.02):
            lines = ((a + k * p)[:, None] + off[None, :]).ravel()
            d = np.abs(v[:, None] - lines[None, :]).min(1)
            cost = round(float((w * np.minimum(d, p / 2)).sum()), 4)
            tie = -a if spare == "back" else abs(a + (n - 1) * p / 2 - mid)
            if (cost, tie) < best[:2]:
                best = (cost, tie, a, p)
    if best[2] is None:  # 범위가 좁아 후보가 없으면 범위 없이
        return _fit_lattice(v, w, n, pitch_range, offsets, None, spare)
    _, _, a, p = best
    # 거친 탐색 뒤 다듬기: 각 점을 가까운 줄에 붙이고, 그 줄의 오프셋을 빼 묶음 중심 추정값을 모아 직선으로 맞춘다
    centers_k = (a + k * p)[:, None] + off[None, :]
    flat = centers_k.ravel()
    idx = np.abs(v[:, None] - flat[None, :]).argmin(1)
    near = np.abs(v - flat[idx]) < p / 2
    grp, est = idx // len(off), v - off[idx % len(off)]
    pts = [(j, _wmedian(est[(grp == j) & near], w[(grp == j) & near])) for j in range(n) if ((grp == j) & near).any()]
    if n > 1 and len(pts) >= 2:
        jj, cc = zip(*pts)
        p2, a2 = np.polyfit(jj, cc, 1)
        if pitch_range[0] * 0.9 <= p2 <= pitch_range[1] * 1.1:
            a, p = a2, p2
    elif n == 1 and pts:
        a = pts[0][1]
    return a + k * p


# 줄 간격 탐색 범위 (m). 좌석 배치 입력 검사(fits_room)도 같은 값을 쓴다
def ROW_PITCH(spec: DeskSpec) -> tuple[float, float]:
    return max(0.8, spec.d + 0.4), 2.6


def COL_PITCH(spec: DeskSpec) -> tuple[float, float]:
    return spec.w + 0.15, 2.6


def PAIR_PITCH(spec: DeskSpec) -> tuple[float, float]:
    return 2 * spec.w + 0.3, 4.5


def fits_room(rows: int, cols: int, pairs: bool, spec: DeskSpec, room: dict) -> bool:
    """가장 좁은 간격으로도 교실에 안 들어가는 좌석 배치인지."""
    need_d = (rows - 1) * ROW_PITCH(spec)[0] + spec.d + 0.7
    if pairs and cols % 2 == 0:
        need_w = (cols // 2 - 1) * PAIR_PITCH(spec)[0] + 2 * spec.w + 0.1
    else:
        need_w = (cols - 1) * COL_PITCH(spec)[0] + spec.w + 0.1
    return need_d <= room["d"] and need_w <= room["w"]


def _keep_inside(c: np.ndarray, half: float, limit: float) -> np.ndarray:
    """격자가 벽 밖으로 나가면 간격은 두고 통째로 안쪽으로 민다 (기준점 오차로 한쪽에 몰릴 때)."""
    lo, hi = c.min() - half, c.max() + half
    if hi - lo > limit:
        return c - (lo + hi - limit) / 2  # 교실보다 넓으면 가운데 정렬
    return c - min(lo, 0.0) - max(hi - limit, 0.0)


def template_lattice(desks: list[dict], spec: DeskSpec, rows: int, cols: int, pairs: bool,
                     room: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
    """좌석 배치(행·열 수)에 맞는 등간격 격자의 행 y 들과 열 x 들. 교실 축 기준 (책상은 벽과 나란함)."""
    w = np.array([d["score"] * d.get("weight", 1.0) for d in desks])
    u = np.array([d["x"] for d in desks])
    v = np.array([d["y"] for d in desks])
    # 고사실 행·열은 등간격으로 놓인다 → 등간격 격자를 검출에 맞춘다 (먼 줄의 깊이 오차·누락에 강함)
    # 줄이 놓일 수 있는 범위: 책상이 벽 안에, 맨 뒷줄 뒤에는 앉을 자리
    rb = (spec.d / 2 + 0.1, room["d"] - spec.d / 2 - 0.6) if room else None
    cb = (spec.w / 2 + 0.05, room["w"] - spec.w / 2 - 0.05) if room else None
    row_c = _fit_lattice(v, w, rows, ROW_PITCH(spec), bounds=rb, spare="back")
    if pairs and cols % 2 == 0:
        # 짝꿍: 묶음 중심이 등간격, 묶음 안 두 책상은 중심 ±책상 폭/2 에 붙어 있다
        g = _fit_lattice(u, w, cols // 2, PAIR_PITCH(spec), offsets=(-spec.w / 2, spec.w / 2), bounds=cb)
        col_c = np.sort(np.r_[g - spec.w / 2, g + spec.w / 2])
    else:
        col_c = _fit_lattice(u, w, cols, COL_PITCH(spec), bounds=cb)
    if room:
        col_c = _keep_inside(col_c, spec.w / 2 + 0.05, room["w"])
        row_c = _keep_inside(row_c, spec.d / 2 + 0.6, room["d"])  # 뒤쪽에 앉을 자리 몫
    return row_c, col_c


def align_to_lattice(desks: list[dict], spec: DeskSpec, rows: int, cols: int, pairs: bool) -> dict[int, list[float]]:
    """좌석 배치를 알 때 여러 사진 맞추기: 사진마다 따로 격자를 맞추고(사진 안에서는 줄이 또렷하다),
    각 사진의 격자를 모든 사진 격자의 평균으로 옮기는 축별 변환(x' = ax·x + bx, y' = ay·y + by)을 책상에 적용한다.
    사진마다 보정 오차로 원점(수십 cm~1 m)과 축척(10~20 %)이 달라 그대로 합치면 줄이 번진다.
    반환: 사진별 [ax, bx, ay, by]"""
    photos = sorted({d["photo"] for d in desks})
    lat = {}
    for p in photos:
        mine = [d for d in desks if d["photo"] == p]
        if len(mine) >= max(4, rows):  # 책상이 너무 적은 사진은 격자가 불안정 → 그대로 둔다
            lat[p] = (template_lattice(mine, spec, rows, cols, pairs), sum(d["weight"] for d in mine))
    if len(lat) < 2:
        return {}
    wsum = sum(wt for _, wt in lat.values())
    target_r = sum(r * wt for (r, _), wt in lat.values()) / wsum
    target_c = sum(c * wt for (_, c), wt in lat.values()) / wsum
    out = {}
    for p, ((r, c), _) in lat.items():
        tf = []
        for src, dst in ((c, target_c), (r, target_r)):
            a, b = np.polyfit(src, dst, 1) if len(src) > 1 else (1.0, float(dst[0] - src[0]))
            if not 0.75 <= a <= 1.33:  # 축척 차이가 너무 크면 이상한 맞춤 → 평행이동만
                a, b = 1.0, float(np.mean(dst - src))
            tf += [float(a), float(b)]
        for d in desks:
            if d["photo"] == p:
                d["x"], d["y"] = tf[0] * d["x"] + tf[1], tf[2] * d["y"] + tf[3]
        out[p] = [round(t, 3) for t in tf]
    return out


def template_grid(desks: list[dict], spec: DeskSpec, rows: int, cols: int, pairs: bool, room: dict | None = None,
                  snap: bool = True):
    """좌석 배치(행 수 × 한 행 좌석 수, 짝꿍 여부)를 알 때: 그 격자를 검출 결과에 맞춘다.

    행·열 개수는 입력값 그대로, 위치만 검출에서 정한다. 짝꿍이면 두 책상이 붙어 있으므로
    묶음 중심을 찾고 ±책상 폭/2 에 두 열을 둔다. 검출되지 않은 칸도 좌석으로 만들고 detected=False 로 표시한다.
    snap=False 면 격자는 칸 나누기에만 쓴다: 찾은 책상은 검출 위치·방향 그대로, 못 찾은 칸은
    같은 열 책상들의 x · 같은 행 책상들의 y (그 행·열에 책상이 없으면 격자 위치)에 둔다.
    반환 형식은 regularize_grid 와 같다.
    """
    if len(desks) < 2:
        raise ValueError("검출된 책상이 너무 적어 좌석 배치에 맞출 수 없습니다.")
    w = np.array([d["score"] * d.get("weight", 1.0) for d in desks])
    u = np.array([d["x"] for d in desks])
    v = np.array([d["y"] for d in desks])
    main, c, s = 0.0, 1.0, 0.0  # 항상 교실 축 (regularize_grid 와 같은 이유)
    row_c, col_c = template_lattice(desks, spec, rows, cols, pairs, room)
    r_idx = np.abs(v[:, None] - row_c[None, :]).argmin(1)
    c_idx = np.abs(u[:, None] - col_c[None, :]).argmin(1)
    # 칸에서 너무 먼 검출(교탁·사물함 등 남은 오탐)은 좌석 근거로 쓰지 않는다.
    # 위치를 옮기지 않을 때는 실제 책상이 격자에서 조금 벗어나 있어도 그 칸 책상으로 본다 (줄 간격의 절반까지)
    tol_u, tol_v = spec.w, max(spec.d * 1.5, 0.6)
    if not snap:
        if cols > 1:
            tol_u = max(tol_u, float(np.diff(col_c).min()) / 2)
        if rows > 1:
            tol_v = max(tol_v, float(np.diff(row_c).min()) / 2)
    far = (np.abs(u - col_c[c_idx]) > tol_u) | (np.abs(v - row_c[r_idx]) > tol_v)
    best_of, extra = {}, []
    for r in range(rows):
        for j in range(cols):
            sup = np.where((r_idx == r) & (c_idx == j) & ~far)[0]
            if len(sup):
                best_of[r, j] = int(sup[np.argmax(w[sup])])
            extra += [int(q) for q in sup if q != best_of.get((r, j))]
    # 못 찾은 칸 자리: 같은 행·열에서 찾은 책상들의 가운데 (검출 위치를 쓸 때만)
    row_v = {r: _wmedian(v[ks], w[ks]) for r in range(rows)
             if len(ks := [k for (rr, _), k in best_of.items() if rr == r])}
    col_u = {j: _wmedian(u[ks], w[ks]) for j in range(cols)
             if len(ks := [k for (_, jj), k in best_of.items() if jj == j])}
    out = []
    for r in range(rows):
        for j in range(cols):
            best = best_of.get((r, j))
            if snap:
                uu, vv, ang = col_c[j], row_c[r], main
            elif best is not None:
                uu, vv, ang = u[best], v[best], desks[best]["angle"]
            else:
                uu, vv, ang = col_u.get(j, col_c[j]), row_v.get(r, row_c[r]), main
            out.append({
                "x": c * uu - s * vv, "y": s * uu + c * vv, "angle": ang, "row": r, "col": j,
                "score": float(desks[best]["score"]) if best is not None else 0.0,
                "detected": ({"x": round(desks[best]["x"], 3), "y": round(desks[best]["y"], 3),
                              "angle": round(desks[best]["angle"], 1)} if best is not None else None),
                "support": int(((r_idx == r) & (c_idx == j) & ~far).sum()),
            })
    # 칸에서 먼 검출 + 한 칸에 둘 이상 잡힌 나머지 → 사용자가 확인할 수 있게 남긴다
    unplaced = [{"x": round(desks[k]["x"], 3), "y": round(desks[k]["y"], 3), "score": round(desks[k]["score"], 3),
                 "near_row": int(r_idx[k]) + 1} for k in sorted([*np.where(far)[0].tolist(), *extra])]
    return out, rows, cols, unplaced


def _local(desk: dict, x: float, y: float) -> np.ndarray:
    """교실 좌표 → 책상 기준 좌표 (책상 +y = 학생이 앉는 쪽)."""
    th = np.radians(desk["angle"])
    c, s = np.cos(th), np.sin(th)
    dx, dy = x - desk["x"], y - desk["y"]
    return np.array([c * dx + s * dy, -s * dx + c * dy])


def _zone(center, angle_deg: float, size=(0.6, 0.6)) -> list[list[float]]:
    th = np.radians(angle_deg)
    c, s = np.cos(th), np.sin(th)
    half = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * [size[0] / 2, size[1] / 2]
    return (half @ np.array([[c, s], [-s, c]]) + center).round(3).tolist()


def build_twin(desks: list[dict], others: list[dict], spec: DeskSpec, room: dict, calibration: list[dict],
               seat_offset: float = 0.25, template: dict | None = None) -> dict:
    """책상·기타 객체 → 트윈 JSON (objects, seats, groups, calibration).

    template = {"rows", "cols", "pairs"} 가 있으면 그 좌석 배치 그대로, 없으면 검출에서 행·열을 찾는다.
    """
    objects, seats = [], []
    if template:
        # 입력한 행·열로 좌석을 나눈다: 칸마다 좌석 하나, 위치는 검출 그대로 (못 찾은 칸은 같은 행·열 책상 위치로)
        desks, n_rows, n_cols, unplaced = template_grid(desks, spec, template["rows"], template["cols"],
                                                        template["pairs"], room, snap=False)
    else:
        # 위치는 검출 그대로 (행·열 격자에 옮기지 않음), 행·열은 좌석 번호를 붙이는 데만 쓴다
        desks, n_rows, n_cols, unplaced = regularize_grid(desks, spec, snap=False)
    desks = sorted(desks, key=lambda d: (d["row"], d["col"]))
    for k, d in enumerate(desks):
        d["object_id"] = f"desk-{k + 1:03d}"
        objects.append({"object_id": d["object_id"], "type": "desk",
                        "pose": {"x": round(d["x"], 3), "y": round(d["y"], 3), "z": 0.0, "yaw_deg": round(d["angle"], 1)},
                        "size": {"width": spec.w, "depth": spec.d, "height": spec.h},
                        "confidence": round(d["score"], 3),
                        # 좌석 배치로 채운 칸(검출 안 됨)은 template — 사용자가 확인해야 할 자리
                        "source": d.get("source", "detector") if d["detected"] else "template",
                        "detected_pose": d["detected"]})  # 정렬 전 검출 위치 (확인용)
    counters: dict[str, int] = {}

    def add_object(o):
        counters[o["type"]] = counters.get(o["type"], 0) + 1
        o["object_id"] = f"{o['type'].replace('_', '-')}-{counters[o['type']]:03d}"
        objects.append({k: (round(v, 3) if isinstance(v, float) else v) for k, v in o.items()})
        return o["object_id"]

    # 의자는 좌석에 딸린 것만 남긴다 (아래에서 연결). 사진 두 장의 같은 의자·바닥점이 틀린 의자가 교실 곳곳에 흩어지기 때문
    chairs = [o for o in others if o["type"] == "chair"]
    for o in others:
        if o["type"] != "chair":
            add_object(o)

    # 모둠: 좌석 배치를 알면 짝꿍 여부 그대로, 모르면 책상끼리 붙어 있는(간격 5 cm 미만) 것끼리
    parent = list(range(len(desks)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    pair_cols = bool(template and template.get("pairs") and n_cols % 2 == 0)
    for i in range(len(desks)):
        for j in range(i + 1, len(desks)):
            if template:
                same = pair_cols and desks[i]["row"] == desks[j]["row"] and desks[i]["col"] // 2 == desks[j]["col"] // 2
            else:
                gx, gy = np.abs(_local(desks[i], desks[j]["x"], desks[j]["y"])) - [spec.w, spec.d]
                same = max(gx, gy) < 0.05
            if same:
                parent[find(i)] = find(j)
    roots = sorted({find(i) for i in range(len(desks))}, key=lambda r: (desks[r]["y"], desks[r]["x"]))
    group_of = {r: f"G{n + 1}" for n, r in enumerate(roots)}

    # 행: 칠판에서 가까운 줄부터, 열: 칠판을 바라볼 때 왼쪽부터 — 열 번호는 모든 행에 공통 (같은 열 = 같은 번호)
    used_chairs: set[int] = set()
    for k, d in enumerate(desks):
        row, col = d["row"] + 1, d["col"] + 1
        th = np.radians(d["angle"])
        center = np.array([d["x"], d["y"]]) + np.array([-np.sin(th), np.cos(th)]) * (spec.d / 2 + seat_offset)
        # 의자: 책상 뒤쪽(학생 쪽) 0.9 m 안에서 가장 가까운 것. 좌석 중심에 정렬해 놓고 검출 위치는 따로 남긴다
        best, bd = None, 0.9
        for n, ch in enumerate(chairs):
            if n in used_chairs:
                continue
            loc = _local(d, ch["pose"]["x"], ch["pose"]["y"])
            dist = float(np.hypot(*loc))
            if loc[1] > 0 and abs(loc[0]) < spec.w and dist < bd:
                best, bd = n, dist
        chair_id = None
        if best is not None:
            used_chairs.add(best)
            ch = chairs[best]
            chair_id = add_object({**ch, "detected_pose": {"x": round(ch["pose"]["x"], 3), "y": round(ch["pose"]["y"], 3)},
                                   "pose": {**ch["pose"], "x": round(float(center[0]), 3), "y": round(float(center[1]), 3),
                                            "yaw_deg": round(d["angle"], 1)}})
        seats.append({
            "seat_id": f"R{row}-C{col}", "label": f"{chr(64 + row)}{col}", "row": row, "col": col,
            "desk_id": d["object_id"], "chair_id": chair_id,
            "group": group_of[find(k)],
            "center": {"x": round(float(center[0]), 3), "y": round(float(center[1]), 3)},
            "zone": _zone(center, d["angle"]), "confidence": round(d["score"], 3), "detected": d["detected"] is not None,
        })
    group_sizes = [sum(1 for s in seats if s["group"] == g) for g in group_of.values()]
    # 일부 책상을 놓쳐도 흔들리지 않게 가장 흔한 묶음 크기로 판단
    common = max(set(group_sizes), key=group_sizes.count) if group_sizes else 1
    return {
        "twin_id": None, "version": 1,
        "coordinate_frame": {"origin": "board_left_floor", "unit": "meter", "x_axis": "board_right",
                             "y_axis": "room_back", "z_axis": "up"},
        "room": {"width": room["w"], "length": room["d"], "height": room["h"]},
        "desk_spec": {"width": spec.w, "depth": spec.d, "height": spec.h},
        "objects": objects,
        "seats": seats,
        # 격자에 자리를 못 찾은 검출 (한 칸에 겹쳐 남은 것) — 사용자가 확인해 추가하거나 무시
        "unplaced_detections": unplaced,
        "layout": {"rows": n_rows, "cols": n_cols, "groups": len(group_of),
                   "pattern": {1: "grid", 2: "pairs"}.get(common, "groups")},
        "calibration": calibration,
    }
