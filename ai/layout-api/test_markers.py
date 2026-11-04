"""센서 마커 검출 합성 테스트: 알려진 위치에 AprilTag 를 그려 넣고 센서 위치를 cm 안으로 되찾는지 본다.

  .venv\\Scripts\\python -m pytest -q test_markers.py
"""
import io
import json

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from markers import CV2AR, DICTIONARY, OFFSET_M, TAG_M, detect_frame, intrinsics_matrix, pose_matrix

W, H, F = 1920, 1440, 1426.0
K = np.array([[F, 0, 961.5], [0, F, 718.4], [0, 0, 1]])


def look_at(pos, target):
    """ARKit 카메라 자세(camera → world, 4×4): x 오른쪽, y 위, −z 정면. 월드 y 가 위."""
    back = (pos - target) / np.linalg.norm(pos - target)
    right = np.cross([0, 1.0, 0], back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    m = np.eye(4)
    m[:3, :3] = np.c_[right, up, back]
    m[:3, 3] = pos
    return m


def project(pose, pts):
    """월드 점 → 픽셀 (ARKit 카메라 → OpenCV 카메라)."""
    cam = (np.linalg.inv(pose) @ np.c_[pts, np.ones(len(pts))].T)[:3]
    cv = CV2AR @ cam
    uv = (K @ cv)[:2] / cv[2]
    return uv.T


def render(pose, tag_id, center, ex, ey):
    """바닥에 놓인 마커(흰 여백 한 칸 포함)를 사진에 그린다. ex = 마커 +X, ey = 마커 +Y (월드)."""
    cells, px = 10, 60  # 8칸(테두리 포함) + 양쪽 흰 여백 1칸
    tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(DICTIONARY), tag_id, 8 * px, borderBits=1)
    img = np.full((cells * px, cells * px), 255, np.uint8)
    img[px:-px, px:-px] = tag
    half = TAG_M / 2 * cells / 8
    world = np.array([center - half * ex + half * ey, center + half * ex + half * ey,
                      center + half * ex - half * ey, center - half * ex - half * ey])
    src = np.float32([[0, 0], [cells * px, 0], [cells * px, cells * px], [0, cells * px]])
    hmat = cv2.getPerspectiveTransform(src, np.float32(project(pose, world)))
    photo = np.full((H, W), 110, np.uint8)
    warped = cv2.warpPerspective(img, hmat, (W, H), flags=cv2.INTER_AREA, borderValue=0)
    mask = cv2.warpPerspective(np.full_like(img, 255), hmat, (W, H), borderValue=0)
    photo[mask > 0] = warped[mask > 0]
    return photo


# 바닥(y = −1.4) 위 센서 시트. 마커 +X 가 월드 +z 쪽을 향하게 놓음
FLOOR_Y = -1.4
CENTER = np.array([-1.5, FLOOR_Y, 2.7])
EX, EY = np.array([0, 0, 1.0]), np.array([1.0, 0, 0])  # 마커 법선 EX × EY = 위(+y)
SENSOR = CENTER + OFFSET_M * EX


def test_sensor_position_recovered_from_several_views():
    for pos in ([-1.0, -0.2, 1.8], [-2.3, -0.1, 2.2], [-0.7, 0.0, 3.5]):
        pose = look_at(np.array(pos), CENTER)
        obs = detect_frame(render(pose, 2, CENTER, EX, EY), K, pose)
        assert [o["id"] for o in obs] == [2]
        o = obs[0]
        assert np.linalg.norm(np.array(o["sensor"]) - SENSOR) < 0.01
        assert np.linalg.norm(np.array(o["center"]) - CENTER) < 0.01
        assert o["reproj_px"] < 2 and o["side_px"] > 40


def test_no_marker_returns_empty():
    pose = look_at(np.array([0, 0, 0.0]), CENTER)
    assert detect_frame(np.full((H, W), 110, np.uint8), K, pose) == []


def test_matrix_layouts():
    pose = look_at(np.array([1.0, 2.0, 3.0]), CENTER)
    assert np.allclose(pose_matrix(pose.T.ravel()), pose)  # 열 우선 16개
    assert np.allclose(intrinsics_matrix(K.ravel(), (W, H), (W, H)), K)
    half = intrinsics_matrix(K.ravel(), (W // 2, H // 2), (W, H))
    assert np.isclose(half[0, 0], F / 2) and np.isclose(half[1, 2], 718.4 / 2)


def test_markers_endpoint():
    from server import app

    pose = look_at(np.array([-1.0, -0.2, 1.8]), CENTER)
    buf = io.BytesIO()
    Image.fromarray(render(pose, 3, CENTER, EX, EY)).save(buf, "PNG")
    meta = {"frames": [{"index": 7, "intrinsics": K.ravel().tolist(), "intrinsics_size": [W, H],
                        "pose": pose.T.ravel().tolist()}]}
    client = TestClient(app)
    res = client.post("/api/markers", files=[("photos", ("f.png", buf.getvalue(), "image/png"))],
                      data={"meta": json.dumps(meta)})
    assert res.status_code == 200, res.text
    obs = res.json()["observations"]
    assert len(obs) == 1 and obs[0]["frame"] == 7 and obs[0]["id"] == 3
    assert np.linalg.norm(np.array(obs[0]["sensor"]) - SENSOR) < 0.01

    bad = client.post("/api/markers", files=[("photos", ("f.png", buf.getvalue(), "image/png"))],
                      data={"meta": json.dumps({"frames": []})})
    assert bad.status_code == 400
