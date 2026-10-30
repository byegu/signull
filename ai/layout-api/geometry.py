"""픽셀 좌표 → 교실 바닥 좌표(m) 변환, 행/열 배치 해석.

모델과 무관한 순수 기하 로직이라 numpy + OpenCV 만 있으면 동작한다.

바닥 좌표계 (위에서 내려다본 평면도):
    x: 칠판을 바라보고 왼쪽 → 오른쪽 (m)
    y: 칠판 쪽 벽(0) → 교실 뒤쪽 (m)
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields

import cv2
import numpy as np


@dataclass
class Desk:
    id: int
    bbox: tuple[float, float, float, float]  # 이미지 픽셀 (x1, y1, x2, y2)
    score: float
    foot_px: tuple[float, float]  # 바닥 접점 (이미지 픽셀)
    x_m: float = 0.0
    y_m: float = 0.0
    row: int = -1
    col: int = -1
    # 인스턴스 마스크 외곽 (사진 좌표, N×2). JSON 으로는 내보내지 않는다
    polygon: np.ndarray | None = field(default=None, repr=False)

    def to_dict(self) -> dict:
        d = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "polygon"}
        d["bbox"] = [round(v, 1) for v in self.bbox]
        d["foot_px"] = [round(v, 1) for v in self.foot_px]
        d["score"] = round(self.score, 3)
        d["x_m"] = round(self.x_m, 2)
        d["y_m"] = round(self.y_m, 2)
        return d


# ---------------------------------------------------------------- 바닥 접점

def foot_point_from_bbox(bbox) -> tuple[float, float]:
    """바운딩박스 하단 중앙. 카메라에 가장 가까운 책상 다리 라인에 해당한다."""
    x1, _, x2, y2 = bbox
    return ((x1 + x2) / 2.0, float(y2))


def foot_point_from_mask(polygon: np.ndarray, bottom_ratio: float = 0.1) -> tuple[float, float]:
    """세그멘테이션 마스크 하단 bottom_ratio 구간 점들의 x 평균, y 최댓값."""
    ys = polygon[:, 1]
    y_min, y_max = ys.min(), ys.max()
    cut = y_max - (y_max - y_min) * bottom_ratio
    bottom = polygon[ys >= cut]
    return (float(bottom[:, 0].mean()), float(y_max))


# ---------------------------------------------------------------- 호모그래피

def floor_homography(image_pts, room_width_m: float, room_depth_m: float) -> np.ndarray:
    """바닥 위 4점(이미지 픽셀)을 교실 평면도 좌표로 보내는 3x3 행렬.

    image_pts 순서: 칠판쪽-왼쪽, 칠판쪽-오른쪽, 뒤쪽-오른쪽, 뒤쪽-왼쪽
    (= 직사각형 영역의 네 모서리. 교실 전체가 아니라 바닥 위 임의의 직사각형이어도 된다)
    """
    src = np.asarray(image_pts, dtype=np.float32).reshape(4, 2)
    dst = np.array(
        [[0, 0], [room_width_m, 0], [room_width_m, room_depth_m], [0, room_depth_m]],
        dtype=np.float32,
    )
    H, _ = cv2.findHomography(src, dst)
    if H is None:
        raise ValueError("호모그래피 계산 실패: 4점이 일직선에 있지 않은지 확인하세요.")
    return H


def pixels_to_floor(H: np.ndarray, pts_px) -> np.ndarray:
    pts = np.asarray(pts_px, dtype=np.float32).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(pts, H).reshape(-1, 2)


# ---------------------------------------------------------------- 배치 해석

def cluster_1d(values, gap: float) -> np.ndarray:
    """정렬 후 인접값 차이가 gap 보다 크면 새 그룹. 그룹 번호는 값이 작은 쪽부터 0."""
    values = np.asarray(values, dtype=float)
    order = np.argsort(values)
    labels = np.empty(len(values), dtype=int)
    current = 0
    for i, idx in enumerate(order):
        if i > 0 and values[idx] - values[order[i - 1]] > gap:
            current += 1
        labels[idx] = current
    return labels


def analyze_layout(desks: list[Desk], row_gap_m: float = 0.5, col_gap_m: float = 0.3) -> dict:
    """desks 의 x_m, y_m 을 이용해 row/col 을 채우고 배치 요약을 돌려준다."""
    if not desks:
        return {"layout": "empty", "rows": 0, "cols": 0, "count": 0}

    xs = np.array([d.x_m for d in desks])
    ys = np.array([d.y_m for d in desks])
    rows = cluster_1d(ys, row_gap_m)
    cols = cluster_1d(xs, col_gap_m)
    for d, r, c in zip(desks, rows, cols):
        d.row, d.col = int(r) + 1, int(c) + 1  # 1부터 시작

    n_rows, n_cols = int(rows.max()) + 1, int(cols.max()) + 1
    occupied = {(d.row, d.col) for d in desks}
    # 한 칸에 책상이 하나씩이고 격자를 대부분 채우면 일반 줄 배치로 본다
    is_grid = len(occupied) == len(desks) and len(desks) >= 0.8 * n_rows * n_cols
    return {
        "layout": "grid" if is_grid else "irregular",
        "rows": n_rows,
        "cols": n_cols,
        "count": len(desks),
    }


# ---------------------------------------------------------------- 시각화

def draw_topdown(desks: list[Desk], room_w: float, room_d: float, px_per_m: int = 80,
                 desk_w: float = 0.6, desk_d: float = 0.4) -> np.ndarray:
    """평면도 이미지. 칠판(y=0)이 위쪽."""
    margin = 40
    W = int(room_w * px_per_m) + margin * 2
    Hh = int(room_d * px_per_m) + margin * 2
    canvas = np.full((Hh, W, 3), 255, np.uint8)

    def to_px(x, y):
        return int(margin + x * px_per_m), int(margin + y * px_per_m)

    cv2.rectangle(canvas, to_px(0, 0), to_px(room_w, room_d), (120, 120, 120), 2)
    cv2.line(canvas, to_px(room_w * 0.25, 0), to_px(room_w * 0.75, 0), (40, 120, 40), 6)
    cv2.putText(canvas, "BOARD", (to_px(room_w / 2, 0)[0] - 30, margin - 12),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (40, 120, 40), 1)

    for d in desks:
        # 바닥 접점은 카메라 쪽(=칠판 쪽) 책상 모서리이므로 상판은 y 증가 방향으로 그린다
        p1 = to_px(d.x_m - desk_w / 2, d.y_m)
        p2 = to_px(d.x_m + desk_w / 2, d.y_m + desk_d)
        cv2.rectangle(canvas, p1, p2, (200, 140, 60), -1)
        cv2.rectangle(canvas, p1, p2, (120, 80, 30), 1)
        cv2.putText(canvas, f"{d.row}-{d.col}", (p1[0] + 3, p2[1] - 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.38, (255, 255, 255), 1)
    return canvas


def draw_detections(image: np.ndarray, desks: list[Desk], floor_pts=None) -> np.ndarray:
    out = image.copy()
    for d in desks:
        x1, y1, x2, y2 = map(int, d.bbox)
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 200, 255), 2)
        fx, fy = map(int, d.foot_px)
        cv2.circle(out, (fx, fy), 5, (0, 0, 255), -1)
        label = f"#{d.id} r{d.row}c{d.col} ({d.x_m:.1f},{d.y_m:.1f})m"
        cv2.putText(out, label, (x1, max(15, y1 - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 255), 1)
    if floor_pts is not None:
        pts = np.asarray(floor_pts, np.int32).reshape(-1, 1, 2)
        cv2.polylines(out, [pts], True, (0, 255, 0), 2)
    return out
