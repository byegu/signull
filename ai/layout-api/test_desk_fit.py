"""카메라 자세 복원·책상 직육면체 피팅 합성 테스트.

  .venv\\Scripts\\python -X utf8 test_desk_fit.py
"""
import numpy as np

from desk_fit import Camera, DeskSpec, camera_from_points, desk_corners, fit_desk, seat_zone

rng = np.random.default_rng(1)
W, H, F = 1200, 900, 900.0
ROOM = (8.0, 9.0)
SPEC = DeskSpec(0.6, 0.4, 0.72)


def make_camera(pos, target):
    z = (target - pos) / np.linalg.norm(target - pos)
    x = np.cross(z, [0, 0, -1.0]); x /= np.linalg.norm(x)  # 오른쪽 = 정면 × 위(-z)
    y = np.cross(z, x)
    R = np.array([x, y, z])
    K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1]])
    return Camera(K, R, -R @ pos)


# 앞-왼쪽 구석, 높이 2 m 에서 뒤-오른쪽을 향해
true_cam = make_camera(np.array([0.5, 0.4, -2.0]), np.array([6.0, 7.0, 0.0]))
room_pts = np.array([[0, 0], [ROOM[0], 0], [ROOM[0], ROOM[1]], [0, ROOM[1]]], float)
uv, depth = true_cam.project(np.c_[room_pts, np.zeros(4)])
results = []


def report(name, ok, msg):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {msg}")
    results.append(ok)


# 1) 기준점으로 카메라 복원: 앞-왼쪽(발밑)은 안 보이므로 EXIF f + 3점 / f 없이 4점(f 추정)
vis = [1, 2, 3]
cam3, src3 = camera_from_points(uv[vis], room_pts[vis], (W, H), f=F)
report("3점 + EXIF", abs(cam3.height - 2.0) < 0.01 and src3 == "exif",
       f"카메라 높이 {cam3.height:.3f} m, 위치 {cam3.center[:2].round(3)}")
# 4점을 쓸 수 있는 경우(앞-왼쪽 대신 바닥 위 다른 직사각형을 찍었다고 가정)
rect = np.array([[1.0, 2.0], [7.0, 2.0], [7.0, 8.0], [1.0, 8.0]])
ruv, _ = true_cam.project(np.c_[rect, np.zeros(4)])
cam4, src4 = camera_from_points(ruv + rng.normal(0, 1.0, ruv.shape), rect, (W, H), f=None)
report("4점, f 추정", src4 == "estimated" and abs(cam4.f - F) / F < 0.05 and abs(cam4.height - 2.0) < 0.08,
       f"f {cam4.f:.0f}px (실제 {F:.0f}), 카메라 높이 {cam4.height:.3f} m")

# 1-2) 모서리 2곳 + 벽선 점 4개, 초점거리 모름 (메신저로 받은 사진): 앞-오른쪽 구석에서 뒤-왼쪽을 향해
from desk_fit import camera_from_refs  # noqa: E402

cam_fr = make_camera(np.array([7.6, 0.5, -1.7]), np.array([2.0, 7.5, 0.0]))
back = np.array([[0, 9.0], [8.0, 9.0]])
walls = [("left", (0, 3.5)), ("left", (0, 6.5)), ("right", (8, 5.0)), ("right", (8, 7.5))]
cuv, _ = cam_fr.project(np.c_[back, np.zeros(2)])
wuv = np.array([cam_fr.project(np.array([[x, y, 0.0]]))[0][0] for _, (x, y) in walls])
noise = np.random.default_rng(5).normal(0, 2.0, (6, 2))  # 다른 테스트의 난수 흐름에 영향 주지 않도록 별도
camr, _, errr = camera_from_refs(cuv + noise[:2], back, wuv + noise[2:], [n for n, _ in walls], (W, H), ROOM)
d_pos = np.linalg.norm(camr.center - cam_fr.center)
report("모서리 2곳 + 벽선 4점 (초점거리 모름)", abs(camr.f - F) / F < 0.08 and d_pos < 0.25,
       f"f {camr.f:.0f}px (실제 {F:.0f}), 카메라 위치 오차 {d_pos * 100:.0f} cm, 높이 {camr.height:.2f} m, 기준점 오차 {errr:.1f}px")

# 2) 책상 피팅: 5행 × 6열, 약간씩 틀어진 책상. 박스는 의자 등받이 때문에 위로 조금 더 높게, 픽셀 노이즈 ±2
truth = [(1.0 + c * 1.2 + rng.normal(0, 0.05), 2.0 + r * 1.3 + rng.normal(0, 0.05), rng.normal(0, 6))
         for r in range(5) for c in range(6)]
fit_err, foot_err, ang_err, cut = [], [], [], []
for x, y, a in truth:
    uvs, _ = true_cam.project(desk_corners(x, y, np.radians(a), SPEC))
    box = np.r_[uvs.min(0), uvs.max(0)]
    box[1] -= 0.12 * (box[3] - box[1])  # 등받이
    box += rng.normal(0, 2.0, 4)
    cut.append(bool((box < 0).any() or box[2] > W or box[3] > H))
    box = np.clip(box, 0, [W, H, W, H])  # 탐지기 박스는 사진 밖으로 나가지 않는다 (가장자리 책상은 잘림)
    fd = fit_desk(cam3, box, SPEC)
    fit_err.append(np.hypot(fd["x"] - x, fd["y"] - y))
    ang_err.append(abs(fd["angle"] - a))
    # 이전 방식: 박스 하단 중앙을 바닥으로 투영
    foot = cam3.ray_to_plane(((box[0] + box[2]) / 2, box[3]))
    foot_err.append(np.hypot(foot[0] - x, foot[1] - y))
fit_err, foot_err, ang_err, cut = map(np.array, (fit_err, foot_err, ang_err, cut))
full = ~cut
report("책상 직육면체 피팅 (사진 안에 온전히 보이는 책상)",
       np.percentile(fit_err[full], 95) < 0.12 and np.median(ang_err[full]) < 5,
       f"{full.sum()}개 · 중심 오차 중앙값 {np.median(fit_err[full]) * 100:.1f} cm · 95% "
       f"{np.percentile(fit_err[full], 95) * 100:.1f} cm, 각도 오차 중앙값 {np.median(ang_err[full]):.1f}° "
       f"(이전 바닥점 방식 중앙값 {np.median(foot_err[full]) * 100:.1f} cm)")
if cut.any():
    print(f"       가장자리에 잘린 책상 {cut.sum()}개 · 중심 오차 최대 {fit_err[cut].max() * 100:.1f} cm (참고)")

# 2-2) 마스크가 있을 때 (SAM 3): 마스크 = 책상 실루엣 (의자 제외), 외곽 픽셀 노이즈 ±1.5
import cv2  # noqa: E402

m_err, m_ang = [], []
for (x, y, a), is_cut in zip(truth, cut):
    if is_cut:
        continue
    uvs, _ = true_cam.project(desk_corners(x, y, np.radians(a), SPEC))
    hull = cv2.convexHull(uvs.astype(np.float32)).reshape(-1, 2) + rng.normal(0, 1.5, (1, 2))
    fd = fit_desk(cam3, None, SPEC, polygon=hull)
    m_err.append(np.hypot(fd["x"] - x, fd["y"] - y))
    m_ang.append(abs(fd["angle"] - a))
m_err, m_ang = np.array(m_err), np.array(m_ang)
report("책상 피팅 + 마스크 (SAM 3)", np.percentile(m_err, 95) < np.percentile(fit_err[full], 95) and np.median(m_ang) < 4,
       f"중심 오차 중앙값 {np.median(m_err) * 100:.1f} cm · 95% {np.percentile(m_err, 95) * 100:.1f} cm, "
       f"각도 오차 중앙값 {np.median(m_ang):.1f}° (박스만: 95% {np.percentile(fit_err[full], 95) * 100:.1f} cm)")

# 3) 좌석 영역: 책상 뒤쪽 0.45 m
center, poly = seat_zone({"x": 3.0, "y": 4.0, "angle": 0.0}, SPEC)
report("좌석 영역", np.allclose(center, [3.0, 4.45]) and np.allclose(poly[0], [2.7, 4.15]), f"중심 {center}, 첫 꼭짓점 {poly[0]}")

# 4) 벽 객체: 오른쪽 벽(x=8)의 문 — 폭 0.9 m, 높이 2.1 m, y=6.5 중심
from twin import build_twin, place_floor_object, place_wall_object  # noqa: E402

room = {"w": ROOM[0], "d": ROOM[1], "h": 2.8}
door3 = np.array([[8, 6.05, 0], [8, 6.95, 0], [8, 6.95, -2.1], [8, 6.05, -2.1]])
duv, _ = true_cam.project(door3)
door = place_wall_object(cam3, np.r_[duv.min(0), duv.max(0)], "door", room)
ok = door and door["wall"] == "right" and abs(door["pose"]["y"] - 6.5) < 0.1 and abs(door["size"]["height"] - 2.1) < 0.15
report("벽 객체(문) 위치", bool(ok), f"{door and (door['wall'], door['pose'], door['size'])}")

# 5) 바닥 객체: (3, 5) 에 선 높이 1.0 m 교탁 (카메라 쪽 앞면 하단 = 박스 아래, 윗면 = 박스 위)
td3 = desk_corners(3.0, 5.0, 0.0, DeskSpec(1.0, 0.6, 1.0))
tuv, _ = true_cam.project(td3)
td = place_floor_object(cam3, np.r_[tuv.min(0), tuv.max(0)], "teacher_desk", room)
ok = td and np.hypot(td["pose"]["x"] - 3.0, td["pose"]["y"] - 5.0) < 0.5 and abs(td["size"]["height"] - 1.0) < 0.3
report("바닥 객체(교탁) 위치·높이", bool(ok), f"{td and (td['pose'], td['size'])}")

# 6) 트윈: 짝꿍 책상 2쌍 + 의자 → 묶음 2개(pairs), 좌석 R1-C1…, 의자 짝짓기
desks = [{"x": x, "y": 2.0, "angle": 0.0, "score": 0.9} for x in (1.0, 1.6, 3.0, 3.6)]
chairs = [{"type": "chair", "pose": {"x": x, "y": 2.55, "z": 0.0, "yaw_deg": 0.0},
           "size": {"width": 0.42, "depth": 0.42, "height": 0.8}, "confidence": 0.5} for x in (1.0, 3.6)]
tw = build_twin(desks, chairs, SPEC, room, [])
seat_ids = [s["seat_id"] for s in tw["seats"]]
ok = (tw["layout"]["pattern"] == "pairs" and tw["layout"]["groups"] == 2 and seat_ids == ["R1-C1", "R1-C2", "R1-C3", "R1-C4"]
      and tw["seats"][0]["chair_id"] == "chair-001" and tw["seats"][1]["chair_id"] is None)
report("트윈 조립 (모둠·좌석·의자)", ok, f"{tw['layout']}, 좌석 {seat_ids}, 의자 {[s['chair_id'] for s in tw['seats']]}")

# 7) 행·열 정렬: 짝꿍 3묶음 × 5행, 대각선 사진(앞-오른쪽 구석)이라 멀수록 오차가 큼, 3개 누락 + 중복 1개
grng = np.random.default_rng(11)
cols_x = [1.0, 1.6, 3.4, 4.0, 5.8, 6.4]
rows_y = [2.0 + 1.3 * r for r in range(5)]
cam_xy = np.array([7.6, 0.5])
truth_g, noisy = {}, []
for r, yy in enumerate(rows_y):
    for c, xx in enumerate(cols_x):
        if (r, c) in {(1, 0), (3, 4), (4, 1)}:
            continue  # 가려서 못 찾은 책상
        dist = np.hypot(xx - cam_xy[0], yy - cam_xy[1])
        sd = 0.03 + 0.025 * dist
        truth_g[(r, c)] = (xx, yy)
        noisy.append({"x": xx + grng.normal(0, sd), "y": yy + grng.normal(0, sd), "angle": grng.normal(0, 4),
                      "score": 0.8, "weight": 1 / (1 + (dist / 6) ** 2)})
noisy.append({**noisy[7], "x": noisy[7]["x"] + 0.08, "score": 0.5})  # 같은 책상이 한 번 더 잡힘
tw = build_twin(noisy, [], SPEC, room, [])
desks_t = {o["object_id"]: o for o in tw["objects"] if o["type"] == "desk"}
by_row, by_col, errs = {}, {}, []
for s_ in tw["seats"]:
    p = desks_t[s_["desk_id"]]["pose"]
    by_row.setdefault(s_["row"], set()).add(p["y"])
    by_col.setdefault(s_["col"], set()).add(p["x"])
    tx, ty = truth_g[(s_["row"] - 1, s_["col"] - 1)]
    errs.append(np.hypot(p["x"] - tx, p["y"] - ty))
raw_err = [np.hypot(d["x"] - truth_g[k][0], d["y"] - truth_g[k][1]) for d, k in zip(noisy, truth_g)]
# 위치는 검출 그대로 (행·열 격자로 옮기지 않음), 행·열은 좌석 번호에만 쓴다
moved = max(min(np.hypot(desks_t[s_["desk_id"]]["pose"]["x"] - d["x"], desks_t[s_["desk_id"]]["pose"]["y"] - d["y"])
                for d in noisy) for s_ in tw["seats"])
report("검출 위치 그대로 + 행·열 좌석 번호", moved < 0.001 and tw["layout"]["rows"] == 5 and tw["layout"]["cols"] == 6
       and len(tw["seats"]) == len(truth_g) and abs(np.mean(errs) - np.mean(raw_err)) < 0.02,
       f"{tw['layout']['rows']}행 × {tw['layout']['cols']}열, 좌석 {len(tw['seats'])}/{len(truth_g)}, "
       f"검출에서 옮긴 거리 최대 {moved * 100:.1f} cm, 좌석 번호 기준 오차 평균 {np.mean(errs) * 100:.0f} cm "
       f"(검출 오차 {np.mean(raw_err) * 100:.0f} cm — 번호가 맞으면 같다)")

# 8) 사진 두 장 합치기 + 좌석 배치(5행 × 6석, 짝꿍): 두 번째 사진 보정이 (0.4, -0.3) m 밀림, 각자 몇 개씩 놓침
from server import merge_desks  # noqa: E402
from twin import align_photos  # noqa: E402

prng = np.random.default_rng(21)
grid_xy = [(x, y) for y in rows_y for x in cols_x]
photo_desks = []
for p, (shift, miss) in enumerate([((0, 0), {3, 17, 26}), ((0.4, -0.3), {0, 11, 20, 29})]):
    for k, (x, y) in enumerate(grid_xy):
        if k in miss:
            continue
        photo_desks.append({"x": x + shift[0] + prng.normal(0, 0.06), "y": y + shift[1] + prng.normal(0, 0.06),
                            "angle": prng.normal(0, 3), "score": 0.8, "weight": 1.0, "photo": p})
photo_desks.append({"x": 3.7, "y": 0.9, "angle": 0.0, "score": 0.6, "weight": 1.0, "photo": 0})  # 남은 오탐 하나
shift = align_photos(photo_desks)
merged = merge_desks(photo_desks)
tw_free = build_twin([dict(d) for d in merged], [], SPEC, room, [])
dt = [o["pose"] for o in tw_free["objects"] if o["type"] == "desk"]
# 실제 30칸 각각에 가장 가까운 책상까지 거리 (사진 2 보정 후 합친 위치)
terr = [min(np.hypot(p["x"] - x, p["y"] - y) for p in dt) for x, y in grid_xy]
ok = np.hypot(*np.subtract(shift[1], (-0.4, 0.3))) < 0.08 and max(terr) < 0.15
report("사진 2장 정렬·병합 (5×6 짝꿍)", ok,
       f"2번 사진 보정 {shift[1]} (실제 [-0.4, 0.3]), 병합 {len(merged)}개 → {tw_free['layout']['rows']}×{tw_free['layout']['cols']} "
       f"{len(tw_free['seats'])}석, 실제 칸마다 가장 가까운 책상 오차 최대 {max(terr) * 100:.0f} cm")

# 6) 교실 크기를 모를 때: 모서리(0/1 비율) + 벽선 점으로 모양을, 책상 규격으로 축척을 구한다
from types import SimpleNamespace  # noqa: E402

from desk_fit import scale_from_desks  # noqa: E402

walls6 = [("left", (0, 3.5)), ("left", (0, 6.5)), ("right", (8, 5.0)), ("right", (8, 7.5)), ("back", (4.0, 9.0))]
wuv6 = np.array([cam_fr.project(np.array([[x, y, 0.0]]))[0][0] for _, (x, y) in walls6])
cam_u, _, err_u = camera_from_refs(cuv, [[0, 1], [1, 1]], wuv6, [n for n, _ in walls6], (W, H), None, f=F)
boxes = []
for x, y, a in truth:
    uvs, z = cam_fr.project(desk_corners(x, y, np.radians(a), SPEC))
    if (z > 0).all():
        b = np.r_[uvs.min(0), uvs.max(0)]
        if (b[:2] > 0).all() and b[2] < W and b[3] < H:
            boxes.append(SimpleNamespace(bbox=b + rng.normal(0, 1.0, 4), polygon=None))
cam_s, _ = scale_from_desks(cam_u, boxes[:12], SPEC)
# 앞벽(칠판 벽)이 안 보이는 사진이라 교실 세로(원점 위치)는 정해지지 않는다 → 보이는 것만 확인:
# 가로, 카메라 높이, 카메라~뒷벽 거리 (= 책상들의 뒷벽 기준 위치)
w_err = abs(cam_s.room[0] - ROOM[0])
h_err = abs(cam_s.height - cam_fr.height)
back_err = abs((cam_s.room[1] - cam_s.center[1]) - (ROOM[1] - cam_fr.center[1]))
report("교실 크기 모름 (기준점 + 책상 규격으로 축척)", w_err < 0.3 and h_err < 0.15 and back_err < 0.3,
       f"가로 {cam_s.room[0]:.2f} m (실제 {ROOM[0]}), 카메라 높이 {cam_s.height:.2f} m (실제 {cam_fr.height:.2f}), "
       f"카메라~뒷벽 오차 {back_err * 100:.0f} cm, 기준점 오차 {err_u:.1f}px")

# 7) 좌석 배치를 알 때 사진 2장의 원점·축척이 다르면(보정 오차) 사진별 격자로 맞춘다
from twin import align_to_lattice, template_grid  # noqa: E402

gx, gy = [1.2, 1.8, 3.2, 3.8, 5.2, 5.8], [1.5, 2.6, 3.7, 4.8, 5.9]
lat_desks = []
for p, (sx, ox, sy, oy) in enumerate([(1.0, 0.0, 1.0, 0.0), (1.12, -0.5, 0.86, 0.7)]):
    for x in gx:
        for y in gy:
            if rng.random() < 0.8:  # 사진마다 일부 책상은 못 찾음
                lat_desks.append({"x": sx * x + ox + rng.normal(0, 0.05), "y": sy * y + oy + rng.normal(0, 0.05),
                                  "angle": 0.0, "score": 0.9, "weight": 1.0, "photo": p})
tf = align_to_lattice(lat_desks, SPEC, 5, 6, True)
cells, *_ = template_grid(lat_desks, SPEC, 5, 6, True)
# 기준이 두 사진의 평균이라 절대 위치는 조금 옮겨질 수 있다 → 줄 간격과 칸마다 검출 여부를 본다
pitch_y = np.diff(sorted({round(c_["y"], 3) for c_ in cells})).mean()
found = sum(c_["detected"] is not None for c_ in cells)
report("좌석 배치 + 사진별 원점·축척 차이 (격자로 맞춤)", abs(pitch_y - 1.1 * (1 + 0.86) / 2) < 0.08 and found >= 28,
       f"줄 간격 {pitch_y:.2f} m (두 사진 평균 {1.1 * (1 + 0.86) / 2:.2f}), 검출된 칸 {found}/30, 변환 {tf}")

# 8) 행·열을 입력하면 좌석은 정확히 행 × 열, 위치·방향은 검출 그대로 (못 찾은 칸은 같은 행·열 책상 위치로 채움)
scattered = [{"x": x + rng.normal(0, 0.15), "y": y + rng.normal(0, 0.15), "angle": float(rng.normal(0, 8)),
              "score": 0.9, "weight": 1.0, "photo": 0}
             for x in gx for y in gy if rng.random() < 0.7]
tw_t = build_twin([dict(d) for d in scattered], [], SPEC, {"w": 7.0, "d": 7.5, "h": 2.8}, [],
                  template={"rows": 5, "cols": 6, "pairs": True})
labels = sorted(s["label"] for s in tw_t["seats"])
seen = {(round(d["x"], 3), round(d["y"], 3)) for d in scattered}
poses = {o["object_id"]: o["pose"] for o in tw_t["objects"]}
kept = [poses[s["desk_id"]] for s in tw_t["seats"] if s["detected"]]
report("행·열 입력 → 좌석 수 고정, 위치는 검출 그대로",
       len(tw_t["seats"]) == 30 and labels[0] == "A1" and labels[-1] == "E6" and len(kept) == len(scattered)
       and all((p["x"], p["y"]) in seen for p in kept) and any(p["yaw_deg"] != 0 for p in kept),
       f"좌석 {len(tw_t['seats'])}, 검출 그대로 {len(kept)}/{len(scattered)}")

# 9) 3 × 3 을 넣으면 책상이 더 잡혀도(오탐·한 책상 중복) 정확히 9석, 못 찾은 칸은 같은 행·열 책상 위치로
g3 = [{"x": x + rng.normal(0, 0.1), "y": y + rng.normal(0, 0.1), "angle": 0.0, "score": 0.9, "weight": 1.0, "photo": 0}
      for y in (1.5, 3.0, 4.5) for x in (1.5, 3.5, 5.5)]
del g3[4]  # 가운데(B2) 책상은 못 찾음
noise = [{"x": 1.55, "y": 1.55, "angle": 0.0, "score": 0.4, "weight": 1.0, "photo": 0},
         {"x": 3.5, "y": 6.9, "angle": 0.0, "score": 0.5, "weight": 1.0, "photo": 0}]
tw3 = build_twin([dict(d) for d in g3 + noise], [], SPEC, {"w": 7.0, "d": 7.5, "h": 2.8}, [],
                 template={"rows": 3, "cols": 3, "pairs": False})
by_label = {s["label"]: s for s in tw3["seats"]}
mid_pose = next(o["pose"] for o in tw3["objects"] if o["object_id"] == by_label["B2"]["desk_id"])
col2_x = [g3[k]["x"] for k in (1, 6)]  # 같은 열(A2, C2)
row2_y = [g3[k]["y"] for k in (3, 4)]  # 같은 행(B1, B3)
report("3 × 3 입력 → 정확히 9석",
       len(tw3["seats"]) == 9 and sum(s["detected"] for s in tw3["seats"]) == 8 and not by_label["B2"]["detected"]
       and min(col2_x) - 0.01 <= mid_pose["x"] <= max(col2_x) + 0.01
       and min(row2_y) - 0.01 <= mid_pose["y"] <= max(row2_y) + 0.01,
       f"좌석 {len(tw3['seats'])}, 뺀 검출 {len(tw3['unplaced_detections'])}, "
       f"B2 채움 ({mid_pose['x']:.2f}, {mid_pose['y']:.2f})")

print(f"\n{sum(results)}/{len(results)} 통과")
raise SystemExit(0 if all(results) else 1)
