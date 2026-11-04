"""사진별 보정 결과로 기준점이 틀린 사진을 가려낸다.

기준점이 틀린 사진 한 장이 섞이면 다른 사진의 좋은 결과까지 흐트러진다
(실제 교실 LiDAR 스캔 대비 책상 위치 오차: 잘 찍은 사진만 0.25 m, 틀린 사진이 섞이면 0.7~0.9 m).
그런 사진은 책상 합치기·교실 크기 추정에서 빼고, 사용자에게 알린다.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from markers import TAG_M, make_detector, marker_object

# 기준점 오차 한도: 사진 대각선의 0.3 % (휴대폰 원본 5712 × 4284 에서 약 21 px).
# 실제 사진에서 잘 찍은 기준점은 5~11 px, 가구 위·다른 벽에 찍은 기준점은 27~38 px 였다
MAX_REF_ERR = 0.003
# 사람이 들고 찍는 카메라 높이 (m). 기준점이 틀리면 0~1 m 처럼 나온다
CAM_H = (0.9, 2.6)
# 교실 크기를 알 때 카메라가 벽 밖으로 나갈 수 있는 거리 (m). 문가에서 찍거나 벽에 붙어 찍으면 조금 나간다
OUTSIDE_M = 1.0
# 바닥 마커(센서 받침 시트)로 잰 카메라 높이와 기준점으로 계산한 높이가 이만큼(m) 다르면 기준점이 틀린 것.
# 시트가 바닥에 놓였다고 가정한다 (책상 위·벽에 두면 이 확인은 빼야 한다). 사진에 시트가 없으면 이 확인만 건너뛴다.
# 실제 사진에서 맞는 기준점은 0.1~0.2 m, 그럴듯하게 틀린 기준점은 0.35 m 차이가 났다
MARKER_H_DIFF = 0.25
# 마커가 이보다 작게(사진 폭 대비) 찍혔으면 쓰지 않는다. 멀고 비스듬한 마커는 높이가 부정확하다
MIN_MARKER = 0.015


def marker_height(img_bgr: np.ndarray, K: np.ndarray) -> float | None:
    """바닥 마커가 충분히 크게 보이면 그 마커로 잰 카메라 높이 (m). 여러 개면 가장 크게 찍힌 것. 없으면 None."""
    corners, ids, _ = make_detector().detectMarkers(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY))
    if ids is None:
        return None
    side = lambda c: float(np.mean([np.linalg.norm(c[k] - c[(k + 1) % 4]) for k in range(4)]))  # noqa: E731
    c = max((c.reshape(4, 2).astype(float) for c in corners), key=side)
    if side(c) < MIN_MARKER * img_bgr.shape[1]:
        return None
    ok, rvec, tvec = cv2.solvePnP(marker_object(TAG_M), c, K, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
    if not ok:
        return None
    R = cv2.Rodrigues(rvec)[0]
    return float(abs((-R.T @ tvec.ravel())[2]))  # 마커 평면(바닥)에서 카메라까지 높이


def photo_problem(cal: dict, size: tuple[int, int], room: tuple[float, float] | None) -> str | None:
    """틀린 사진이면 이유(사용자에게 보일 짧은 문구), 괜찮으면 None.
    cal: 사진 하나의 보정 결과 (reprojection_error_px, camera {x, y, z}, 마커가 보이면 marker_h).
    room: 실측 교실 (가로, 세로), 모르면 None."""
    err = cal["reprojection_error_px"]
    if err > MAX_REF_ERR * math.hypot(*size):
        return f"기준점 오차 {err:.0f}px"
    cam = cal["camera"]
    if not CAM_H[0] <= cam["z"] <= CAM_H[1]:
        return f"카메라 높이 {cam['z']:.1f} m"
    if cal.get("marker_h") is not None and abs(cam["z"] - cal["marker_h"]) > MARKER_H_DIFF:
        return f"바닥 마커로 잰 카메라 높이 {cal['marker_h']:.2f} m 와 {abs(cam['z'] - cal['marker_h']):.2f} m 차이"
    if room is not None:
        out = max(-cam["x"], cam["x"] - room[0], -cam["y"], cam["y"] - room[1], 0.0)
        if out > OUTSIDE_M:
            return f"카메라가 교실 밖 {out:.1f} m"
    return None


def pick_photos(problems: dict[int, str | None], kept: dict[int, int]) -> set[int]:
    """뺄 사진 번호. 남는 사진에 책상이 하나도 없으면(괜찮은 사진이 없으면) 아무것도 빼지 않는다.
    problems: 사진별 photo_problem 결과, kept: 사진별 찾은 책상 수."""
    bad = {p for p, why in problems.items() if why}
    if not any(n for p, n in kept.items() if p not in bad):
        return set()
    return bad
