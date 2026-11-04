/**
 * 휴대폰 영상 → 분석 서버에 보낼 연속 프레임·키프레임 (영상으로 등록하기 /setup/room).
 * 원본 영상(수백 MB)은 올리지 않는다. 브라우저에서 초당 몇 장만 뽑아 긴 변 768px JPEG 로 줄여 보낸다.
 * - 연속 프레임: 서버가 책상을 프레임 사이에서 추적하는 데 쓴다 (같은 책상 = 같은 번호)
 * - 키프레임: 그중 고르게 퍼진 선명한 장면. 서버가 카메라 위치·깊이(3D 재구성)를 구하는 데 쓴다
 */

/**
 * 초당 뽑을 장 수, 최대 장 수. 분석 서버는 LAYOUT_MAX_VIDEO_FRAMES(기본 120, 8 GB GPU 는 60)보다 많으면 고르게 골라 추적한다.
 * SAM 3 추적은 프레임 수에 비례해 느려진다 (RTX 4050 6 GB: 16장 약 80초) → 초당 2장, 최대 120장
 */
export const FRAME_FPS = 2;
export const MAX_FRAMES = 120;
/**
 * 키프레임 수. 많으면 한 바퀴 돈 장면이 두 겹으로 어긋나기 쉽고(MapAnything 논문) GPU 메모리도 모자란다
 * (6 GB 에서 16장 38초 · 32장 332초) → 16장
 */
export const KEYFRAMES = 16;
export const FRAME_LONG_SIDE = 768;
/** 이보다 짧으면 교실 한 바퀴가 안 된다 (초) */
export const MIN_SECONDS = 15;
export const MAX_SECONDS = 180;

/** 뽑을 시각들(초). 길면 초당 장 수를 줄여 maxFrames 를 넘지 않게 한다. 끝 프레임은 디코딩이 불안정해 조금 앞에서 멈춘다 */
export function frameTimes(duration: number, fps = FRAME_FPS, maxFrames = MAX_FRAMES): number[] {
  if (!(duration > 0)) return [];
  const step = Math.max(1 / fps, duration / maxFrames);
  const out: number[] = [];
  for (let t = step / 2; t < duration - 0.05 && out.length < maxFrames; t += step) out.push(Math.round(t * 1000) / 1000);
  return out;
}

/** 긴 변을 long 으로 줄인 크기 (늘리지는 않음, 짝수) */
export function fitSize(w: number, h: number, long = FRAME_LONG_SIDE): [number, number] {
  const s = Math.min(1, long / Math.max(w, h));
  const even = (v: number) => Math.max(2, Math.round((v * s) / 2) * 2);
  return [even(w), even(h)];
}

/** 선명도: 흑백 영상의 라플라시안 분산 (흔들려 흐린 프레임일수록 작다) */
export function sharpness(gray: ArrayLike<number>, w: number, h: number): number {
  let sum = 0;
  let sq = 0;
  let n = 0;
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const v = 4 * gray[i] - gray[i - 1] - gray[i + 1] - gray[i - w] - gray[i + w];
      sum += v;
      sq += v * v;
      n++;
    }
  }
  if (!n) return 0;
  const mean = sum / n;
  return sq / n - mean * mean;
}

/** 키프레임: 영상을 count 구간으로 나눠 구간마다 가장 선명한 프레임 (시간 순, 고르게 퍼짐) */
export function pickKeyframes(scores: number[], count = KEYFRAMES): number[] {
  const n = scores.length;
  if (n <= count) return scores.map((_, i) => i);
  const out: number[] = [];
  for (let k = 0; k < count; k++) {
    const lo = Math.floor((k * n) / count);
    const hi = Math.floor(((k + 1) * n) / count);
    let best = lo;
    for (let i = lo + 1; i < hi; i++) if (scores[i] > scores[best]) best = i;
    out.push(best);
  }
  return out;
}

export const NO_PICTURE =
  '이 브라우저에서는 영상 화면을 열 수 없어요(아이폰 HEVC 영상 등). 휴대폰 설정 > 카메라 > 포맷에서 "높은 호환성"으로 찍거나 Safari·Edge 에서 올려 주세요.';

export interface VideoFrames {
  frames: Blob[];
  keyframes: number[];
  duration: number;
}

function once(target: HTMLVideoElement, ok: string, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const off = () => {
      target.removeEventListener(ok, done);
      target.removeEventListener('error', fail);
      signal?.removeEventListener('abort', stop);
    };
    const done = () => {
      off();
      resolve();
    };
    const fail = () => {
      off();
      reject(new Error('영상을 열 수 없어요. 휴대폰 카메라로 찍은 MP4·MOV 영상을 올려 주세요.'));
    };
    // 기다리는 도중 그만둬도 끝나게 한다 (넘기기가 끝나지 않으면 영상·URL 을 놓지 못한다)
    const stop = () => {
      off();
      reject(new DOMException('aborted', 'AbortError'));
    };
    if (signal?.aborted) return reject(new DOMException('aborted', 'AbortError'));
    target.addEventListener(ok, done);
    target.addEventListener('error', fail);
    signal?.addEventListener('abort', stop);
  });
}

/** 영상 길이 (초). 너무 짧거나 길면 안내 문구로 실패 */
export function checkDuration(duration: number): string | null {
  if (!Number.isFinite(duration) || duration <= 0) return '영상 길이를 읽지 못했어요. 다른 영상으로 해 주세요.';
  if (duration < MIN_SECONDS) return `영상이 너무 짧아요 (${Math.round(duration)}초). 교실을 한 바퀴 돌며 ${MIN_SECONDS}초 이상 찍어 주세요.`;
  if (duration > MAX_SECONDS) return `영상이 너무 길어요 (${Math.round(duration)}초). ${MAX_SECONDS / 60}분 안으로 찍어 주세요.`;
  return null;
}

/**
 * 영상에서 프레임을 뽑는다 (브라우저 전용: video + canvas).
 * onProgress(뽑은 장 수, 전체 장 수)
 */
export async function extractFrames(
  file: File,
  { onProgress, signal }: { onProgress?: (done: number, total: number) => void; signal?: AbortSignal } = {},
): Promise<VideoFrames> {
  const url = URL.createObjectURL(file);
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.preload = 'auto';
  try {
    const meta = once(video, 'loadedmetadata', signal);
    video.src = url;
    await meta;
    if (video.duration === Infinity) {
      // 브라우저로 녹화한 WebM 은 길이가 비어 있다 → 끝으로 넘겨 길이를 계산하게 한다
      const known = once(video, 'durationchange', signal);
      video.currentTime = 1e101;
      await known;
    }
    const err = checkDuration(video.duration);
    if (err) throw new Error(err);
    // 브라우저가 영상 코덱(아이폰 HEVC 등)을 못 풀면 소리만 열려 크기가 0 이다 → 검은 프레임을 보내지 않는다
    if (!video.videoWidth || !video.videoHeight) throw new Error(NO_PICTURE);
    const [w, h] = fitSize(video.videoWidth, video.videoHeight);
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d', { willReadFrequently: true })!;
    // 선명도는 작은 흑백으로 잰다 (빠르게)
    const small = document.createElement('canvas');
    const [sw, sh] = fitSize(w, h, 192);
    small.width = sw;
    small.height = sh;
    const sctx = small.getContext('2d', { willReadFrequently: true })!;

    const times = frameTimes(video.duration);
    const frames: Blob[] = [];
    const scores: number[] = [];
    for (const t of times) {
      if (signal?.aborted) throw new DOMException('aborted', 'AbortError');
      const seeked = once(video, 'seeked', signal);
      video.currentTime = t;
      await seeked;
      ctx.drawImage(video, 0, 0, w, h);
      sctx.drawImage(canvas, 0, 0, sw, sh);
      const rgba = sctx.getImageData(0, 0, sw, sh).data;
      const gray = new Float32Array(sw * sh);
      for (let i = 0; i < gray.length; i++) gray[i] = 0.299 * rgba[i * 4] + 0.587 * rgba[i * 4 + 1] + 0.114 * rgba[i * 4 + 2];
      scores.push(sharpness(gray, sw, sh));
      frames.push(
        await new Promise<Blob>((resolve, reject) =>
          canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('프레임을 저장하지 못했어요.'))), 'image/jpeg', 0.85),
        ),
      );
      onProgress?.(frames.length, times.length);
    }
    if (frames.length < KEYFRAMES / 2) throw new Error('영상에서 프레임을 충분히 뽑지 못했어요. 다른 영상으로 해 주세요.');
    return { frames, keyframes: pickKeyframes(scores), duration: video.duration };
  } finally {
    video.removeAttribute('src');
    video.load();
    URL.revokeObjectURL(url);
  }
}
