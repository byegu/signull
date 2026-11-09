"""영상 등록에 쓰는 모델 (video.py 가 결과를 받아 계산한다). 처음 쓸 때 불러온다.

- Sam3VideoTracker: SAM 3 영상 모드로 연속 프레임 전체를 추적 (같은 책상 = 같은 번호).
  느리다 (RTX 4050 에서 26초 영상 52장에 203초, 프레임 수에 비례) 대신 3D 재구성이 조금 어긋나도 같은 책상으로 모인다.
  키프레임에만 SAM 3 사진 모드로 찾는 방식은 10배 빠르지만(21초) 실제 영상에서 가장자리 책상이 겹치거나 흩어져 뺐다
  SAM 3.1(멀티플렉스)은 transformers 형식이 없어(facebook/sam3.1 은 원본 체크포인트만) 쓸 수 없다
- MapAnythingReconstructor: 키프레임마다 카메라 자세·렌즈·깊이 (모델 단위 ≈ m)
  설치: pip install git+https://github.com/facebookresearch/map-anything
  가중치: LAYOUT_RECON_MODEL (기본 facebook/map-anything-apache)

GPU 메모리가 작으면(16 GB 미만, LAYOUT_VIDEO_OFFLOAD=auto) 두 모델을 동시에 GPU 에 두지 않는다:
쓸 때만 GPU 로 올리고 끝나면 CPU 로 내린다 (6 GB 노트북에서 SAM 3 3.4 GB + MapAnything 5~6 GB).
GPU 메모리를 조금 남겨 두어(reserve_gpu_memory) 넘쳐도 복구 가능한 오류가 나게 한다 (8 GB 노트북에서 sticky 오류로 서버가 멈춤).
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


def free_gpu():
    """버려진 텐서(실패한 작업의 중간값 등)까지 치우고 PyTorch 가 쥔 GPU 캐시를 돌려준다.
    6 GB GPU 에서는 이걸 안 하면 다음 작업이 모델을 옮기다가 메모리가 넘친다.
    sticky CUDA 오류 뒤에는 이것까지 같은 오류로 실패하므로 삼킨다 (원래 오류를 가리지 않게)."""
    import gc

    import torch
    gc.collect()
    if torch.cuda.is_available():
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass


def is_gpu_oom(e: BaseException) -> bool:
    """GPU 메모리 부족 (torch.OutOfMemoryError 또는 CUDA error: out of memory)"""
    return "out of memory" in str(e).lower()


def is_cuda_broken(e: BaseException) -> bool:
    """CUDA 컨텍스트가 망가진 오류 (sticky error. 예: CUDA error: out of memory, illegal memory access).
    한 번 나면 이 프로세스의 GPU 호출은 모두 실패하므로 서버를 다시 띄워야 한다.
    PyTorch 할당기가 내는 torch.OutOfMemoryError("CUDA out of memory. Tried to allocate …")는 비우면 다시 쓸 수 있어 아니다."""
    if type(e).__name__ == "OutOfMemoryError":
        return False
    return type(e).__name__ == "AcceleratorError" or "cuda error" in str(e).lower()


def reserve_gpu_memory():
    """PyTorch 가 GPU 메모리를 끝까지 쓰지 않게 LAYOUT_GPU_RESERVE_MB 만큼 남긴다.
    auto(기본) = GPU 8 GB 이상이면 512 MB, 그보다 작으면 0 (6 GB 는 MapAnything 만으로 빠듯해 남길 여유가 없다).
    할당기가 다 채우면 cuBLAS 작업 공간·커널 실행이 드라이버에서 메모리를 못 받아 sticky 오류(CUDA error: out of memory)가 난다.
    상한을 두면 그 전에 할당기가 복구 가능한 torch.OutOfMemoryError 를 내서, 프레임을 줄여 다시 돌릴 수 있다."""
    import torch
    if not torch.cuda.is_available():
        return
    total = torch.cuda.get_device_properties(0).total_memory
    mode = os.environ.get("LAYOUT_GPU_RESERVE_MB", "auto")
    mb = (512 if total >= 7.5 * 2**30 else 0) if mode == "auto" else float(mode)
    if mb <= 0:
        return
    torch.cuda.set_per_process_memory_fraction(max(0.5, 1 - mb * 2**20 / total), 0)


@contextmanager
def _on_device(model, device: str, offload: bool):
    """offload 면 이 안에서만 모델을 GPU 에 두고, 끝나면(실패해도) CPU 로 내려 메모리를 비운다."""
    try:
        if offload:
            model.to(device)  # 올리다 넘쳐도 아래에서 CPU 로 모은다 (반만 GPU 에 남지 않게)
        yield
    finally:
        if offload:
            model.to("cpu")
            free_gpu()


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
        tc = self.model.config.tracker_config
        # 추적기가 다시 읽는 지난 프레임 수: 마스크 기억(num_maskmem − 1)·물체 포인터(max_object_pointers_in_encoder − 1) 중 큰 쪽
        self.memory_frames = max(tc.num_maskmem, tc.max_object_pointers_in_encoder)

    def track(self, frames: list[np.ndarray], keep: set[int],
              progress: Callable[[float], None] | None = None,
              check: Callable[[], None] | None = None) -> list[Track]:
        """frames: RGB 연속 프레임. keep 에 든 프레임(키프레임)의 마스크만 돌려준다 (메모리).
        check: 프레임마다 부른다. 예외를 내면 멈춘다 (취소). SAM 3 는 처음 몇 장을 모아 두었다 내보내서
        progress 만으로는 첫 결과까지(약 1분 반) 멈출 수 없다."""
        import torch
        # 추적 상태(프레임·물체마다 쌓이는 기억)는 GPU 가 작으면 CPU 에 둔다 (영상 길이 × 책상 수만큼 늘어남)
        session = self.processor.init_video_session(video=frames, inference_device=self.device,
                                                    inference_state_device="cpu" if self.offload else None,
                                                    processing_device="cpu", video_storage_device="cpu",
                                                    dtype=self.dtype)
        session = self.processor.add_text_prompt(inference_session=session, text=list(PROMPTS))
        out: list[Track] = []
        keep_frames = track_memory_frames(self.memory_frames)

        def before_frame(_module, _args, kwargs):
            if check:
                check()
            if keep_frames and kwargs.get("frame_idx") is not None:
                prune_tracker_memory(session, kwargs["frame_idx"], keep_frames)
            release_cached_gpu(torch)

        hook = self.model.register_forward_pre_hook(before_frame, with_kwargs=True)
        try:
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
        finally:
            hook.remove()
        return out


CACHE_SLACK = 1 << 30  # 쓰지 않는데 잡아 둔 GPU 메모리가 이만큼 넘으면 돌려준다


def release_cached_gpu(torch) -> bool:
    """물체 수가 바뀔 때마다 PyTorch 가 새 크기의 블록을 잡고 놓지 않아, 실제 사용(약 3 GB)보다
    예약이 훨씬 커진다 (6 GB GPU 에서 5.8 GB → 공유 메모리로 넘쳐 프레임당 수 분).
    예약 − 사용이 CACHE_SLACK 을 넘으면 캐시를 비운다."""
    if not torch.cuda.is_available():
        return False
    if torch.cuda.memory_reserved() - torch.cuda.memory_allocated() <= CACHE_SLACK:
        return False
    torch.cuda.empty_cache()
    return True


def track_memory_frames(model_frames: int) -> int:
    """추적 중 남길 지난 프레임 수. LAYOUT_TRACK_MEMORY = auto(기본: 추적기가 다시 읽는 수) | 0(정리 안 함) | 숫자.
    숫자는 추적기가 읽는 수보다 작게 줄이지 않는다 (지우면 추적이 달라진다)."""
    mode = os.environ.get("LAYOUT_TRACK_MEMORY", "auto")
    if mode == "auto":
        return model_frames
    n = int(mode)
    return 0 if n <= 0 else max(n, model_frames)


def prune_tracker_memory(session, frame_idx: int, keep: int) -> int:
    """SAM 3 영상 추적 기억 정리: 책상마다 쌓이는 지난 프레임 출력(마스크 기억·포인터) 중 frame_idx − keep 보다 앞은 지운다.

    추적기는 지난 num_maskmem − 1 장의 마스크 기억과 max_object_pointers_in_encoder − 1 장의 물체 포인터만 다시 읽는다
    (transformers Sam3TrackerVideoModel). 그보다 오래된 출력은 쓰이지 않는데도 끝까지 남아 프레임 × 책상 수만큼 쌓였다
    (103_test_5-4: 6 GB GPU 에서 60장이 넘쳐 프레임당 약 8분). 처음 잡힌 프레임(conditioning)은 계속 쓰이므로 남긴다.
    → 지운 출력 수"""
    before = frame_idx - keep
    removed = 0
    for per_obj in session.output_dict_per_obj.values():
        old = per_obj["non_cond_frame_outputs"]
        for f in [f for f in old if f < before]:
            del old[f]
            removed += 1
    return removed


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
        del preds  # 결과 텐서는 GPU 에 남아 있으므로 numpy 로 옮긴 뒤 바로 비운다
        free_gpu()
        return out
