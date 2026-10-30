"""스캔 사진에서 센서 받침 시트의 AprilTag 를 찾아 센서 위치(ARKit 월드 좌표)를 계산한다.

OpenPlan3D Full Dataset 의 사진은 카메라 자세(cameraPoseARFrame)와 렌즈 정보(intrinsics)를 같이 준다.
이 자세는 room.json 과 같은 ARKit 월드 좌표계라, 여기서 구한 좌표는 좌석과 같은 변환으로 교실 좌표가 된다.

사진 한 장 처리 순서
  1) AprilTag 36h11 검출 (코너 서브픽셀 보정)
  2) 한 변 tag_m 정사각형으로 solvePnP(IPPE_SQUARE)
  3) OpenCV 카메라 축(x 오른쪽, y 아래, z 앞) → ARKit 카메라 축(x 오른쪽, y 위, z 뒤) → 카메라 자세로 월드 좌표
  4) 센서 = 마커 중심 + 마커 +X 방향 × offset_m

여러 사진의 검출을 모아 품질 필터·중앙값을 내는 건 프런트(lib/scan/markers.ts)가 한다.
사진을 여러 번에 나눠 보내기 때문이다.

받침 시트: Claude outputs/SigNull_센서_받침시트_AprilTag.pdf (A4, 마커 한 변 12 cm, 센서 자리는 마커 중심 +X 13 cm)
"""
from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image

try:  # iPhone 스캔 사진은 HEIC
    import pillow_heif

    pillow_heif.register_heif_opener()
except ImportError:  # pragma: no cover - 설치 안 됐으면 JPEG·PNG 만 읽는다
    pillow_heif = None

# 받침 시트 규격 (m)
TAG_M = 0.12
OFFSET_M = 0.13
DICTIONARY = cv2.aruco.DICT_APRILTAG_36h11
# OpenCV 카메라 축 → ARKit 카메라 축
CV2AR = np.diag([1.0, -1.0, -1.0])


def make_detector() -> cv2.aruco.ArucoDetector:
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(DICTIONARY))
    params = detector.getDetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    detector.setDetectorParameters(params)
    return detector


def marker_object(tag_m: float) -> np.ndarray:
    """마커 네 꼭짓점 (마커 좌표, ArUco 코너 순서: 왼위, 오른위, 오른아래, 왼아래)."""
    h = tag_m / 2
    return np.array([[-h, h, 0], [h, h, 0], [h, -h, 0], [-h, -h, 0]], dtype=float)


def read_gray(data: bytes) -> np.ndarray:
    """사진을 흑백으로 읽는다. EXIF 회전은 적용하지 않는다 (intrinsics 가 센서 원본 방향 기준)."""
    return np.asarray(Image.open(io.BytesIO(data)).convert("L"))


def pose_matrix(values) -> np.ndarray:
    """열 우선 4×4 (camera → world)."""
    m = np.asarray(values, dtype=float)
    if m.size != 16:
        raise ValueError("pose 는 숫자 16개여야 해요")
    return m.reshape(4, 4).T


def intrinsics_matrix(values, image_size: tuple[int, int], intrinsics_size: tuple[int, int] | None) -> np.ndarray:
    """행 우선 3×3. intrinsics 기준 해상도와 사진 해상도가 다르면 비율로 맞춘다."""
    k = np.asarray(values, dtype=float)
    if k.size != 9:
        raise ValueError("intrinsics 는 숫자 9개여야 해요")
    k = k.reshape(3, 3)
    if intrinsics_size and tuple(intrinsics_size) != tuple(image_size):
        sx, sy = image_size[0] / intrinsics_size[0], image_size[1] / intrinsics_size[1]
        k = np.diag([sx, sy, 1.0]) @ k
    return k


def detect_frame(gray: np.ndarray, K: np.ndarray, pose: np.ndarray, detector=None,
                 tag_m: float = TAG_M, offset_m: float = OFFSET_M) -> list[dict]:
    """사진 한 장의 마커 검출. 검출마다 센서·마커 중심 월드 좌표와 품질 지표를 준다."""
    detector = detector or make_detector()
    corners, ids, _ = detector.detectMarkers(gray)
    if ids is None:
        return []
    obj = marker_object(tag_m)
    out = []
    for c, tag_id in zip(corners, ids.ravel()):
        c = c.reshape(4, 2).astype(float)
        ok, rvec, tvec = cv2.solvePnP(obj, c, K, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
        if not ok:
            continue
        proj, _ = cv2.projectPoints(obj, rvec, tvec, K, None)
        rc = cv2.Rodrigues(rvec)[0]
        rw = pose[:3, :3] @ CV2AR @ rc  # 마커 축 (월드)
        center = (pose @ np.r_[CV2AR @ tvec.ravel(), 1.0])[:3]
        out.append({
            "id": int(tag_id),
            "sensor": [round(float(v), 4) for v in center + offset_m * rw[:, 0]],
            "center": [round(float(v), 4) for v in center],
            # 재투영 오차(px), 마커 한 변 평균(px), 마커 정면에서 벗어난 각도(도), 카메라 거리(m)
            "reproj_px": round(float(np.abs(proj.reshape(4, 2) - c).max()), 3),
            "side_px": round(float(np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)])), 1),
            "view_deg": round(float(np.degrees(np.arccos(min(1.0, abs(rc[2, 2]))))), 1),
            "dist_m": round(float(np.linalg.norm(tvec)), 3),
        })
    return out
