"""영상 등록 계산(video.py) 합성 테스트: 직육면체 책상·칠판이 있는 교실을 광선 추적으로 그려 모델 결과를 흉내 낸다.

  .venv\\Scripts\\python -m pytest -q test_video.py
"""
from dataclasses import replace

import cv2
import numpy as np
import pytest

import video
from desk_fit import DeskSpec
from video import (Track, View, analyze_video, desk_rect, fit_floor, marker_hits, pick_template_block,
                   scale_from_markers, sensor_positions, split_rect)
from video import merge_close

SPEC = DeskSpec(0.6, 0.4, 0.72)
ROOM_W, ROOM_D, ROOM_H = 8.0, 9.0, 2.8
W, H, F = 160, 120, 130.0
K = np.array([[F, 0, W / 2], [0, F, H / 2], [0, 0, 1.0]])
# 5행 × 6석 (짝꿍 3묶음). 교실 좌표 (x 오른쪽, y 뒤쪽)
DESKS = [(cx + s, 2.0 + 1.2 * r) for r in range(5) for cx in (1.5, 4.0, 6.5) for s in (-0.3, 0.3)]
# 물체 번호: 책상 0~, 칠판 100~ (추적함), 의자 등 1000~ (추적하지 않고 가리기만)
BOARD_ID, CLUTTER_ID = 100, 1000
FRONT_BOARD = (BOARD_ID, (2.5, 0.0, 0.9), (5.5, 0.02, 2.0))


def world(x, y, z):
    """교실 좌표 (x, y 뒤쪽, 높이) → 오른손 world (y 를 뒤집는다: 칠판을 바라볼 때 x 가 오른쪽)."""
    return np.array([x, -y, z], float)


def boxes(desks, extras):
    """(번호, world 아래 모서리, world 위 모서리). extras: (번호, 교실 좌표 한 모서리, 반대 모서리)."""
    out = [(k, world(x - SPEC.w / 2, y + SPEC.d / 2, 0), world(x + SPEC.w / 2, y - SPEC.d / 2, SPEC.h))
           for k, (x, y) in enumerate(desks)]
    return out + [(k, world(*a), world(*b)) for k, a, b in extras]


def chairs(desks):
    """책상마다 뒤에 붙은 의자 (0.4 × 0.4, 높이 0.85) — 벽 찾기를 헷갈리게 하는 물체."""
    return [(CLUTTER_ID + k, (x - 0.2, y + 0.25, 0.0), (x + 0.2, y + 0.65, 0.85)) for k, (x, y) in enumerate(desks)]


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


def render(pose, desks=DESKS, extras=(FRONT_BOARD,), window=False):
    """z 깊이와 물체 번호 지도 (-1 = 벽·바닥).
    window: 오른쪽 벽 높이 1.0~2.3 m 가 창문 → 그 너머 6 m 밖 건물이 보인다."""
    us, vs = np.meshgrid(np.arange(W), np.arange(H))
    rays = (np.linalg.inv(K) @ np.vstack([us.ravel(), vs.ravel(), np.ones(W * H)]))  # z = 1
    d = pose[:3, :3] @ rays
    o = pose[:3, 3][:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        room_lo, room_hi = world(0, ROOM_D, 0), world(ROOM_W, 0, ROOM_H)
        t1, t2 = (room_lo[:, None] - o) / d, (room_hi[:, None] - o) / d
        depth = np.nanmin(np.where(np.isfinite(np.maximum(t1, t2)), np.maximum(t1, t2), np.inf), axis=0)
        if window:
            p = o + d * depth
            glass = (np.abs(p[0] - ROOM_W) < 1e-6) & (p[2] > 1.0) & (p[2] < 2.3)
            depth[glass] = ((ROOM_W + 6 - o[0]) / d[0])[glass]
        ids = np.full(W * H, -1)
        for k, a, b in boxes(desks, extras):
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


def scene(poses, scale=0.8, seed=3, board=True, merge_pair=True, reid=True, desks=DESKS, extras=None,
          window=False, noise=0.0, drift=None):
    """모델 결과 흉내: 알 수 없는 회전·이동·크기(모델 단위)로 옮긴 키프레임과 추적 마스크.
    noise: 깊이 오차. 모델 깊이 오차는 대부분 장면 전체 비율이라 키프레임마다 noise(0.01 = 1%)만큼 흔들고,
    픽셀마다 그 절반을 더한다.
    drift: 이 책상 번호가 영상 후반에 그 책상 뒤 의자로 옮겨 붙는다 (SAM 3 추적이 실제 영상에서 그랬다)."""
    rng = np.random.default_rng(seed)
    q = np.linalg.qr(rng.normal(size=(3, 3)))[0]
    Rm = q * np.sign(np.linalg.det(q))  # det = +1 (손 방향 유지)
    tm = rng.normal(size=3) * 3
    if extras is None:
        extras = [FRONT_BOARD] if board else []
    views, tracks = [], []
    for f, pose in enumerate(poses):
        depth, ids = render(pose, desks, extras, window)
        if noise:
            depth = depth * (1 + rng.normal(0, noise)) * (1 + rng.normal(0, noise / 2, depth.shape))
        P = np.eye(4)
        P[:3, :3], P[:3, 3] = Rm @ pose[:3, :3], scale * Rm @ pose[:3, 3] + tm
        views.append(View(frame=f * 3, K=K, pose=P, depth=depth * scale))
        late = drift is not None and f >= len(poses) // 2
        for k in np.unique(ids):
            if late and k == CLUTTER_ID + drift:
                tracks.append(Track(frame=f * 3, id=drift, label="desk", score=0.9, mask=ids == k))
                continue
            if k < 0 or k >= CLUTTER_ID or (late and k == drift):
                continue
            mask = ids == k
            if mask.sum() < 30:
                continue
            tid = int(k)
            if merge_pair and k == 1:
                tid = 0  # 짝꿍 두 책상을 한 번호로 잡음
            if reid and k == 10 and f >= len(poses) // 2:
                tid = 210  # 다시 보여 새 번호
            tracks.append(Track(frame=f * 3, id=tid, label="board" if k >= BOARD_ID else "desk", score=0.9, mask=mask))
    # 같은 프레임·같은 번호는 마스크를 합친다 (추적기는 번호 하나에 마스크 하나)
    merged: dict[tuple[int, int], Track] = {}
    for t in tracks:
        key = (t.frame, t.id)
        if key in merged:
            merged[key].mask = merged[key].mask | t.mask
        else:
            merged[key] = t
    return views, list(merged.values()), Rm, tm


def match(result, desks=DESKS):
    got = np.array([[d["x"], d["y"]] for d in result["desks"]])
    errs = [np.min(np.linalg.norm(got - np.array(p), axis=1)) for p in desks]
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
    got, errs = match(res)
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
    _, errs = match(res)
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


def test_marker_hits_sensor_in_model_units():
    """같은 사진에서 센서 자리 = 마커 중심 + 마커 +X 13 cm 를 모델 단위(실제 × 0.8)로.
    정면 마커는 기울기 추정이 몇 도 흔들려 2.5 cm 까지 본다."""
    gw, gh, f, model = 640, 480, 500.0, 0.8
    Kg = np.array([[f, 0, gw / 2], [0, f, gh / 2], [0, 0, 1.0]])
    tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), 3, 200)
    side = f * 0.12 / 1.0
    c = np.array([gw / 2 + 40, gh / 2 - 30])
    dst = np.array([c + [-side / 2, -side / 2], c + [side / 2, -side / 2], c + [side / 2, side / 2], c + [-side / 2, side / 2]])
    Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [200, 0], [200, 200], [0, 200]]), dst.astype(np.float32))
    gray = cv2.warpPerspective(tag, Hm, (gw, gh), borderValue=255)
    view = View(frame=0, K=Kg / [[4], [4], [1]], pose=np.eye(4), depth=np.full((gh // 4, gw // 4), 1.0 * model))
    (hit,) = marker_hits([view], {0: gray})
    assert hit["id"] == 3
    assert np.allclose(hit["sensor"], model * np.array([0.08 + 0.13, -0.06, 1.0]), atol=0.025), hit["sensor"]


def test_sensor_positions_median_and_outside():
    """마커별 중앙값·흩어짐, 교실 밖 마커는 빼고 알린다."""
    hits = [{"id": 2, "scale": 1.0, "sensor": np.array([1.0 + e, 2.0, 0.7])} for e in (-0.02, 0.0, 0.03)]
    hits.append({"id": 9, "scale": 1.0, "sensor": np.array([20.0, 1.0, 0.7])})
    warnings: list[str] = []
    out = sensor_positions(hits, np.eye(3), 0.0, 1.0, np.eye(2), np.zeros(2), {"w": 8.0, "d": 9.0}, warnings)
    assert out == [{"id": 2, "x": 1.0, "y": 2.0, "h": 0.7, "detections": 3, "spread_cm": 2.0}]
    assert warnings == ["마커 9번이 교실 밖에 있어 센서 위치로 쓰지 않았어요"]


def paint_markers(poses, markers, up=8, h=0.06):
    """책상 위에 평평하게 놓은 센서 시트 마커를 키프레임 흑백 사진(깊이의 up 배 해상도)에 그린다.
    markers: (번호, 교실 x, 교실 y, 높이). 마커 +X 는 교실 x 방향. 네 모서리가 다 보이는 장면에만 그린다.
    h: 그릴 마커 한 변의 절반(m). 0.06 보다 작으면 시트로 잰 크기가 그만큼 틀린다"""
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    Kg = np.diag([up, up, 1.0]) @ K
    grays = {}
    for f, pose in enumerate(poses):
        gray = np.full((H * up, W * up), 255, np.uint8)
        for tag_id, x, y, z in markers:
            c = world(x, y, z)
            corners = [c + [a, b, 0] for a, b in ((-h, h), (h, h), (h, -h), (-h, -h))]  # 왼위·오른위·오른아래·왼아래
            cam = np.array([pose[:3, :3].T @ (p - pose[:3, 3]) for p in corners])
            if (cam[:, 2] < 0.3).any():
                continue
            px = (Kg @ cam.T).T
            px = px[:, :2] / px[:, 2:]
            if (px < 4).any() or (px[:, 0] > W * up - 4).any() or (px[:, 1] > H * up - 4).any():
                continue
            tag = cv2.aruco.generateImageMarker(dictionary, tag_id, 200)
            Hm = cv2.getPerspectiveTransform(np.float32([[0, 0], [200, 0], [200, 200], [0, 200]]), px.astype(np.float32))
            gray = np.minimum(gray, cv2.warpPerspective(tag, Hm, (W * up, H * up), borderValue=255))
        grays[f * 3] = gray
    return grays


def test_sensors_from_markers_on_desks():
    """책상 위 센서 시트 두 장 → 크기 기준은 시트, 센서 자리는 마커 +X 13 cm 를 교실 좌표로."""
    poses = walk()
    views, tracks, *_ = scene(poses)
    markers = [(3, 1.2, 2.0, SPEC.h), (7, 6.2, 6.8, SPEC.h)]
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H}, paint_markers(poses, markers))
    assert res["info"]["scale"]["source"] == "marker"
    assert [s["id"] for s in res["sensors"]] == [3, 7]
    for s, (_, x, y, z) in zip(res["sensors"], markers):
        assert s["detections"] >= 1  # 1.4 m 높이에서 멀리 본 책상 위 마커는 납작해 대부분 못 찾는다
        assert np.hypot(s["x"] - (x + 0.13), s["y"] - y) < 0.1, s
        assert abs(s["h"] - z) < 0.05, s


def test_wrong_sheet_scale_falls_back_to_desk_height():
    """시트로 잰 크기가 책상 높이와 크게 다르면(바닥 접사 재구성이 틀린 실제 영상) 책상 높이로 재고 알린다."""
    poses = walk()
    views, tracks, *_ = scene(poses)
    markers = [(3, 1.2, 2.0, SPEC.h), (7, 6.2, 6.8, SPEC.h)]
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H}, paint_markers(poses, markers, h=0.1))
    assert res["info"]["scale"]["source"] == "desk_height"
    assert any("센서 시트" in w and "책상 높이로 쟀어요" in w for w in res["warnings"])
    _, errs = match(res)
    assert np.median(errs) < 0.05, errs


def test_scale_without_desks_tries_next_candidate(monkeypatch):
    """시트 값을 버리지 않아도, 그 크기로 책상이 하나도 안 남으면 책상 높이로 다시 해 본다."""
    monkeypatch.setattr(video, "MARKER_REJECT", 10.0)
    poses = walk()
    views, tracks, *_ = scene(poses)
    markers = [(3, 1.2, 2.0, SPEC.h), (7, 6.2, 6.8, SPEC.h)]
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H}, paint_markers(poses, markers, h=0.1))
    assert res["info"]["scale"]["source"] == "desk_height"
    assert len(res["desks"]) == len(DESKS)


def test_sheet_keyframes_one_per_marker_far_first():
    """시트 장면은 마커 번호마다 가장 멀리(작게) 보인 1장, 나머지는 시트 없는 장면에서 고르게."""
    rng = np.random.default_rng(0)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    grays = [rng.integers(0, 255, (240, 320)).astype(np.uint8) for _ in range(40)]
    # 마커 2번: 10~13번 프레임에 가까이(크게), 3번 프레임에 멀리 / 마커 5번: 25~27번 프레임
    for i, tag_id, side in [(10, 2, 160), (11, 2, 150), (12, 2, 170), (13, 2, 140), (3, 2, 40),
                            (25, 5, 150), (26, 5, 120), (27, 5, 160)]:
        g = np.full((240, 320), 255, np.uint8)
        g[20:20 + side + 40, 20:20 + side + 40] = 255
        g[40:40 + side, 40:40 + side] = cv2.aruco.generateImageMarker(dictionary, tag_id, side)
        grays[i] = g
    keys = video.sheet_keyframes(grays, 16)
    assert len(keys) == 16
    assert [k for k in keys if k in (3, 10, 11, 12, 13, 25, 26, 27)] == [3, 26]
    assert video.sheet_keyframes(grays[14:24], 16) is None  # 프레임이 키프레임 수보다 적다
    assert video.sheet_keyframes(grays[:3] + grays[4:10] + grays[14:24] + grays[28:], 16) is None  # 시트가 없다


def test_sheet_keyframes_sheet_in_every_frame():
    """시트가 모든 프레임에 보여도 키프레임 수를 채운다 (마커별 1장만 남으면 재구성이 3장 미만으로 실패)."""
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    grays = []
    for i in range(30):
        g = np.full((240, 320), 255, np.uint8)
        side = 60 + i
        g[40:40 + side, 40:40 + side] = cv2.aruco.generateImageMarker(dictionary, 2, side)
        grays.append(g)
    keys = video.sheet_keyframes(grays, 16)
    assert len(keys) == 16 and keys[0] == 0  # 마커가 가장 작게 보인 장면은 그대로 들어간다


def test_no_markers_no_sensors():
    views, tracks, *_ = scene(walk(12))
    res = analyze_video(views, tracks, SPEC, {"w": None, "d": None, "h": ROOM_H})
    assert res["sensors"] == []


class FakeModels:
    """합성 장면 결과를 돌려주는 가짜 추적기·재구성 모델 (서버 작업 흐름 확인용)."""
    name = "fake"

    def __init__(self, views, tracks):
        self.views, self.tracks = views, tracks

    def reconstruct(self, frames, indices):
        """서버가 고른 키프레임(LAYOUT_RECON_VIEWS 로 줄였으면 그중 일부)만 돌려준다."""
        assert len(frames) == len(indices) and set(indices) <= {v.frame for v in self.views}
        return [v for v in self.views if v.frame in indices]

    def track(self, frames, keep, progress=None, check=None):
        check and check()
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


# ── 실제 교실에서 흔한 상황 (설계 검증에서 찾은 문제들의 회귀 테스트) ──────────────────────

ESTIMATE = {"w": None, "d": None, "h": ROOM_H}


def test_window_does_not_enlarge_room():
    """창문 너머 건물 점이 교실 범위·원점에 섞이지 않는다 (예전: 8×9 m → 14×17 m, 책상 오차 1.8 m)."""
    views, tracks, *_ = scene(walk(), window=True)
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    _, errs = match(res)
    assert abs(res["room"]["w"] - ROOM_W) < 0.3 and abs(res["room"]["d"] - ROOM_D) < 0.3, res["room"]
    assert np.median(errs) < 0.05 and errs.max() < 0.15, errs


def test_chairs_do_not_shrink_room():
    """책상 뒤 의자는 벽으로 잡지 않는다."""
    views, tracks, *_ = scene(walk(), extras=[FRONT_BOARD] + chairs(DESKS))
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    _, errs = match(res)
    assert abs(res["room"]["d"] - ROOM_D) < 0.3, res["room"]
    assert np.median(errs) < 0.05, errs


def test_smaller_back_board_does_not_flip_front():
    """뒤 벽 게시판(작음)이 같이 잡혀도 앞쪽은 큰 칠판 쪽, 경고 없음."""
    back = (BOARD_ID + 1, (3.0, ROOM_D - 0.02, 1.0), (4.6, ROOM_D, 1.8))
    views, tracks, *_ = scene(walk(), extras=[FRONT_BOARD, back])
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    _, errs = match(res)
    assert np.median(errs) < 0.05, errs  # 뒤집혔으면 1 m 이상
    assert not [w for w in res["warnings"] if "칠판" in w]


def test_equal_boards_front_and_back_warns():
    """앞뒤에 같은 크기 칠판이면 앞쪽이 확실하지 않다고 알린다."""
    back = (BOARD_ID + 1, (2.5, ROOM_D - 0.02, 0.9), (5.5, ROOM_D, 2.0))
    views, tracks, *_ = scene(walk(), extras=[FRONT_BOARD, back])
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    assert any("앞뒤" in w for w in res["warnings"])


def test_asymmetric_layout_is_not_mirrored():
    """좌우 비대칭 배치: 좌우가 뒤집히면 1 m 가까이 틀린다 (대칭 배치 테스트로는 못 잡는 실수)."""
    desks = [(1.2 + 0.6 * c, 2.0 + 1.2 * r) for r in range(4) for c in range(4)] + [(6.2, 2.0), (6.2, 3.2)]
    board = (BOARD_ID, (1.0, 0.0, 0.9), (4.0, 0.02, 2.0))
    views, tracks, *_ = scene(walk(), desks=desks, extras=[board], merge_pair=False, reid=False)
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    _, errs = match(res, desks=desks)
    assert len(res["desks"]) == len(desks)
    assert np.median(errs) < 0.05, errs


def test_depth_noise_does_not_split_desks():
    """깊이 오차(키프레임마다 1% + 픽셀 0.5%) + 의자: 책상이 둘로 나뉘거나 사라지지 않는다.
    위치 오차 중앙값은 8~11 cm (시드 3~6) — 사진 등록의 LiDAR 대비 오차(0.19~0.26 m)보다 작게."""
    views, tracks, *_ = scene(walk(), extras=[FRONT_BOARD] + chairs(DESKS), noise=0.01)
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    _, errs = match(res)
    assert len(res["desks"]) == len(DESKS), len(res["desks"])
    assert np.median(errs) < 0.15 and errs.max() < 0.4, errs


def test_room_size_beats_desk_height():
    """교실 실측을 넣으면 책상 높이보다 우선한다. 책상 규격이 5% 틀려도 위치는 실측 기준."""
    wrong = DeskSpec(0.6, 0.4, 0.76)  # 실제 0.72
    views, tracks, *_ = scene(walk())
    res = analyze_video(views, tracks, wrong, {"w": ROOM_W, "d": ROOM_D, "h": ROOM_H})
    _, errs = match(res)
    assert res["info"]["scale"]["source"] == "room"
    assert abs(res["info"]["scale"]["value"] - 1 / 0.8) < 0.03
    assert np.median(errs) < 0.05, errs
    assert not [w for w in res["warnings"] if "실측" in w]  # 5% 는 알리지 않는다


def test_room_size_and_desk_height_mismatch_warns():
    views, tracks, *_ = scene(walk())
    res = analyze_video(views, tracks, DeskSpec(0.6, 0.4, 0.82), {"w": ROOM_W, "d": ROOM_D, "h": ROOM_H})
    assert res["info"]["scale"]["source"] == "room"
    assert any("실측" in w and "책상 높이" in w for w in res["warnings"])


def test_split_only_clearly_merged_desks():
    """잡음으로 조금 커진 책상 하나는 그대로, 붙은 짝꿍(폭 2배)은 둘로."""
    rng = np.random.default_rng(0)
    one = rng.uniform([-0.3, -0.2], [0.3, 0.2], (3000, 2)) + rng.normal(0, 0.06, (3000, 2))
    assert len(split_rect(*desk_rect(one), SPEC)) == 1
    pair = rng.uniform([-0.6, -0.2], [0.6, 0.2], (3000, 2)) + rng.normal(0, 0.02, (3000, 2))
    parts = split_rect(*desk_rect(pair), SPEC)
    assert len(parts) == 2 and abs(abs(parts[0][0] - parts[1][0]) - 0.6) < 0.08


# 좌석 3행 × 3석 + 실제로 있는 바깥 책상 (앞쪽 보조 책상 3, 왼쪽 벽 책상 4, 왼쪽 뒤 붙은 책상 3)
SEATS_3X3 = [(x, y) for y in (3.0, 4.5, 6.0) for x in (3.5, 5.0, 6.5)]
OUTER = ([(x, 1.5) for x in (2.4, 3.0, 3.6)] + [(0.6, y) for y in (2.6, 3.8, 5.0, 6.2)]
         + [(x, 7.8) for x in (0.8, 1.4, 2.0)])


def test_pick_template_block_ignores_outer_desks():
    desks = [{"x": x, "y": y} for x, y in SEATS_3X3 + OUTER]
    inside, outside = pick_template_block(desks, {"rows": 3, "cols": 3, "pairs": False}, SPEC)
    assert sorted((d["x"], d["y"]) for d in inside) == sorted(SEATS_3X3)
    assert len(outside) == len(OUTER)


def test_pick_template_block_with_duplicate_desks_keeps_seat_block():
    """좌석 묶음 안에 같은 책상이 둘로 잡혀도(IMG_9562: 옆으로 0.47 m·앞뒤로 0.47 m) 앞쪽 바깥 책상이 섞인 묶음을 고르지 않는다."""
    dups = [(5.47, 3.08), (4.95, 4.97)]
    desks = [{"x": x, "y": y} for x, y in SEATS_3X3 + OUTER + dups]
    inside, outside = pick_template_block(desks, {"rows": 3, "cols": 3, "pairs": False}, SPEC)
    assert sorted((d["x"], d["y"]) for d in inside) == sorted(SEATS_3X3)
    assert len(outside) == len(OUTER)


def test_pick_template_block_keeps_all_when_counts_match():
    desks = [{"x": x, "y": y} for x, y in SEATS_3X3]
    assert pick_template_block(desks, {"rows": 3, "cols": 3, "pairs": False}, SPEC) is None


def test_video_job_with_outer_furniture_fills_template_from_seat_block():
    """바깥 책상이 있어도 3 × 3 좌석은 모두 영상에서 찾은 책상으로 채운다 (예전: 9칸 중 5칸을 채움)."""
    import json

    import server
    desks = SEATS_3X3 + OUTER
    views, tracks, *_ = scene(walk(), desks=desks, merge_pair=False, reid=False)
    n_frames = views[-1].frame + 1
    jpg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()
    meta = json.dumps({"keyframes": [v.frame for v in views], "room": {"w": None, "d": None, "h": ROOM_H},
                       "desk": {"w": 0.6, "d": 0.4, "h": 0.72}, "template": {"rows": 3, "cols": 3, "pairs": False}})
    job = {"status": "queued", "step": "", "progress": 0.0, "result": None, "error": None}
    fake = FakeModels(views, tracks)
    server.run_video_job(job, [jpg] * n_frames, server.parse_video_meta(meta, n_frames), models=(fake, fake))
    assert job["status"] == "done", job["error"]
    r = job["result"]
    assert len(r["seats"]) == 9 and all(s["detected"] for s in r["seats"]), [s["detected"] for s in r["seats"]]
    got = np.array([[s["desk"]["x"], s["desk"]["y"]] for s in r["seats"]])
    assert max(np.min(np.linalg.norm(got - np.array(p), axis=1)) for p in SEATS_3X3) < 0.1
    assert r["video"]["extra_desks"] == len(OUTER)
    assert any("좌석에서 뺐어요" in w for w in r["warnings"])


def test_room_cloud_in_room_coords():
    """3D 점군: 교실 좌표(mm)로 줄여 보내고, 창밖 점은 빼고, 색이 없으면 높이로 칠한다."""
    import base64
    views, tracks, *_ = scene(walk(), window=True)
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    c = res["cloud"]
    p = np.frombuffer(base64.b64decode(c["positions"]), "<i2").reshape(-1, 3) / 1000
    col = np.frombuffer(base64.b64decode(c["colors"]), np.uint8).reshape(-1, 3)
    assert c["count"] == len(p) == len(col) and 5000 < len(p) <= 80000
    assert p[:, 0].max() < ROOM_W + 0.55  # 창밖 6 m 건물 점은 없다
    assert np.percentile(p[:, 2], 1) > -0.06 and p[:, 2].max() < ROOM_H + 0.15
    # 바닥 점은 높이 0 근처, 책상 상판 점은 0.72 근처에 몰린다
    hist = np.histogram(p[:, 2], bins=np.arange(-0.05, ROOM_H + 0.1, 0.05))[0]
    assert hist[1] > np.median(hist)
    assert len(c["path"]) == len(views) and abs(np.median([q[2] for q in c["path"]]) - 1.4) < 0.1
    assert c["board"] is not None and abs(c["board"][0] - 4.0) < 0.3 and abs(c["board"][1]) < 0.1


def test_desks_grouped_even_if_every_detection_has_new_id():
    """추적 번호가 장면마다 바뀌는 가장 나쁜 경우(검출마다 새 번호)에도 상판 자리로 같은 책상끼리 묶여 결과가 같다.
    같은 장면에 함께 나온 붙은 짝꿍은 따로 남는다."""
    views, tracks, *_ = scene(walk(16), merge_pair=False, reid=False, extras=[FRONT_BOARD] + chairs(DESKS))
    per_frame = [Track(frame=t.frame, id=i, label=t.label, score=t.score, mask=t.mask) for i, t in enumerate(tracks)]
    res = analyze_video(views, per_frame, SPEC, ESTIMATE)
    _, errs = match(res)
    assert len(res["desks"]) == len(DESKS), len(res["desks"])
    assert np.median(errs) < 0.05, errs
    assert res["info"]["tracks"] == len(per_frame) - sum(t.label == "board" for t in per_frame)
    assert res["info"]["desk_groups"] < res["info"]["tracks"] / 3  # 여러 장면에서 본 같은 책상이 묶였다


def test_track_drifting_onto_chair_is_dropped():
    """추적 번호가 영상 후반에 책상에서 뒤 의자로 옮겨 붙어도(실제 영상에서 생긴 일) 그 책상 자리에
    비스듬한 가짜 자리가 생기지 않고, 책상은 제자리에 하나로 남는다."""
    k = 14  # 가운데 짝꿍 줄 책상
    views, tracks, *_ = scene(walk(), merge_pair=False, reid=False, extras=[FRONT_BOARD] + chairs(DESKS), drift=k)
    res = analyze_video(views, tracks, SPEC, ESTIMATE)
    got, errs = match(res)
    assert len(res["desks"]) == len(DESKS), len(res["desks"])
    assert errs[k] < 0.1 and np.median(errs) < 0.05, errs
    near = min(res["desks"], key=lambda d: np.hypot(d["x"] - DESKS[k][0], d["y"] - DESKS[k][1]))
    assert abs(near["angle"]) < 5  # 예전: 책상·의자를 감싼 사각형이라 40° 기울어짐


class OutOfMemoryError(RuntimeError):
    """torch.OutOfMemoryError 흉내 (할당기가 내는 복구 가능한 GPU 메모리 부족). 서버는 이름으로 구분한다."""


def test_video_job_gpu_out_of_memory_fails_only_that_job():
    """GPU 메모리가 넘치면 그 작업만 알아보기 쉬운 오류로 끝나고, 다음 작업은 그대로 돈다."""
    import json

    import server
    views, tracks, *_ = scene(walk())
    n_frames = views[-1].frame + 1
    jpg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()
    meta = json.dumps({"keyframes": [v.frame for v in views], "room": {"w": None, "d": None, "h": ROOM_H}})
    vm = server.parse_video_meta(meta, n_frames)

    class OutOfMemory(FakeModels):
        def reconstruct(self, frames, indices):
            raise OutOfMemoryError("CUDA out of memory. Tried to allocate 20.00 MiB")

    def new_job():
        return {"status": "queued", "step": "", "progress": 0.0, "result": None, "error": None}

    job = new_job()
    server.run_video_job(job, [jpg] * n_frames, vm, models=(FakeModels(views, tracks), OutOfMemory(views, tracks)))
    assert job["status"] == "error" and "GPU 메모리가 부족" in job["error"], job["error"]
    job = new_job()
    fake = FakeModels(views, tracks)
    server.run_video_job(job, [jpg] * n_frames, vm, models=(fake, fake))
    assert job["status"] == "done", job["error"]


def _video_request():
    import json

    import server
    views, tracks, *_ = scene(walk())
    n_frames = views[-1].frame + 1
    jpg = cv2.imencode(".jpg", np.zeros((48, 64, 3), np.uint8))[1].tobytes()
    meta = json.dumps({"keyframes": [v.frame for v in views], "room": {"w": None, "d": None, "h": ROOM_H}})
    return views, tracks, [jpg] * n_frames, server.parse_video_meta(meta, n_frames)


def _new_job(**kw):
    return {"status": "queued", "step": "", "progress": 0.0, "created": 0.0, "ended": None, "cancel": False,
            "result": None, "error": None, **kw}


def test_cancelled_job_stops_before_models():
    """화면에서 그만둔 작업은 차례가 와도 모델을 돌리지 않는다."""
    import server
    views, tracks, data, vm = _video_request()

    class Boom(FakeModels):
        def reconstruct(self, frames, indices):
            raise AssertionError("그만둔 작업이 모델을 돌렸다")

    job = _new_job(cancel=True)
    server.run_video_job(job, data, vm, models=(Boom(views, tracks), Boom(views, tracks)))
    assert job["status"] == "error" and "그만" in job["error"] and job["ended"]


def test_cancel_during_tracking():
    import server
    views, tracks, data, vm = _video_request()
    job = _new_job()

    class CancelWhileTracking(FakeModels):
        def track(self, frames, keep, progress=None, check=None):
            job["cancel"] = True
            check()
            raise AssertionError("check 에서 멈춰야 한다")

    fake = CancelWhileTracking(views, tracks)
    server.run_video_job(job, data, vm, models=(fake, fake))
    assert job["status"] == "error" and "그만" in job["error"]


def test_queue_limit_and_cancel_endpoint(monkeypatch):
    """기다리는 작업이 있으면 새 요청은 429, 그만둔 작업은 세지 않는다. 끝난 작업만 30분 뒤 지운다."""
    import io
    import json
    import time

    import pytest
    from fastapi import HTTPException

    import server
    _, _, data, vm = _video_request()
    now = time.time()
    monkeypatch.setattr(server, "_video_jobs", {"wait": _new_job(created=now),
                                                "old_running": _new_job(status="running", created=now - 3600),
                                                "old_done": _new_job(status="done", ended=now - 3600)})
    monkeypatch.setattr(server, "run_video_job", lambda *a, **k: None)  # 스레드에서 모델을 부르지 않게
    meta = json.dumps({"keyframes": vm["keyframes"], "room": {"w": None, "d": None, "h": ROOM_H}})

    def upload():
        return [type("Upload", (), {"file": io.BytesIO(b)})() for b in data]

    with pytest.raises(HTTPException) as e:
        server.video(upload(), meta)
    assert e.value.status_code == 429
    assert "old_done" not in server._video_jobs and "old_running" in server._video_jobs
    server.video_cancel("wait")
    assert server._video_jobs["wait"]["cancel"]
    assert "job" in server.video(upload(), meta)


def test_video_models_loaded_together(monkeypatch):
    """재구성 모델을 못 불러오면 추적기만 남기지 않는다 (다음 요청이 KeyError 대신 다시 불러온다)."""
    import pytest

    import server
    import video_models
    monkeypatch.setattr(server, "_video_models", {})
    monkeypatch.setattr(video_models, "Sam3VideoTracker", lambda: "tracker")
    monkeypatch.setattr(video_models, "reserve_gpu_memory", lambda: None)

    def fail():
        raise RuntimeError("map-anything 미설치")
    monkeypatch.setattr(video_models, "MapAnythingReconstructor", fail)
    with pytest.raises(RuntimeError):
        server.get_video_models()
    assert server._video_models == {}
    monkeypatch.setattr(video_models, "MapAnythingReconstructor", lambda: "recon")
    assert server.get_video_models() == ("tracker", "recon")


def test_photo_detector_back_on_cpu_when_gpu_full(monkeypatch):
    """영상 작업 뒤 사진용 SAM 3 를 GPU 로 못 올리면 반쯤 걸친 채 두지 않고 CPU 로 모아 사진 등록이 계속 되게 한다."""
    import types

    import server

    class Model:
        def __init__(self):
            self.where = "cuda"

        def to(self, d):
            if d == "cuda" and self.fail:
                self.where = "half"
                raise RuntimeError("CUDA error: out of memory")
            self.where = d
            return self

    model = Model()
    model.fail = False
    base = types.SimpleNamespace(model=model, device="cuda")
    monkeypatch.setattr(server, "_detector", types.SimpleNamespace(base=base))
    monkeypatch.setattr(server, "_detector_name", "sam3")
    video = types.SimpleNamespace(offload=True)
    with server._photo_detector_parked((video,)):
        assert model.where == "cpu"
        model.fail = True
    assert model.where == "cpu" and base.device == "cpu"
    # 다음 영상 작업이 끝나면 다시 GPU 로 올려 본다
    model.fail = False
    with server._photo_detector_parked((video,)):
        pass
    assert model.where == "cuda" and base.device == "cuda"


def test_pick_track_frames_keeps_keyframes():
    """추적 프레임을 줄여도 키프레임은 모두 남고, 나머지는 영상 전체에 고르게 퍼진다."""
    import server
    keys = [0, 10, 50, 99]
    assert server.pick_track_frames(100, keys, 0) == list(range(100))
    assert server.pick_track_frames(100, keys, 200) == list(range(100))
    idx = server.pick_track_frames(100, keys, 20)
    assert len(idx) == 20 and set(keys) <= set(idx) and idx == sorted(idx)
    assert max(b - a for a, b in zip(idx, idx[1:])) <= 10
    assert server.pick_track_frames(100, keys, 3) == keys  # 상한이 키프레임보다 작아도 키프레임은 모두 남긴다


class LocalTracker(FakeModels):
    """실제 SAM 3 처럼 넘겨받은 프레임 안 번호로 돌려주는 가짜 추적기. fail(프레임 수) 가 참이면 메모리 부족을 낸다."""

    def __init__(self, views, tracks, keys, fail=lambda n: False):
        super().__init__(views, tracks)
        self.keys, self.fail, self.calls = sorted(keys), fail, []

    def track(self, sub, keep, progress=None, check=None):
        self.calls.append(len(sub))
        if self.fail(len(sub)):
            raise OutOfMemoryError("CUDA out of memory. Tried to allocate 1.00 GiB")
        assert len(keep) == len(self.keys) and max(keep) < len(sub)
        local = dict(zip(self.keys, sorted(keep)))
        return [replace(t, frame=local[t.frame]) for t in self.tracks if t.frame in local]


def test_frames_over_limit_are_picked_not_rejected(monkeypatch):
    """LAYOUT_MAX_VIDEO_FRAMES 보다 많이 오면 거절하지 않고 키프레임을 남겨 고르게 골라 추적한다 (8 GB 장비는 60)."""
    import server
    views, tracks, frames, vm = _video_request()
    keys = server.pick_recon_keys(vm["keyframes"])  # 추적기는 재구성에 쓴 키프레임만 받는다
    limit = len(keys) + 5
    assert len(frames) > limit
    monkeypatch.setattr(server, "MAX_VIDEO_FRAMES", limit)
    tracker = LocalTracker(views, tracks, keys)
    job = _new_job()
    server.run_video_job(job, frames, vm, models=(tracker, FakeModels(views, tracks)))
    assert job["status"] == "done", job["error"]
    assert tracker.calls == [limit]
    assert not any("GPU 메모리" in w for w in job["result"]["warnings"])  # 줄인 게 아니라 설정대로 골라 쓴 것
    assert job["result"]["seats"]


def test_upload_limit_is_separate_from_track_limit(monkeypatch):
    """추적 상한을 낮춰도 프런트가 보내는 120장은 받는다. 업로드 상한을 넘을 때만 400."""
    from fastapi import HTTPException

    import server
    monkeypatch.setattr(server, "MAX_VIDEO_FRAMES", 60)
    monkeypatch.setattr(server, "MAX_VIDEO_UPLOAD_FRAMES", 4)
    with pytest.raises(HTTPException) as e:
        server.video(frames=[object()] * 5, meta="{}")
    assert e.value.status_code == 400 and "3~4장" in e.value.detail


def test_tracking_retries_once_with_half_frames_on_gpu_oom():
    """추적 중 복구 가능한 GPU 메모리 부족이면 프레임을 반으로 줄여 한 번 더 돌리고, 결과 프레임 번호는 영상 번호로 되돌린다."""
    import server
    views, tracks, frames, vm = _video_request()
    keys = server.pick_recon_keys(vm["keyframes"])  # 추적기는 재구성에 쓴 키프레임만 받는다
    floor = max(server.MIN_TRACK_FRAMES, 2 * len(keys))
    assert len(frames) > floor, "합성 영상이 너무 짧아 줄일 수 없다"
    tracker = LocalTracker(views, tracks, keys, fail=lambda n: n == len(frames))
    job = _new_job()
    server.run_video_job(job, frames, vm, models=(tracker, FakeModels(views, tracks)))
    assert job["status"] == "done", job["error"]
    assert tracker.calls == [len(frames), max(floor, len(frames) // 2)]
    assert any("GPU 메모리가 부족해" in w for w in job["result"]["warnings"])
    assert job["result"]["seats"]


def test_tracking_gives_up_after_one_retry():
    """한 번 줄여도 넘치면 더 돌리지 않고 그 작업만 끝낸다. 다른 프로그램을 끄라는 안내 대신 영상을 짧게 찍으라고 한다."""
    import server
    views, tracks, frames, vm = _video_request()
    tracker = LocalTracker(views, tracks, server.pick_recon_keys(vm["keyframes"]), fail=lambda n: True)
    job = _new_job()
    server.run_video_job(job, frames, vm, models=(tracker, FakeModels(views, tracks)))
    assert len(tracker.calls) == 2
    assert job["status"] == "error" and job["error"] == server.GPU_OOM_MSG
    assert "다른 프로그램" not in job["error"]
    assert server._gpu_broken is None


def test_sticky_cuda_error_marks_server_broken(monkeypatch):
    """복구할 수 없는 CUDA 오류(sticky)면 다시 시도하지 않고, 서버를 다시 시작 필요 상태로 둔다 (health false, 새 요청 503)."""
    from fastapi import HTTPException

    import server
    monkeypatch.setattr(server, "_gpu_broken", None)
    monkeypatch.setattr(server, "EXIT_ON_CUDA_ERROR", False)  # 끄면 프로세스를 살려 두고 503
    views, tracks, frames, vm = _video_request()
    calls = []

    class Sticky(FakeModels):
        def track(self, sub, keep, progress=None, check=None):
            calls.append(len(sub))
            raise RuntimeError("CUDA error: out of memory\n"
                               "Compile with TORCH_USE_CUDA_DSA to enable device-side assertions.")

    job = _new_job()
    server.run_video_job(job, frames, vm, models=(Sticky(views, tracks), FakeModels(views, tracks)))
    assert len(calls) == 1
    assert job["status"] == "error" and job["error"] == server.GPU_BROKEN_MSG
    assert server._gpu_broken == "CUDA error: out of memory"
    assert server.health()["ok"] is False and "gpu_error" in server.health()
    with pytest.raises(HTTPException) as e:
        server.require_gpu_ok()
    assert e.value.status_code == 503
    # 그 사이 기다리던 작업은 모델을 부르지 않고 같은 안내로 끝난다
    fake = FakeModels(views, tracks)
    job = _new_job()
    server.run_video_job(job, frames, vm, models=(fake, fake))
    assert job["status"] == "error" and job["error"] == server.GPU_BROKEN_MSG


def test_cuda_error_kinds():
    import video_models
    assert video_models.is_cuda_broken(RuntimeError("CUDA error: out of memory"))
    assert video_models.is_cuda_broken(RuntimeError("CUDA error: an illegal memory access was encountered"))
    assert not video_models.is_cuda_broken(OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 MiB"))
    assert not video_models.is_cuda_broken(RuntimeError("map-anything 미설치"))


def test_sticky_cuda_error_exits_process_by_default(monkeypatch):
    """기본(LAYOUT_EXIT_ON_CUDA_ERROR=1)이면 화면이 오류를 받아 갈 시간을 두고 프로세스를 끝낸다 (작업 스케줄러가 다시 띄움)."""
    import os

    import server
    assert server.EXIT_ON_CUDA_ERROR
    monkeypatch.setattr(server, "_gpu_broken", None)
    started = []

    class Timer:
        def __init__(self, delay, fn, args):
            started.append((delay, fn, args))

        def start(self):
            pass
    monkeypatch.setattr(server.threading, "Timer", Timer)
    server.mark_gpu_broken(RuntimeError("CUDA error: out of memory"))
    assert started == [(server.EXIT_DELAY, os._exit, (3,))]
    assert server.EXIT_DELAY >= 2  # 화면은 2초마다 작업 상태를 묻는다


def test_merge_close_joins_offset_desk_never_seen_together():
    """장면마다 재구성이 어긋나 같은 책상이 앞뒤 0.5 m 떨어진 두 자리로 잡혀도, 한 장면에 함께 나온 적이 없으면 하나로 합친다.
    한 장면에 함께 나온 붙은 짝꿍(폭만큼 떨어짐)·마주 보는 책상(깊이만큼 떨어짐)은 따로 남는다."""
    ax = np.array([1.0, 0.0])

    def item(x, y, frames, n=100):
        return {"c": np.array([x, y]), "axis": ax, "n": n, "score": 0.9, "tracks": {(x, y)}, "frames": set(frames)}

    drift = merge_close([item(0, 0, [2, 25, 27], 500), item(0.05, 0.5, [38, 49, 65])], SPEC)
    assert len(drift) == 1 and drift[0]["frames"] == {2, 25, 27, 38, 49, 65}
    pair = merge_close([item(0, 0, [10, 11]), item(0.65, 0, [11, 12])], SPEC)
    facing = merge_close([item(0, 0, [10, 11]), item(0, 0.47, [11])], SPEC)
    assert len(pair) == 2 and len(facing) == 2
    far = merge_close([item(0, 0, [1]), item(0, 1.4, [2])], SPEC)  # 다음 줄 책상은 같은 장면에 안 나와도 따로
    assert len(far) == 2


def test_auto_frame_limit_from_gpu_and_ram(monkeypatch):
    """LAYOUT_MAX_VIDEO_FRAMES=auto: 추적 기억이 GPU 에 있으면 120, CPU 에 있으면(offload·GPU 없음) 60.
    가용 RAM 으로 줄이지 않는다 (52장 영상을 28장만 추적해 같은 책상이 여러 번 잡혔다). 숫자를 주면 그대로 쓴다."""
    import server
    monkeypatch.setattr(server, "MAX_VIDEO_FRAMES", None)
    monkeypatch.setattr(server, "available_ram", lambda: 1)  # RAM 이 적어도 줄이지 않는다
    offload = type("T", (), {"offload": True, "device": "cuda"})()
    on_gpu = type("T", (), {"offload": False, "device": "cuda"})()
    cpu_only = type("T", (), {"offload": False, "device": "cpu"})()
    assert server.video_frame_limit(on_gpu) == server.AUTO_FRAMES_GPU == 120
    assert server.video_frame_limit(offload) == server.video_frame_limit(cpu_only) == server.AUTO_FRAMES_OFFLOAD == 60
    monkeypatch.setattr(server, "MAX_VIDEO_FRAMES", 90)
    assert server.video_frame_limit(offload) == 90


def test_available_ram_reads_this_machine():
    import server
    ram = server.available_ram()
    assert ram is None or ram > 0


def test_auto_frame_limit_used_for_tracking(monkeypatch):
    """auto 상한(offload 60)보다 긴 영상만 골라 쓰고, 설정대로 골라 쓴 것이라 GPU 메모리 경고를 내지 않는다.
    52장 영상(30초 안팎)은 줄이지 않는다."""
    import server
    views, tracks, frames, vm = _video_request()
    keys = server.pick_recon_keys(vm["keyframes"])
    monkeypatch.setattr(server, "MAX_VIDEO_FRAMES", None)
    assert len(frames) > server.AUTO_FRAMES_OFFLOAD
    tracker = LocalTracker(views, tracks, keys)
    tracker.offload = True
    job = _new_job()
    server.run_video_job(job, frames, vm, models=(tracker, FakeModels(views, tracks)))
    assert job["status"] == "done", job["error"]
    assert tracker.calls == [server.AUTO_FRAMES_OFFLOAD]
    assert server.video_frame_limit(tracker) >= 52  # 103_test_video(52장)는 전부 추적한다
    assert not any("GPU 메모리" in w for w in job["result"]["warnings"])


def _start_waiting_job(job, data, vm, models):
    import threading

    import server
    t = threading.Thread(target=server.run_video_job, args=(job, data, vm, models), daemon=True)
    t.start()
    return t


def _until(cond, timeout=5.0):
    import time
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_cancelled_waiting_job_ends_without_its_turn():
    """차례를 기다리던 작업을 그만두면 앞 작업이 끝나기 전에 바로 끝난다 (프레임 bytes 를 든 채 줄에 쌓이지 않음)."""
    import server
    views, tracks, data, vm = _video_request()
    fake = FakeModels(views, tracks)
    job = _new_job()
    assert server._video_lock.acquire(timeout=5)  # 앞 작업이 도는 중
    try:
        t = _start_waiting_job(job, data, vm, (fake, fake))
        assert not _until(lambda: job["status"] != "queued", timeout=1.0)  # 기다리는 중
        job["cancel"] = True
        t.join(timeout=3 * server.VIDEO_WAIT_POLL + 2)
        assert not t.is_alive(), "그만둔 대기 작업이 차례를 계속 기다린다"
        assert job["status"] == "error" and "그만" in job["error"] and job["ended"]
        assert server._video_lock.locked()  # 앞 작업의 자리를 빼앗지 않았다
    finally:
        server._video_lock.release()
    assert server._video_running["job"] is None


def test_waiting_job_shows_previous_job_cleanup(monkeypatch):
    """앞 작업이 그만둔 뒤 아직 정리 중이면(메모리가 넘쳐 다음 프레임까지 오래 걸림) 기다리는 작업 단계에 그렇게 보인다.
    차례가 오면 정상으로 돈다."""
    import server
    views, tracks, data, vm = _video_request()
    fake = FakeModels(views, tracks)
    job = _new_job(step="대기 중")
    ahead = _new_job(status="running", cancel=True)
    assert server._video_lock.acquire(timeout=5)
    monkeypatch.setitem(server._video_running, "job", ahead)
    try:
        t = _start_waiting_job(job, data, vm, (fake, fake))
        assert _until(lambda: job["step"] == server.CLEANUP_STEP), job["step"]
        assert job["status"] == "queued"
    finally:
        server._video_running["job"] = None
        server._video_lock.release()
    t.join(timeout=30)
    assert job["status"] == "done", job["error"]
    assert server._video_running["job"] is None


@pytest.mark.parametrize("room", [{"w": 1000, "d": 1000}, {"w": 2.5, "d": 8}, {"w": 9, "d": 30.5}])
def test_room_size_out_of_range_is_rejected(room):
    """교실 가로·세로는 저장 단계와 같은 3~30 m. 크면 평면도 그림(교실 × 60px) 할당이 폭증한다."""
    import json

    import server
    with pytest.raises(ValueError, match="3~30 m"):
        server.parse_meta(json.dumps({"room": room, "photos": []}), 0)


def test_room_size_in_range_or_empty_is_accepted():
    import json

    import server
    for room in ({"w": 3, "d": 30}, {"w": 9.5, "d": 7.2}, {"w": None, "d": None}):
        assert server.parse_meta(json.dumps({"room": room, "photos": []}), 0)["room"]["w"] == room["w"]


def test_video_request_with_huge_room_is_400(monkeypatch):
    import io
    import json

    from fastapi import HTTPException

    import server
    _, _, data, vm = _video_request()
    monkeypatch.setattr(server, "run_video_job", lambda *a, **k: None)
    meta = json.dumps({"keyframes": vm["keyframes"], "room": {"w": 1000, "d": 1000, "h": ROOM_H}})
    with pytest.raises(HTTPException) as e:
        server.video([type("Upload", (), {"file": io.BytesIO(b)})() for b in data], meta)
    assert e.value.status_code == 400 and "3~30 m" in e.value.detail


def test_get_video_models_reloads_only_released_recon(monkeypatch):
    """재구성 모델만 내렸으면 그것만 다시 불러오고 추적기는 그대로 쓴다."""
    import server
    import video_models
    monkeypatch.setattr(server, "_video_models", {"tracker": "tracker"})
    monkeypatch.setattr(video_models, "reserve_gpu_memory", lambda: None)

    def no_tracker():
        raise AssertionError("추적기를 다시 불렀다")
    monkeypatch.setattr(video_models, "Sam3VideoTracker", no_tracker)
    monkeypatch.setattr(video_models, "MapAnythingReconstructor", lambda: "recon")
    assert server.get_video_models() == ("tracker", "recon")


def _offload_job(monkeypatch, queued=False, free="auto"):
    """offload 가짜 모델로 영상 작업을 돌리고 (작업, 재구성 중 본 상태, get_detector 호출 기록)을 돌려준다."""
    import types

    import server
    views, tracks, data, vm = _video_request()
    seen = {}

    class Recon(FakeModels):
        offload = True
        name = "recon"

        def reconstruct(self, frames, indices):
            seen["detector"] = server._detector
            seen["photo_lock"] = server._lock.locked()
            return super().reconstruct(frames, indices)

    class Tracker(FakeModels):
        offload = True
        name = "tracker"

        def track(self, frames, keep, progress=None, check=None):
            seen["recon_kept"] = "recon" in server._video_models
            return super().track(frames, keep, progress, check)

    reloads = []
    monkeypatch.setattr(server, "VIDEO_FREE_MODELS", free)
    monkeypatch.setattr(server, "MAX_VIDEO_FRAMES", 500)
    monkeypatch.setattr(server, "_video_models", {"tracker": Tracker(views, tracks), "recon": Recon(views, tracks)})
    model = types.SimpleNamespace(to=lambda d: model)
    monkeypatch.setattr(server, "_detector", types.SimpleNamespace(base=types.SimpleNamespace(model=model, device="cpu")))
    monkeypatch.setattr(server, "_detector_name", "sam3")
    monkeypatch.setattr(server, "get_detector", lambda: reloads.append(1))
    monkeypatch.setattr(server, "_video_jobs", {"next": _new_job()} if queued else {})
    job = _new_job()
    server.run_video_job(job, data, vm)
    return job, seen, reloads


def test_video_job_frees_unused_models_when_offloading(monkeypatch):
    """GPU 가 작으면(offload) 영상 작업 동안 사진용 SAM 3 를 메모리에서 내리고, 재구성 모델은 추적 전에 내린다.
    끝나면 사진용 모델을 뒤에서 다시 불러 둔다. 추적기는 남겨 다음 작업에 쓴다."""
    import server
    job, seen, reloads = _offload_job(monkeypatch)
    assert job["status"] == "done", job["error"]
    assert seen == {"detector": None, "photo_lock": True, "recon_kept": False}
    assert "recon" not in server._video_models and "tracker" in server._video_models
    assert job["result"]["detector"] == "tracker + recon"
    assert _until(lambda: reloads == [1])


def test_photo_model_not_reloaded_while_video_job_waits(monkeypatch):
    """이어서 기다리는 영상 작업이 있으면 사진용 모델을 다시 불러 두지 않는다 (곧 또 내려야 하므로)."""
    import time
    job, _, reloads = _offload_job(monkeypatch, queued=True)
    assert job["status"] == "done", job["error"]
    time.sleep(0.3)
    assert reloads == []


def test_free_models_can_be_turned_off(monkeypatch):
    """LAYOUT_VIDEO_FREE_MODELS=0 이면 예전처럼 사진용 SAM 3 를 CPU 로만 내리고 재구성 모델도 남긴다."""
    import server
    job, seen, reloads = _offload_job(monkeypatch, free="0")
    assert job["status"] == "done", job["error"]
    assert seen["detector"] is not None and seen["recon_kept"]
    assert "recon" in server._video_models and reloads == []


def test_mem_note_is_safe():
    import server
    assert isinstance(server.mem_note(), str) and server.mem_note()


def test_track_memory_frames_modes(monkeypatch):
    from video_models import track_memory_frames
    monkeypatch.delenv("LAYOUT_TRACK_MEMORY", raising=False)
    assert track_memory_frames(7) == 7
    monkeypatch.setenv("LAYOUT_TRACK_MEMORY", "0")
    assert track_memory_frames(7) == 0
    monkeypatch.setenv("LAYOUT_TRACK_MEMORY", "3")
    assert track_memory_frames(7) == 7  # 추적기가 읽는 수보다 작게는 줄이지 않는다
    monkeypatch.setenv("LAYOUT_TRACK_MEMORY", "20")
    assert track_memory_frames(7) == 20


def test_prune_tracker_memory_keeps_recent_and_conditioning_frames():
    from types import SimpleNamespace

    from video_models import prune_tracker_memory
    outs = {k: {"cond_frame_outputs": {0: "c"}, "non_cond_frame_outputs": {f: f for f in range(1, 11)}} for k in (1, 2)}
    session = SimpleNamespace(output_dict_per_obj=outs)
    assert prune_tracker_memory(session, frame_idx=10, keep=3) == 2 * 6
    for per in outs.values():
        assert sorted(per["non_cond_frame_outputs"]) == [7, 8, 9, 10]
        assert per["cond_frame_outputs"] == {0: "c"}


def test_release_cached_gpu_only_when_slack_is_large():
    from types import SimpleNamespace

    from video_models import CACHE_SLACK, release_cached_gpu
    calls = []

    def fake(reserved, allocated, ok=True):
        cuda = SimpleNamespace(is_available=lambda: ok, memory_reserved=lambda: reserved,
                               memory_allocated=lambda: allocated, empty_cache=lambda: calls.append(1))
        return SimpleNamespace(cuda=cuda)

    assert not release_cached_gpu(fake(0, 0, ok=False))
    assert not release_cached_gpu(fake(CACHE_SLACK + 10, 20))
    assert release_cached_gpu(fake(3 * CACHE_SLACK, CACHE_SLACK))
    assert calls == [1]
