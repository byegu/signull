"""기준점이 틀린 사진 판별 테스트. 수치는 실제 교실 사진(5712 × 4284)에서 나온 보정 결과.

  .venv\\Scripts\\python -X utf8 test_photo_check.py
"""
import cv2
import numpy as np

from markers import TAG_M, marker_object
from photo_check import marker_height, photo_problem, pick_photos

SIZE = (5712, 4284)
ROOM = (7.98, 9.05)
results = []


def report(name, ok, msg):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {msg}")
    results.append(ok)


def cal(err, x, y, z):
    return {"reprojection_error_px": err, "camera": {"x": x, "y": y, "z": z}}


# 1) 잘 찍은 사진: 앞 가운데 벽에 붙어 찍어 칠판 벽 밖 0.75 m 로 나왔지만 괜찮다
good = photo_problem(cal(5.46, 4.50, -0.75, 1.84), SIZE, ROOM)
report("잘 찍은 사진은 그대로", good is None, f"{good}")

# 2) 다른 벽 점을 '뒷벽'으로 지정 → 기준점 오차 38 px
why = photo_problem(cal(37.56, 9.03, 4.45, 1.13), SIZE, ROOM)
report("기준점 오차가 크면 제외", why is not None and "오차" in why, f"{why}")

# 3) 오차는 작지만 카메라가 바닥에 붙음 (모서리 순서가 틀린 경우)
why = photo_problem(cal(8.65, 8.0, 0.0, 0.0), SIZE, ROOM)
report("카메라 높이가 말이 안 되면 제외", why is not None and "높이" in why, f"{why}")

# 4) 오차·높이는 그럴듯하지만 카메라가 교실 왼쪽 벽 밖 1.3 m
why = photo_problem(cal(8.14, -1.34, 3.33, 1.09), SIZE, ROOM)
report("교실 크기를 알면 벽 밖 카메라 제외", why is not None and "밖" in why, f"{why}")

# 5) 교실 크기를 모르면 위치로는 판단하지 않는다 (사진마다 원점이 달라서)
why = photo_problem(cal(8.14, -1.34, 3.33, 1.09), SIZE, None)
report("교실 크기를 모르면 위치는 안 봄", why is None, f"{why}")

# 6) 작은 사진이면 한도도 작아진다 (1200 × 900 → 약 4.5 px)
why = photo_problem(cal(8.0, 4.0, 4.0, 1.5), (1200, 900), ROOM)
report("한도는 사진 크기에 비례", why is not None, f"{why}")

# 7) 틀린 사진만 뺀다
dropped = pick_photos({0: "기준점 오차 38px", 1: "카메라가 교실 밖 1.3 m", 2: None}, {0: 7, 1: 12, 2: 12})
report("틀린 사진만 제외", dropped == {0, 1}, f"{sorted(dropped)}")

# 8) 다 틀렸으면 빼지 않는다 (지금처럼 경고만)
dropped = pick_photos({0: "기준점 오차 38px", 1: "카메라 높이 0.4 m"}, {0: 7, 1: 3})
report("모두 틀리면 빼지 않음", dropped == set(), f"{sorted(dropped)}")

# 9) 괜찮은 사진에 책상이 없으면 빼지 않는다 (빼면 결과가 비어 버림)
dropped = pick_photos({0: "기준점 오차 38px", 1: None}, {0: 7, 1: 0})
report("남는 사진에 책상이 없으면 빼지 않음", dropped == set(), f"{sorted(dropped)}")

# 10) 기준점 계산 높이 1.25 m, 바닥 마커로 잰 높이 1.60 m (실제로 놓친 사진) → 제외
why = photo_problem({**cal(7.29, 4.28, 8.0, 1.25), "marker_h": 1.60}, SIZE, ROOM)
report("마커 높이와 크게 다르면 제외", why is not None and "마커" in why, f"{why}")

# 11) 맞는 기준점은 마커 높이와 0.12 m 차이 → 그대로
why = photo_problem({**cal(10.65, 6.21, 1.34, 1.55), "marker_h": 1.43}, SIZE, ROOM)
report("마커 높이와 비슷하면 그대로", why is None, f"{why}")


def marker_photo(cam_h, size=(2000, 1500), f=1500.0):
    """높이 cam_h 에서 1.2 m 앞 바닥의 마커를 내려다보는 합성 사진."""
    w, h = size
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1.0]])
    # 마커 좌표: 바닥 z=0 (위가 +z), 카메라는 마커 뒤 1.2 m · 높이 cam_h 에서 마커를 본다 (OpenCV 축: x 오른쪽, y 아래, z 앞)
    pos = np.array([0.0, -1.2, cam_h])
    z = -pos / np.linalg.norm(pos)
    x = np.cross(z, [0, 0, 1.0]); x /= np.linalg.norm(x)
    R = np.array([x, np.cross(z, x), z])
    t = -R @ pos
    uv, _ = cv2.projectPoints(marker_object(TAG_M), cv2.Rodrigues(R)[0], t, K, None)
    tag = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), 2, 400)
    tag = cv2.copyMakeBorder(tag, 50, 50, 50, 50, cv2.BORDER_CONSTANT, value=255)  # 흰 여백 (종이)
    src = np.array([[50, 50], [450, 50], [450, 450], [50, 450]], np.float32)  # 마커 코너: 왼위, 오른위, 오른아래, 왼아래
    H = cv2.getPerspectiveTransform(src, uv.reshape(4, 2).astype(np.float32))
    img = cv2.warpPerspective(tag, H, (w, h), borderValue=200)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), K


# 12) 합성 사진: 바닥 마커로 카메라 높이를 잰다
img, K = marker_photo(1.55)
mh = marker_height(img, K)
report("바닥 마커로 카메라 높이", mh is not None and abs(mh - 1.55) < 0.03, f"{mh}")

# 13) 마커가 없으면 None
mh = marker_height(np.full((1500, 2000, 3), 200, np.uint8), K)
report("마커가 없으면 높이 없음", mh is None, f"{mh}")

print(f"\n{sum(results)}/{len(results)} 통과")
raise SystemExit(0 if all(results) else 1)
