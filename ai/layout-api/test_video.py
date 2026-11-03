"""영상 등록 계산(video.py) 합성 테스트: 직육면체 책상·칠판이 있는 교실을 광선 추적으로 그려 모델 결과를 흉내 낸다.

  .venv\\Scripts\\python -m pytest -q test_video.py
"""
import cv2
import numpy as np
import pytest

from desk_fit import DeskSpec
from video import Track, View, analyze_video, fit_floor, scale_from_markers

SPEC = DeskSpec(0.6, 0.4, 0.72)
ROOM_W, ROOM_D, ROOM_H = 8.0, 9.0, 2.8
W, H, F = 160, 120, 130.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1.0]])
# 5행 × 6석 (짝꿍 3묶음). 교실 좌표 (x 오른쪽, y 뒤쪽)
DESKS = [(cx + s, 2.0 + 1.2 * r) for r in range(5) for cx in (1.5, 4.0, 6.5) for s in (-0.3, 0.3)]
BOARD_ID = 100


def world(x, y, z):
    """교실 좌표 (x, y 뒤쪽, 높이) → 오른손 world (y 를 뒤집는다: 칠판을 바라볼 때 x 가 오른쪽)."""
    return np.array([x, -y, z], float)


def boxes():
    out = []
    for k, (x, y) in enumerate(DESKS):
        out.append((k, world(x - SPEC.w / 2, y + SPEC.d / 2, 0), world(x + SPEC.w / 2, y - SPEC.d / 2, SPEC.h)))
    out.append((BOARD_ID, world(2.5, 0.02, 0.9), world(5.5, 0.0, 2.0)))
    return out


def look_at(pos, target, roll=0.0):
    """OpenCV 카메라 자세 (camera → world 4×4)."""
    z = target - pos
    z /= np.linalg.norm(z)
    x = np.cross(z, [0, 0, 1.0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.c_[x, y, z]
    c, s = np.cos(roll), np.sin(roll)
    R = R @ np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = R, pos
    return T


def render(pose):
    """z 깊이와 물체 번호 지도 (-1 = 벽·바닥)."""
    us, vs = np.meshgrid(np.arange(W), np.arange(H))
    rays = (np.linalg.inv(K) @ np.vstack([us.ravel(), vs.ravel(), np.ones(W * H)]))  # z = 1
    d = pose[:3, :3] @ rays
    o = pose[:3, 3][:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        room_lo, room_hi = world(0, ROOM_D, 0), world(ROOM_W, 0, ROOM_H)
        t1, t2 = (room_lo[:, None] - o) / d, (room_hi[:, None] - o) / d
        depth = np.nanmin(np.where(np.isfinite(np.maximum(t1, t2)), np.maximum(t1, t2), np.inf), axis=0)
        ids = np.full(W * H, -1)
        for k, a, b in boxes():
            lo, hi = np.minimum(a, b)[:, None], np.maximum(a, b)[:, None]
            t1, t2 = (lo - o) / d, (hi - o) / d
            tmin = np.nanmax(np.minimum(t1, t2), axis=0)
            tmax = np.nanmin(np.maximum(t1, t2), axis=0)
            hit = (tmax >= tmin) & (tmin > 0.05) & (tmin < depth)
            depth[hit], ids[hit] = tmin[hit], k
    return depth.reshape(H, W), ids.reshape(H, W)


def walk(n=24, height=1.4):
    """교실 둘레를 걸으며 가운데를 보는 카메라들."""
    path = []
    corners = [(0.7, 0.9), (7.3, 0.9), (7.3, 8.4), (0.7, 8.4)]
    per = np.cumsum([0] + [np.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(corners, corners[1:] + corners[:1])])
    for s in np.linspace(0, per[-1], n, endpoint=False):
        i = np.searchsorted(per, s, side="right") - 1
        a, b = np.array(corners[i]), np.array(corners[(i + 1) % 4])
        p = a + (b - a) * (s - per[i]) / (per[i + 1] - per[i])
        path.append(look_at(world(*p, height), world(4.0, 4.5, 0.4), roll=0.05 * np.sin(s)))
    return path


def scene(poses, scale=0.8, seed=3, board=True, merge_pair=True, reid=True):
    """모델 결과 흉내: 알 수 없는 회전·이동·크기(모델 단위)로 옮긴 키프레임과 추적 마스크."""
    rng = np.random.default_rng(seed)
    q = np.linalg.qr(rng.normal(size=(3, 3)))[0]
    Rm = q * np.sign(np.linalg.det(q))  # det = +1 (손 방향 유지)
    tm = rng.normal(size=3) * 3
    views, tracks = [], []
    for f, pose in enumerate(poses):
        depth, ids = render(pose)
        P = np.eye(4)
        P[:3, :3], P[:3, 3] = Rm @ pose[:3, :3], scale * Rm @ pose[:3, 3] + tm
        views.append(View(frame=f * 3, K=K, pose=P, depth=depth * scale))
        for k in np.unique(ids):
            if k < 0 or (k == BOARD_ID and not board):
                continue
            mask = ids == k
            if mask.sum() < 30:
                continue
            tid = int(k)
            if merge_pair and k == 1:
                tid = 0  # 짝꿍 두 책상을 한 번호로 잡음
            if reid and k == 10 and f >= len(poses) // 2:
                tid = 210  # 다시 보여 새 번호
            tracks.append(Track(frame=f * 3, id=tid, label="board" if k == BOARD_ID else "desk", score=0.9, mask=mask))
    # 같은 프레임·같은 번호는 마스크를 합친다 (추적기는 번호 하나에 마스크 하나)
    merged: dict[tuple[int, int], Track] = {}
    for t in tracks:
        key = (t.frame, t.id)
        if key in merged:
            merged[key].mask = merged[key].mask | t.mask
        else:
            merged[key] = t
    return views, list(merged.values()), Rm, tm


def match(result, tol):
    got = np.array([[d["x"], d["y"]] for d in result["desks"]])
    errs = [np.min(np.linalg.norm(got - np.array(p), axis=1)) for p in DESKS]
    return got, np.array(errs)


def test_floor_plane_found_in_model_frame():
    views, _, Rm, tm = scene(walk(12))
    n, d = fit_floor(views)
    true_n = Rm @ np.array([0, 0, 1.0])
    assert np.degrees(np.arccos(min(1.0, n @ true_n))) < 1.0
    assert abs(n @ tm + d) < 0.02  # world 원점(바닥 위)은 높이 0


def test_desks_from_walk():
    views, tracks, *_ = scene(walk())
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H})
    got, errs = match(res, 0.1)
    assert res["info"]["scale"]["source"] == "desk_height"
    assert abs(res["info"]["scale"]["value"] - 1 / 0.8) < 0.02
    assert len(got) == len(DESKS)  # 짝꿍 한 번호는 나누고, 새 번호를 받은 책상은 합친다
    # 160×120 합성 사진이라 먼 책상은 상판 점이 적다: 대부분 2 cm 안, 가장 큰 오차도 12 cm 안
    assert errs.max() < 0.12 and np.median(errs) < 0.03, errs
    assert abs(res["room"]["w"] - ROOM_W) < 0.3 and abs(res["room"]["d"] - ROOM_D) < 0.3
    assert all(abs(d["angle"]) < 2 for d in res["desks"])
    assert 1.3 < res["info"]["camera_height"] < 1.5
    assert not [w for w in res["warnings"] if "칠판" in w or "제자리" in w]


def test_room_size_input_anchors_front_at_board():
    views, tracks, *_ = scene(walk())
    res = analyze_video(views, tracks, SPEC, {"w": ROOM_W, "d": ROOM_D, "h": ROOM_H})
    _, errs = match(res, 0.1)
    assert res["room"]["w"] == ROOM_W and not res["room_estimated"]
    assert errs.max() < 0.15, errs


def test_without_board_warns_front():
    views, tracks, *_ = scene(walk(), board=False)
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H})
    assert any("칠판" in w for w in res["warnings"])
    assert len(res["desks"]) == len(DESKS)


def test_spinning_in_place_warns():
    poses = [look_at(world(4.0, 1.0, 1.4), world(4.0 + 3 * np.sin(a), 1.0 + 3 * np.cos(a), 0.3))
             for a in np.linspace(-1.2, 1.2, 12)]
    views, tracks, *_ = scene(poses)
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H})
    assert any("제자리" in w for w in res["warnings"])


def test_too_few_views():
    views, tracks, *_ = scene(walk(2))
    with pytest.raises(ValueError):
        analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H})


def test_marker_scale():
    """바닥의 AprilTag 를 1 m 위에서 내려다본 사진: 실제 거리 ÷ 모델 깊이 = 모델 크기 보정값."""
    gw, gh, f, model = 640, 480, 500.0, 0.8
    Kg = np.array([[f, 0, gw / 2], [0, f, gh / 2], [0, 0, 1.0]])
    tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), 3, 200)
    side = f * 0.12 / 1.0
    c = np.array([gw / 2 + 40, gh / 2 - 30])
    dst = np.array([c + [-side / 2, -side / 2], c + [side / 2, -side / 2], c + [side / 2, side / 2], c + [-side / 2, side / 2]])
    Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [200, 0], [200, 200], [0, 200]]), dst.astype(np.float32))
    gray = cv2.warpPerspective(tag, Hm, (gw, gh), borderValue=255)
    view = View(frame=0, K=Kg / [[4], [4], [1]], pose=np.eye(4), depth=np.full((gh // 4, gw // 4), 1.0 * model))
    s = scale_from_markers([view], {0: gray})
    assert len(s) == 1 and abs(s[0] - 1 / model) < 0.03


class FakeModels:
    """합성 장면 결과를 돌려주는 가짜 추적기·재구성 모델 (서버 작업 흐름 확인용)."""
    name = "fake"

    def __init__(self, views, tracks):
        self.views, self.tracks = views, tracks

    def reconstruct(self, frames, indices):
        assert [v.frame for v in self.views] == indices
        return self.views

    def track(self, frames, keep, progress=None):
        progress and progress(1.0)
        return [t for t in self.tracks if t.frame in keep]


def test_video_job_returns_layout_result():
    import json

    import server
    views, tracks, *_ = scene(walk())
    n_frames = views[-1].frame + 1
    jpg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()
    meta = json.dumps({"keyframes": [v.frame for v in views], "room": {"w": None, "d": None, "h": ROOM_H},
                       "desk": {"w": 0.6, "d": 0.4, "h": 0.72}, "template": {"rows": 5, "cols": 6, "pairs": True}})
    vm = server.parse_video_meta(meta, n_frames)
    job = {"status": "queued", "step": "", "progress": 0.0, "result": None, "error": None}
    fake = FakeModels(views, tracks)
    server.run_video_job(job, [jpg] * n_frames, vm, models=(fake, fake))
    assert job["status"] == "done", job["error"]
    r = job["result"]
    assert len(r["seats"]) == 30 and all(s["detected"] for s in r["seats"])
    assert r["seats"][0]["label"] == "A1" and r["grid"] == {"rows": 5, "cols": 6}
    assert r["video"]["scale"]["source"] == "desk_height" and r["preview"].startswith("data:image/jpeg")


def test_video_meta_errors():
    import json

    import server
    room = {"w": None, "d": None, "h": 2.8}
    with pytest.raises(ValueError):
        server.parse_video_meta(json.dumps({"room": room}), 10)  # keyframes 없음
    with pytest.raises(ValueError):
        server.parse_video_meta(json.dumps({"room": room, "keyframes": [0, 5, 10]}), 10)  # 범위 밖
    with pytest.raises(ValueError):
        server.parse_video_meta(json.dumps({"room": room, "keyframes": [0, 1]}), 10)  # 너무 적음
