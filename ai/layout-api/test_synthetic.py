"""모델 없이 좌표 변환·배치 해석을 검증하는 합성 테스트.

실제 평면도 위에 책상을 놓고 → 가상 카메라로 사진에 투영해 바운딩박스를 만든 뒤
→ run() 으로 되돌렸을 때 원래 좌표와 행/열이 복원되는지 확인한다.

  python test_synthetic.py
"""
import numpy as np
import cv2

from main import run

ROOM_W, ROOM_D = 8.0, 7.0
DESK_W, DESK_D = 0.6, 0.4
# 교탁 쪽에서 뒤를 향해 찍은 사진: 칠판쪽 모서리가 화면 아래, 좌우는 반전
FLOOR_PX = [(1250, 760), (30, 760), (420, 230), (860, 230)]
IMG = np.zeros((800, 1280, 3), np.uint8)

world_to_img = cv2.getPerspectiveTransform(
    np.float32([[0, 0], [ROOM_W, 0], [ROOM_W, ROOM_D], [0, ROOM_D]]), np.float32(FLOOR_PX))


def project(pts):
    return cv2.perspectiveTransform(np.float32(pts).reshape(-1, 1, 2), world_to_img).reshape(-1, 2)


def fake_detection(x, y, noise=0.0, rng=None):
    """책상 상판 네 모서리를 투영해 감싸는 박스 = 탐지기가 줄 법한 bbox."""
    quad = project([(x - DESK_W / 2, y), (x + DESK_W / 2, y),
                    (x + DESK_W / 2, y + DESK_D), (x - DESK_W / 2, y + DESK_D)])
    x1, y1 = quad.min(0)
    x2, y2 = quad.max(0)
    y1 -= (y2 - y1) * 0.8  # 책상 높이만큼 위로 올라간 상판/의자까지 박스에 포함
    box = np.array([x1, y1, x2, y2])
    if rng is not None and noise:
        box += rng.normal(0, noise, 4)
    return {"bbox": tuple(map(float, box)), "score": 0.9, "polygon": None}


def check(name, truth, extra_dets=(), noise=0.0, expect_layout=None, expect_shape=None):
    rng = np.random.default_rng(0)
    dets = [fake_detection(x, y, noise, rng) for x, y in truth] + list(extra_dets)
    desks, summary = run(IMG, dets, FLOOR_PX, ROOM_W, ROOM_D, row_gap=0.5, col_gap=0.3)

    # 가장 가까운 정답과의 거리
    t = np.array(truth)
    errs = [np.min(np.hypot(t[:, 0] - d.x_m, t[:, 1] - d.y_m)) for d in desks]
    max_err = max(errs) if errs else 0.0
    ok = len(desks) == len(truth) and max_err < 0.2
    if expect_layout:
        ok &= summary["layout"] == expect_layout
    if expect_shape:
        ok &= (summary["rows"], summary["cols"]) == expect_shape
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {summary}  최대 오차 {max_err:.3f} m")
    return ok


results = []

# 1) 5행 x 6열 일반 배치
grid = [(1.0 + c * 1.2, 1.5 + r * 1.0) for r in range(5) for c in range(6)]
results.append(check("5x6 격자", grid, expect_layout="grid", expect_shape=(5, 6)))

# 2) 바운딩박스에 ±3px 노이즈
results.append(check("5x6 격자 + 노이즈", grid, noise=3.0, expect_layout="grid", expect_shape=(5, 6)))

# 3) 바닥 영역 밖 오탐(칠판 위 박스)이 섞여도 걸러지는지
outside = {"bbox": (500.0, 50.0, 700.0, 120.0), "score": 0.5, "polygon": None}
results.append(check("영역 밖 오탐 제거", grid, extra_dets=[outside], expect_shape=(5, 6)))

# 4) 2인 짝꿍 배치(책상 두 개씩 붙어 있음) → 열 간격 기준이 작으면 각각 별도 열
pairs = [(1.0 + p * 2.2 + k * 0.62, 1.5 + r * 1.0) for r in range(4) for p in range(3) for k in range(2)]
results.append(check("짝꿍 배치 4x6", pairs, expect_shape=(4, 6)))

# 5) 모둠(4개씩 마주 보기) → irregular 로 판정되어야 함
groups = []
for gx, gy in [(1.5, 1.5), (4.0, 1.5), (6.5, 1.5), (1.5, 4.0), (4.0, 4.0), (6.5, 4.0)]:
    groups += [(gx - 0.31, gy), (gx + 0.31, gy), (gx - 0.31, gy + 0.45), (gx + 0.31, gy + 0.45)]
results.append(check("모둠 배치", groups, expect_layout="irregular"))

# 6) 맨 뒷줄 일부가 가려져 빠진 경우
missing = grid[:-3]
results.append(check("뒷줄 3개 누락", missing, expect_shape=(5, 6)))

print(f"\n{sum(results)}/{len(results)} 통과")
raise SystemExit(0 if all(results) else 1)
