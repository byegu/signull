import type { LayoutRequest, LayoutResult } from './types';

export type * from './types';

/**
 * 사진 배치 분석 서버 주소. 백엔드(/api 프록시)와 따로 떠 있는 Python 서버라 직접 부른다.
 * 다른 주소면 frontend/.env.local 에 VITE_LAYOUT_API=http://…/api
 */
export const LAYOUT_API = import.meta.env.VITE_LAYOUT_API ?? 'http://127.0.0.1:8100/api';

export const SERVER_DOWN = '사진 분석 서버에 연결할 수 없어요. ai/layout-api 서버가 켜져 있는지 확인해 주세요.';

/** 사진과 바닥 기준점을 보내 책상 배치를 받는다. 책상만 찾는다 (의자·교탁 등은 찾지 않음) */
export async function analyzeRoomPhotos(req: LayoutRequest, signal?: AbortSignal): Promise<LayoutResult> {
  const form = new FormData();
  for (const p of req.photos) form.append('photos', p.file, p.file.name);
  form.append(
    'meta',
    JSON.stringify({
      room: req.room,
      desk: req.desk,
      tiled: true,
      objects: false,
      photos: req.photos.map((p) => ({ corners: p.corners, size: p.natural, rect: null, wall_points: p.wallPoints })),
    }),
  );

  let res: Response;
  try {
    res = await fetch(`${LAYOUT_API}/layout`, { method: 'POST', body: form, signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new Error(SERVER_DOWN);
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === 'string' ? body.detail : `사진 분석에 실패했어요 (${res.status})`);
  }
  return (await res.json()) as LayoutResult;
}
