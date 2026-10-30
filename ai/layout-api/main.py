"""교실 사진 → 책상 탐지 → 바닥 좌표(m) → 행/열 배치.

예시
  # 학습 없이 (Grounding DINO), 바닥 4점은 창에서 클릭
  python main.py classroom.jpg --room-width 8 --room-depth 7

  # 파인튜닝한 YOLO-seg 가중치 + 4점 직접 지정
  python main.py classroom.jpg --yolo best.pt --room-width 8 --room-depth 7 \
      --points 102,640 1180,655 930,260 330,250

결과: out/<이름>_layout.json, out/<이름>_detections.jpg, out/<이름>_topdown.png
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from geometry import (Desk, analyze_layout, draw_detections, draw_topdown, floor_homography,
                      foot_point_from_bbox, foot_point_from_mask, pixels_to_floor)

CLICK_ORDER = ["칠판쪽-왼쪽", "칠판쪽-오른쪽", "뒤쪽-오른쪽", "뒤쪽-왼쪽"]


def pick_points(image: np.ndarray) -> list[tuple[int, int]]:
    """창에서 바닥 직사각형의 네 모서리를 순서대로 클릭. Backspace 취소, Enter 확정."""
    pts: list[tuple[int, int]] = []
    win = "click 4 floor corners (Enter=OK, Backspace=undo)"
    scale = min(1.0, 1400 / image.shape[1])
    view = cv2.resize(image, None, fx=scale, fy=scale)

    def on_mouse(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN and len(pts) < 4:
            pts.append((int(x / scale), int(y / scale)))
            print(f"  {CLICK_ORDER[len(pts) - 1]}: {pts[-1]}")

    print("바닥 4점을 순서대로 클릭하세요:", " → ".join(CLICK_ORDER))
    cv2.namedWindow(win)
    cv2.setMouseCallback(win, on_mouse)
    while True:
        canvas = view.copy()
        for i, (x, y) in enumerate(pts):
            p = (int(x * scale), int(y * scale))
            cv2.circle(canvas, p, 6, (0, 255, 0), -1)
            cv2.putText(canvas, str(i + 1), (p[0] + 8, p[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
        cv2.imshow(win, canvas)
        key = cv2.waitKey(20) & 0xFF
        if key == 8 and pts:
            pts.pop()
        elif key in (13, 10) and len(pts) == 4:
            break
        elif key == 27:
            raise SystemExit("취소됨")
    cv2.destroyWindow(win)
    return pts


def build_detector(args):
    if args.yolo:
        from detectors import YoloDetector
        return YoloDetector(args.yolo, conf=args.conf, desk_class=args.desk_class)
    from detectors import GroundingDinoDetector
    return GroundingDinoDetector(prompt=args.prompt, box_thr=args.conf)


def suppress_contained(desks: list[Desk], thr: float = 0.7) -> list[Desk]:
    """다른 박스 안에 대부분 들어가는 박스(상판만/의자만 잡힌 중복)는 큰 박스 쪽만 남긴다."""
    def area(b):
        return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])

    keep = []
    for d in desks:
        dup = False
        for o in desks:
            if o is d or area(o.bbox) < area(d.bbox):
                continue
            ix = max(0.0, min(d.bbox[2], o.bbox[2]) - max(d.bbox[0], o.bbox[0]))
            iy = max(0.0, min(d.bbox[3], o.bbox[3]) - max(d.bbox[1], o.bbox[1]))
            if ix * iy / (area(d.bbox) + 1e-9) > thr and (area(o.bbox) > area(d.bbox) or id(o) < id(d)):
                dup = True
                break
        if not dup:
            keep.append(d)
    return keep


def run(image: np.ndarray, detections: list[dict], floor_pts, room_w: float, room_d: float,
        row_gap: float, col_gap: float, y_offset: float = 0.0,
        desk_width: tuple[float, float] | None = None, x_offset: float = 0.0,
        bounds: tuple[float, float] | None = None, H: np.ndarray | None = None) -> tuple[list[Desk], dict]:
    """탐지 결과를 받아 좌표 변환과 배치 해석까지 수행 (모델과 분리해 테스트 가능).

    floor_pts 는 교실 좌표 (x_offset, y_offset) 에서 시작하는 room_w × room_d 직사각형의 네 모서리.
    desk_width: (최소, 최대) 책상 폭(m). 박스 하단 폭을 바닥 좌표로 환산해 범위 밖이면 제외
                (두 책상을 하나로 묶은 박스, 교탁·사물함 같은 오탐 제거용)
    bounds: 교실 전체 (가로, 세로). 주면 직사각형 대신 교실 범위로 영역 밖 탐지를 거른다
    H: 이미 구한 이미지→바닥 변환이 있으면 floor_pts 대신 사용 (오프셋은 그대로 더해진다)
    """
    if H is None:
        H = floor_homography(floor_pts, room_w, room_d)
    desks = []
    for i, det in enumerate(detections):
        foot = (foot_point_from_mask(det["polygon"]) if det.get("polygon") is not None
                else foot_point_from_bbox(det["bbox"]))
        desks.append(Desk(id=i + 1, bbox=tuple(det["bbox"]), score=det["score"], foot_px=foot,
                          polygon=det.get("polygon")))

    if desks:
        floor = pixels_to_floor(H, [d.foot_px for d in desks])
        for d, (x, y) in zip(desks, floor):
            d.x_m, d.y_m = float(x) + x_offset, float(y) + y_offset

    if desk_width:
        def width_m(d):
            x1, _, x2, y2 = d.bbox
            a, b = pixels_to_floor(H, [(x1, y2), (x2, y2)])
            return float(np.hypot(*(a - b)))
        desks = [d for d in desks if desk_width[0] <= width_m(d) <= desk_width[1]]
    desks = suppress_contained(desks)

    # 지정한 바닥 영역 밖(벽, 교탁 등)으로 떨어진 탐지는 제외
    tol = 0.5
    bx0, by0, bx1, by1 = ((0.0, 0.0, *bounds) if bounds
                          else (x_offset, y_offset, x_offset + room_w, y_offset + room_d))
    desks = [d for d in desks if bx0 - tol <= d.x_m <= bx1 + tol and by0 - tol <= d.y_m <= by1 + tol]
    summary = analyze_layout(desks, row_gap, col_gap)
    desks.sort(key=lambda d: (d.row, d.col))
    for i, d in enumerate(desks):
        d.id = i + 1
    return desks, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image")
    ap.add_argument("--room-width", type=float, required=True, help="4점 직사각형의 가로 길이(m)")
    ap.add_argument("--room-depth", type=float, required=True, help="4점 직사각형의 세로 길이(m)")
    ap.add_argument("--points", nargs=4, metavar="X,Y",
                    help="바닥 4점 픽셀 좌표 (칠판쪽-왼, 칠판쪽-오, 뒤-오, 뒤-왼). 없으면 클릭")
    ap.add_argument("--yolo", help="Ultralytics YOLO 가중치 경로. 없으면 Grounding DINO 사용")
    ap.add_argument("--desk-class", type=int, default=None, help="YOLO 에서 책상 클래스 id")
    ap.add_argument("--prompt", default="desk. school desk. table.")
    ap.add_argument("--conf", type=float, default=0.3)
    ap.add_argument("--row-gap", type=float, default=0.5, help="행을 나누는 최소 간격(m)")
    ap.add_argument("--col-gap", type=float, default=0.3, help="열을 나누는 최소 간격(m)")
    ap.add_argument("--y-offset", type=float, default=0.0,
                    help="4점 직사각형의 칠판쪽 변이 기준선에서 떨어진 거리(m)")
    ap.add_argument("--desk-width", nargs=2, type=float, metavar=("MIN", "MAX"),
                    help="책상 폭 허용 범위(m). 예: 0.4 0.95")
    ap.add_argument("--dets", help="저장해 둔 탐지 결과 JSON (모델 실행 생략)")
    ap.add_argument("--out", default="out")
    args = ap.parse_args()

    image = cv2.imread(args.image)
    if image is None:
        raise SystemExit(f"이미지를 열 수 없습니다: {args.image}")

    floor_pts = ([tuple(map(float, p.split(","))) for p in args.points] if args.points
                 else pick_points(image))

    if args.dets:
        detections = json.loads(Path(args.dets).read_text(encoding="utf-8"))
    else:
        print("책상 탐지 중...")
        detections = build_detector(args).detect(image)
    print(f"  탐지 {len(detections)}개")

    desks, summary = run(image, detections, floor_pts, args.room_width, args.room_depth,
                         args.row_gap, args.col_gap, args.y_offset, args.desk_width)
    print(f"  필터 후 {len(desks)}개")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(args.image).stem
    result = {**summary, "room": {"width_m": args.room_width, "depth_m": args.room_depth},
              "floor_points_px": [list(p) for p in floor_pts],
              "desks": [d.to_dict() for d in desks]}
    (out_dir / f"{stem}_layout.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                                 encoding="utf-8")
    cv2.imwrite(str(out_dir / f"{stem}_detections.jpg"), draw_detections(image, desks, floor_pts))
    cv2.imwrite(str(out_dir / f"{stem}_topdown.png"),
                draw_topdown(desks, args.room_width, args.room_depth + args.y_offset))

    print(f"배치: {summary['layout']}  {summary['rows']}행 x {summary['cols']}열, 책상 {summary['count']}개")
    for d in desks:
        print(f"  #{d.id:2d}  {d.row}행 {d.col}열  x={d.x_m:5.2f}m  y={d.y_m:5.2f}m")
    print(f"결과 저장: {out_dir.resolve()}")


if __name__ == "__main__":
    main()
