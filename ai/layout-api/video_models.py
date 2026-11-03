"""영상 등록에 쓰는 모델 (video.py 가 결과를 받아 계산한다). 처음 쓸 때 불러온다.

책상·칠판 찾기 (둘 중 하나, server.py 의 LAYOUT_VIDEO_DETECT)
- Sam3VideoTracker (기본): SAM 3 영상 모드로 연속 프레임 전체를 추적 (같은 책상 = 같은 번호).
  느리다 (RTX 4050 에서 26초 영상 52장에 203초, 프레임 수에 비례) 대신 3D 재구성이 조금 어긋나도 같은 책상으로 모인다
- Sam3KeyframeDetector: 키프레임에만 SAM 3 사진 모드. 사진 등록이 올려 둔 SAM 3 를 그대로 쓴다 (같은 영상 21초).
  추적 번호가 없어 video.group_detections 가 상판 자리로 같은 책상을 묶는데, 재구성이 어긋나는 가장자리에서 겹치거나 흩어진다
  SAM 3.1(멀티플렉스)은 transformers 형식이 없어(facebook/sam3.1 은 원본 체크포인트만) 쓸 수 없다
- MapAnythingReconstructor: 키프레임마다 카메라 자세·렌즈·깊이 (모델 단위 ≈ m)
  설치: pip install git+https://github.com/facebookresearch/map-anything
  가중치: LAYOUT_RECON_MODEL (기본 facebook/map-anything-apache)

GPU 메모리가 작으면(16 GB 미만, LAYOUT_VIDEO_OFFLOAD=auto) 두 모델을 동시에 GPU 에 두지 않는다:
쓸 때만 GPU 로 올리고 끝나면 CPU 로 내린다 (6 GB 노트북에서 SAM 3 3.4 GB + MapAnything 5~6 GB).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from contextlib import contextmanager
from typing import Callable

import cv2
import numpy as np

from video import Track, View

MODELS = Path(__file__).parent / "models"
# 사진 등록과 같은 책상 프롬프트 (server.SAM3_DESK_PROMPT: "school desk" 는 거의 못 잡는다)
PROMPTS = {"student desk": "desk", "blackboard": "board", "whiteboard": "board"}
# 키프레임 검출 임계값 (사진 등록과 같은 값: 책상 0.4, 칠판 0.3)
THRESHOLDS = {"desk": 0.4, "board": 0.3}


def _device():
    import torch
    cuda = torch.cuda.is_available()
    return ("cuda" if cuda else "cpu"), (torch.bfloat16 if cuda else torch.float32)


def _offload() -> bool:
    """모델을 쓸 때만 GPU 에 올릴지. LAYOUT_VIDEO_OFFLOAD = auto(기본: GPU 16 GB 미만이면) | 1 | 0"""
    import torch
    mode = os.environ.get("LAYOUT_VIDEO_OFFLOAD", "auto")
    if mode != "auto":
        return mode == "1"
    return torch.cuda.is_available() and torch.cuda.get_device_properties(0).total_memory < 16 * 2**30


@contextmanager
def _on_device(model, device: str, offload: bool):
    """offload 면 이 안에서만 모델을 GPU 에 두고, 끝나면(실패해도) CPU 로 내려 메모리를 비운다."""
    import torch
    if offload:
        model.to(device)
    try:
        yield
    finally:
        if offload:
            model.to("cpu")
            torch.cuda.empty_cache()


class Sam3KeyframeDetector:
    """키프레임마다 SAM 3 사진 모드로 책상·칠판 마스크 (추적 없음, 검출마다 새 번호).
    sam3 = detectors.Sam3Detector (사진 등록이 올려 둔 것). 같은 장면의 두 검출은 다른 책상으로 본다 (video.group_detections)."""
    name = "sam3-keyframes"
    offload = False  # 사진 등록용 모델이라 GPU 에 그대로 둔다

    def __init__(self, sam3):
        self.sam3 = sam3

    def track(self, frames: list[np.ndarray], keep: set[int],
              progress: Callable[[float], None] | None = None) -> list[Track]:
        """Sam3VideoTracker.track 과 같은 모양: keep 에 든 프레임(키프레임)에서만 찾는다."""
        prompts = {text: (text, THRESHOLDS[label]) for text, label in PROMPTS.items()}
        keys = sorted(keep)
        out: list[Track] = []
        for n, idx in enumerate(keys):
            img = frames[idx]
            found = self.sam3.detect_many(cv2.cvtColor(img, cv2.COLOR_RGB2BGR), prompts)
            for text, dets in found.items():
                for d in dets:
                    if d["polygon"] is None or len(d["polygon"]) < 3:
                        continue
                    mask = np.zeros(img.shape[:2], np.uint8)
                    cv2.fillPoly(mask, [np.round(d["polygon"]).astype(np.int32)], 1)
                    out.append(Track(frame=idx, id=len(out), label=PROMPTS[text], score=d["score"], mask=mask.astype(bool)))
            if progress:
                progress((n + 1) / len(keys))
        return out


class Sam3VideoTracker:
    def __init__(self, path: str | None = None, thr: float = 0.4):
        from transformers import Sam3VideoModel, Sam3VideoProcessor
        if path is None:
            path = str(MODELS / "sam3") if (MODELS / "sam3").exists() else "facebook/sam3"
        self.name = Path(path).name
        self.device, self.dtype = _device()
        self.offload = _offload()
        self.model = Sam3VideoModel.from_pretrained(path).to("cpu" if self.offload else self.device,
                                                             dtype=self.dtype).eval()
        self.processor = Sam3VideoProcessor.from_pretrained(path)
        self.thr = thr

    def track(self, frames: list[np.ndarray], keep: set[int],
              progress: Callable[[float], None] | None = None) -> list[Track]:
        """frames: RGB 연속 프레임. keep 에 든 프레임(키프레임)의 마스크만 돌려준다 (메모리)."""
        import torch
        # 추적 상태(프레임·물체마다 쌓이는 기억)는 GPU 가 작으면 CPU 에 둔다 (영상 길이 × 책상 수만큼 늘어남)
        session = self.processor.init_video_session(video=frames, inference_device=self.device,
                                                    inference_state_device="cpu" if self.offload else None,
                                                    processing_device="cpu", video_storage_device="cpu",
                                                    dtype=self.dtype)
        session = self.processor.add_text_prompt(inference_session=session, text=list(PROMPTS))
        out: list[Track] = []
        with _on_device(self.model, self.device, self.offload), torch.inference_mode():
            for o in self.model.propagate_in_video_iterator(inference_session=session,
                                                            max_frame_num_to_track=len(frames)):
                if progress:
                    progress((o.frame_idx + 1) / len(frames))
                if o.frame_idx not in keep:
                    continue
                r = self.processor.postprocess_outputs(session, o)
                label = {oid: PROMPTS[p] for p, ids in r["prompt_to_obj_ids"].items() for oid in ids}
                for oid, score, mask in zip(r["object_ids"].tolist(), r["scores"].tolist(), r["masks"]):
                    if score >= self.thr and oid in label:
                        out.append(Track(frame=o.frame_idx, id=int(oid), label=label[oid], score=float(score),
                                         mask=mask.cpu().numpy().astype(bool)))
        return out


class MapAnythingReconstructor:
    """load_images 는 평균 비율에 가장 가까운 해상도(긴 변 518)로 줄인 뒤 남는 부분을 잘라낸다(crop).
    잘리면 추적 마스크와 깊이가 어긋나므로, 그 해상도로 미리 늘려 보내 자르는 부분이 없게 한다.
    늘린 비율은 깊이·렌즈(K)에 그대로 반영되고, 마스크도 깊이 해상도로 같이 늘어나므로 계산은 맞는다."""

    def __init__(self, model_id: str | None = None):
        from mapanything.models import MapAnything
        self.name = model_id or os.environ.get("LAYOUT_RECON_MODEL", "facebook/map-anything-apache")
        self.device, _ = _device()
        self.offload = _offload()
        self.model = MapAnything.from_pretrained(self.name).to("cpu" if self.offload else self.device).eval()

    def reconstruct(self, frames: list[np.ndarray], indices: list[int]) -> list[View]:
        """frames: RGB 키프레임, indices: 그 영상 프레임 번호."""
        from mapanything.utils.image import find_closest_aspect_ratio, load_images
        h, w = frames[0].shape[:2]
        size = find_closest_aspect_ratio(w / h, 518)
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for k, img in enumerate(frames):
                p = os.path.join(tmp, f"{k:04d}.png")
                cv2.imwrite(p, cv2.cvtColor(cv2.resize(img, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR))
                paths.append(p)
            views = load_images(paths)
            # 키프레임마다 따로 풀어내(minibatch 1) GPU 메모리를 가장 적게 쓴다. 논문 기준 속도 손해는 거의 없다
            with _on_device(self.model, self.device, self.offload):
                preds = self.model.infer(views, memory_efficient_inference=True, minibatch_size=1, use_amp=True,
                                         amp_dtype="bf16", apply_mask=True, mask_edges=True)
        out = []
        for idx, img, p in zip(indices, frames, preds):
            conf = p.get("conf")
            depth = p["depth_z"][0, ..., 0].float().cpu().numpy()
            out.append(View(frame=idx,
                            K=p["intrinsics"][0].float().cpu().numpy(),
                            pose=p["camera_poses"][0].float().cpu().numpy(),
                            depth=depth,
                            conf=None if conf is None else conf[0].float().cpu().numpy(),
                            # 3D 점군 색: 보낸 키프레임을 깊이 해상도로 (미리 같은 비율로 맞춰 보내서 잘린 곳이 없다)
                            rgb=cv2.resize(img, depth.shape[::-1], interpolation=cv2.INTER_AREA)))
        return out
