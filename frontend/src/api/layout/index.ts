import type { LayoutRequest, LayoutResult, MarkerFrame, MarkerResult } from './types';
import type { VideoJob, VideoLayoutRequest, VideoLayoutResult } from './types';

export type * from './types';

/**
 * 사진 배치 분석 서버 주소. 백엔드(/api 프록시)와 따로 떠 있는 Python 서버라 직접 부른다.
 * 다른 주소면 frontend/.env.local 에 VITE_LAYOUT_API=http://…/api
 * 배포 빌드는 기본 주소를 쓰지 않는다: https 화면에서 http://127.0.0.1 은 브라우저가 막고, 막지 않아도 사용자 PC를 부르게 된다.
 */
export const LAYOUT_API: string | null =
  (import.meta.env.VITE_LAYOUT_API as string | undefined) || (import.meta.env.DEV ? 'http://127.0.0.1:8100/api' : null);

export const SERVER_DOWN = '사진 분석 서버에 연결할 수 없어요. ai/layout-api 서버가 켜져 있는지 확인해 주세요.';
export const NO_SERVER = '사진 분석 서버 주소가 설정되지 않았어요. 배포 환경에 VITE_LAYOUT_API 를 넣어 주세요.';

/** 사진과 바닥 기준점을 보내 책상 배치를 받는다. 책상만 찾는다 (의자·교탁 등은 찾지 않음). 좌석 배치를 주면 좌석을 정확히 그 행 × 열로 나눈다 */
export async function analyzeRoomPhotos(req: LayoutRequest, signal?: AbortSignal): Promise<LayoutResult> {
  if (!LAYOUT_API) throw new Error(NO_SERVER);
  const form = new FormData();
  for (const p of req.photos) form.append('photos', p.file, p.file.name);
  form.append(
    'meta',
    JSON.stringify({
      room: req.room,
      desk: req.desk,
      template: req.template,
      tiled: true,
      objects: false,
      photos: req.photos.map((p) => ({ corners: p.corners, size: p.natural, rect: null, wall_points: p.wallPoints })),
    }),
  );

  return post<LayoutResult>('/layout', form, signal);
}

/**
 * 스캔 사진에서 센서 받침 시트 마커를 찾는다. 사진마다 검출을 돌려준다 (모으기·중앙값은 lib/scan/markers.ts).
 * HEIC 사진을 그대로 보낸다 (브라우저 대부분이 HEIC 를 못 읽어서 서버가 읽는다)
 */
export async function detectMarkers(frames: MarkerFrame[], signal?: AbortSignal): Promise<MarkerResult> {
  if (!LAYOUT_API) throw new Error(NO_SERVER);
  const form = new FormData();
  for (const f of frames) form.append('photos', f.image, `frame_${f.index}`);
  form.append(
    'meta',
    JSON.stringify({ frames: frames.map((f) => ({ index: f.index, intrinsics: f.intrinsics, intrinsics_size: f.intrinsicsSize, pose: f.pose })) }),
  );
  return post<MarkerResult>('/markers', form, signal);
}

async function post<T>(path: string, form: FormData, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${LAYOUT_API}${path}`, { method: 'POST', body: form, signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new Error(SERVER_DOWN);
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === 'string' ? body.detail : `사진 분석에 실패했어요 (${res.status})`);
  }
  return (await res.json()) as T;
}

/** 영상 분석 상태를 물어보는 간격 (ms) */
const VIDEO_POLL_MS = 2000;

/** 휴대폰 영상 프레임을 보내 분석 작업을 시작한다. 작업 번호를 돌려준다 */
export async function startVideoAnalysis(req: VideoLayoutRequest, signal?: AbortSignal): Promise<string> {
  if (!LAYOUT_API) throw new Error(NO_SERVER);
  const form = new FormData();
  req.frames.forEach((f, i) => form.append('frames', f, `frame_${String(i).padStart(4, '0')}.jpg`));
  form.append('meta', JSON.stringify({ keyframes: req.keyframes, room: req.room, desk: req.desk, template: req.template }));
  return (await post<{ job: string }>('/video', form, signal)).job;
}

export async function getVideoJob(job: string, signal?: AbortSignal): Promise<VideoJob> {
  if (!LAYOUT_API) throw new Error(NO_SERVER);
  let res: Response;
  try {
    res = await fetch(`${LAYOUT_API}/video/${encodeURIComponent(job)}`, { signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new Error(SERVER_DOWN);
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === 'string' ? body.detail : `영상 분석 상태를 받지 못했어요 (${res.status})`);
  }
  return (await res.json()) as VideoJob;
}

/**
 * 영상 분석: 작업을 시작하고 끝날 때까지 상태를 물어본다 (몇 분 걸림). onProgress 로 서버 단계·진행률을 알린다.
 * 서버 결과에는 사진별 미리보기가 없어 photos 는 빈 목록으로 채운다 (사진 결과와 같은 화면·확정 흐름을 쓰기 위해)
 */
export async function analyzeRoomVideo(
  req: VideoLayoutRequest,
  { signal, onProgress }: { signal?: AbortSignal; onProgress?: (job: VideoJob) => void } = {},
): Promise<VideoLayoutResult> {
  const job = await startVideoAnalysis(req, signal);
  // 명시 취소·로그아웃이면 서버 작업도 그만둔다. 앱 내 화면 이동은 signal을 취소하지 않는다.
  // 새로고침·탭 닫기·주소 이동은 화면 정리(abort)가 돌지 않으므로 pagehide 에서도 보낸다 (keepalive: 페이지가 닫혀도 전송)
  const cancel = () => {
    void fetch(`${LAYOUT_API}/video/${encodeURIComponent(job)}/cancel`, { method: 'POST', keepalive: true }).catch(() => undefined);
  };
  if (signal?.aborted) {
    cancel();
    throw new DOMException('aborted', 'AbortError');
  }
  signal?.addEventListener('abort', cancel, { once: true });
  globalThis.addEventListener?.('pagehide', cancel);
  try {
    let misses = 0;
    for (;;) {
      await sleep(VIDEO_POLL_MS, signal);
      let s: VideoJob;
      try {
        s = await getVideoJob(job, signal);
        misses = 0;
      } catch (err) {
        // 몇 분짜리 작업이라 한두 번 못 물어본 것으로 버리지 않는다 (서버가 꺼졌거나 작업이 없어졌으면 그만)
        if (signal?.aborted || !(err instanceof Error) || err.message !== SERVER_DOWN || ++misses > VIDEO_POLL_RETRIES) throw err;
        continue;
      }
      onProgress?.(s);
      if (s.status === 'error') throw new Error(s.error ?? '영상 분석에 실패했어요.');
      if (s.status === 'done' && s.result) return { ...s.result, photos: s.result.photos ?? [] };
    }
  } finally {
    signal?.removeEventListener('abort', cancel);
    globalThis.removeEventListener?.('pagehide', cancel);
  }
}

/** 상태를 못 받았을 때 다시 물어보는 횟수 (2초 간격) */
const VIDEO_POLL_RETRIES = 5;

function sleep(ms: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException('aborted', 'AbortError'));
    const onAbort = () => {
      clearTimeout(t);
      reject(new DOMException('aborted', 'AbortError'));
    };
    const t = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}
