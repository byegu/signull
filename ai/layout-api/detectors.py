"""책상 탐지기. 두 가지 백엔드를 같은 형태로 감싼다.

- GroundingDinoDetector: 학습 없이 "desk" 텍스트로 탐지 (프로토타입용)
- YoloDetector: 직접 파인튜닝한 Ultralytics YOLO(-seg) 가중치 (실서비스용)

둘 다 detect(image_bgr) -> list[dict(bbox, score, polygon|None)] 을 돌려준다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np


def nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float = 0.5) -> list[int]:
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou < iou_thr]
    return keep


class GroundingDinoDetector:
    def __init__(self, model_id: str = "IDEA-Research/grounding-dino-tiny",
                 prompt: str = "desk. school desk. table.", box_thr: float = 0.3,
                 text_thr: float = 0.25, device: str | None = None):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(model_id).to(self.device)
        self.prompt, self.box_thr, self.text_thr = prompt, box_thr, text_thr

    def detect(self, image_bgr: np.ndarray, prompt: str | None = None, thr: float | None = None) -> list[dict]:
        from PIL import Image

        image = Image.fromarray(image_bgr[:, :, ::-1])
        inputs = self.processor(images=image, text=prompt or self.prompt, return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            outputs = self.model(**inputs)

        box_thr = thr if thr is not None else self.box_thr
        kwargs = dict(text_threshold=min(self.text_thr, box_thr), target_sizes=[image.size[::-1]])
        try:  # transformers 최신 버전은 threshold, 구버전은 box_threshold
            res = self.processor.post_process_grounded_object_detection(
                outputs, inputs.input_ids, threshold=box_thr, **kwargs)[0]
        except TypeError:
            res = self.processor.post_process_grounded_object_detection(
                outputs, inputs.input_ids, box_threshold=box_thr, **kwargs)[0]

        boxes = res["boxes"].cpu().numpy()
        scores = res["scores"].cpu().numpy()
        # 같은 책상이 "desk"/"table" 로 중복 탐지되는 경우 제거
        keep = nms(boxes, scores, 0.5)
        return [{"bbox": tuple(map(float, boxes[i])), "score": float(scores[i]), "polygon": None}
                for i in keep]


class Sam3Detector:
    """SAM 3: 텍스트 프롬프트로 책상마다 마스크를 준다 (학습 불필요).

    facebook/sam3 가중치는 Hugging Face 에서 사용 승인을 받아야 받을 수 있다.
    승인 후 `hf auth login` → `python fetch_sam3.py` 로 models/sam3 에 받아 두면 server.py 가 자동으로 쓴다.
    """

    LOCAL = Path(__file__).parent / "models" / "sam3"

    def __init__(self, model_id: str | None = None, prompt: str = "school desk", thr: float = 0.4,
                 device: str | None = None):
        import torch
        from transformers import Sam3Model, Sam3Processor

        if model_id is None:
            if not (self.LOCAL / "model.safetensors").exists():
                raise FileNotFoundError(f"SAM 3 가중치가 없습니다: {self.LOCAL} (fetch_sam3.py 실행)")
            model_id = str(self.LOCAL)
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.processor = Sam3Processor.from_pretrained(model_id)
        self.model = Sam3Model.from_pretrained(model_id).to(self.device)
        self.prompt, self.thr = prompt, thr

    def detect(self, image_bgr: np.ndarray, prompt: str | None = None, thr: float | None = None) -> list[dict]:
        return self.detect_many(image_bgr, {"_": (prompt or self.prompt, thr)})["_"]

    def detect_many(self, image_bgr: np.ndarray, prompts: dict[str, tuple[str, float | None]]) -> dict[str, list[dict]]:
        """사진 한 장에 여러 프롬프트: 사진 인코딩(대부분의 시간)은 한 번만 하고 프롬프트마다 재사용한다.
        prompts = {이름: (프롬프트, 임계값 또는 None)} → {이름: 검출 목록}"""
        import cv2
        from PIL import Image

        image = Image.fromarray(image_bgr[:, :, ::-1])
        img_inputs = self.processor(images=image, return_tensors="pt").to(self.device)
        sizes = img_inputs.get("original_sizes").tolist()
        result = {}
        with self.torch.no_grad():
            vision = self.model.get_vision_features(pixel_values=img_inputs.pixel_values)
            for name, (prompt, thr) in prompts.items():
                # SAM 3 는 개념 하나씩 받으므로 "a. b." 형식이면 첫 개념만 쓴다
                text = prompt.split(".")[0].strip()
                txt = self.processor(text=text, return_tensors="pt").to(self.device)
                outputs = self.model(vision_embeds=vision, input_ids=txt.input_ids,
                                     attention_mask=txt.get("attention_mask"))
                res = self.processor.post_process_instance_segmentation(
                    outputs, threshold=thr if thr is not None else self.thr, mask_threshold=0.5, target_sizes=sizes)[0]
                out = []
                for box, score, mask in zip(res["boxes"].cpu().numpy(), res["scores"].cpu().numpy(),
                                            res["masks"].cpu().numpy()):
                    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    poly = max(contours, key=cv2.contourArea).reshape(-1, 2).astype(float) if contours else None
                    out.append({"bbox": tuple(map(float, box)), "score": float(score), "polygon": poly})
                result[name] = out
        return result


class TiledDetector:
    """SAHI 방식 타일 추론: 전체 이미지 + 겹치는 조각들을 각각 탐지한 뒤 합친다.

    뒤쪽 책상은 사진에서 작게 나와 전체 이미지로는 놓치기 쉽다. 조각을 모델 입력 크기로
    키워서 넣으면 작은 책상도 잡힌다. roi 를 주면 그 영역(책상이 있는 바닥 부근)만 조각낸다.
    """

    def __init__(self, base, tile: int = 400, overlap: float = 0.3, max_tiles: int = 9):
        self.base, self.tile, self.overlap, self.max_tiles = base, tile, overlap, max_tiles

    @staticmethod
    def _starts(lo: int, hi: int, size: int, step: int) -> list[int]:
        if hi - lo <= size:
            return [lo]
        starts = list(range(lo, hi - size, step))
        return starts + [hi - size]

    def tiles(self, shape, roi=None) -> list[tuple[int, int, int, int]]:
        h, w = shape[:2]
        x0, y0, x1, y1 = roi or (0, 0, w, h)
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        x1, y1 = min(w, int(x1)), min(h, int(y1))
        size = min(self.tile, x1 - x0, y1 - y0)
        # 조각 수가 너무 많으면(CPU 에서 느림) 조각을 키운다
        while True:
            step = max(1, int(size * (1 - self.overlap)))
            xs, ys = self._starts(x0, x1, size, step), self._starts(y0, y1, size, step)
            if len(xs) * len(ys) <= self.max_tiles or size >= min(x1 - x0, y1 - y0):
                return [(x, y, x + size, y + size) for y in ys for x in xs]
            size = int(size * 1.2)

    def detect(self, image_bgr: np.ndarray, roi=None) -> list[dict]:
        dets = [dict(d, tile=None) for d in self.base.detect(image_bgr)]
        for tx0, ty0, tx1, ty1 in self.tiles(image_bgr.shape, roi):
            crop = np.ascontiguousarray(image_bgr[ty0:ty1, tx0:tx1])
            for d in self.base.detect(crop):
                bx0, by0, bx1, by1 = d["bbox"]
                # 조각 경계에 잘린 박스는 버린다 (이웃 조각이나 전체 이미지에서 온전히 잡힌다)
                cut = ((bx0 < 2 and tx0 > 0) or (by0 < 2 and ty0 > 0)
                       or (bx1 > tx1 - tx0 - 2 and tx1 < image_bgr.shape[1])
                       or (by1 > ty1 - ty0 - 2 and ty1 < image_bgr.shape[0]))
                if cut:
                    continue
                poly = d.get("polygon")
                dets.append({"bbox": (bx0 + tx0, by0 + ty0, bx1 + tx0, by1 + ty0), "score": d["score"],
                             "polygon": None if poly is None else poly + [tx0, ty0], "tile": (tx0, ty0)})
        if not dets:
            return []
        boxes = np.array([d["bbox"] for d in dets], dtype=float)
        scores = np.array([d["score"] for d in dets], dtype=float)
        return [dets[i] for i in nms(boxes, scores, 0.5)]


class YoloDetector:
    def __init__(self, weights: str, conf: float = 0.35, desk_class: int | None = None):
        from ultralytics import YOLO

        self.model = YOLO(weights)
        self.conf = conf
        self.desk_class = desk_class  # None 이면 모든 클래스를 책상으로 취급

    def detect(self, image_bgr: np.ndarray) -> list[dict]:
        r = self.model(image_bgr, conf=self.conf, verbose=False)[0]
        boxes = r.boxes.xyxy.cpu().numpy()
        scores = r.boxes.conf.cpu().numpy()
        classes = r.boxes.cls.cpu().numpy().astype(int)
        polys = r.masks.xy if r.masks is not None else [None] * len(boxes)

        out = []
        for box, score, cls, poly in zip(boxes, scores, classes, polys):
            if self.desk_class is not None and cls != self.desk_class:
                continue
            out.append({"bbox": tuple(map(float, box)), "score": float(score),
                        "polygon": None if poly is None or len(poly) == 0 else np.asarray(poly)})
        return out
