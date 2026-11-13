import { afterEach, describe, expect, it, vi } from 'vitest';
import { analyzeRoomVideo } from './index';
import type { VideoLayoutRequest } from './types';

const req = { frames: [], keyframes: [], room: { w: null, d: null, h: 2.7 }, desk: null, template: null } as unknown as VideoLayoutRequest;
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('analyzeRoomVideo', () => {
  it('업로드 응답을 기다리다 취소해도 늦게 받은 서버 작업을 취소한다', async () => {
    let uploaded!: (response: Response) => void;
    const fetch = vi.fn().mockImplementationOnce(() => new Promise<Response>((resolve) => { uploaded = resolve; }))
      .mockResolvedValue(json({ ok: true }));
    vi.stubGlobal('fetch', fetch);
    const ctrl = new AbortController();
    const settled = analyzeRoomVideo(req, { signal: ctrl.signal }).catch((e: unknown) => e);
    ctrl.abort();
    uploaded(json({ job: 'late' }));
    expect(await settled).toMatchObject({ name: 'AbortError' });
    expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/video/late/cancel'), { method: 'POST', keepalive: true });
  });
  it('상태를 한 번 못 받아도 다시 물어 결과를 받는다', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn()
      .mockResolvedValueOnce(json({ job: 'j1' }))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(json({ status: 'done', step: '완료', progress: 1, result: { seats: [] }, error: null }));
    vi.stubGlobal('fetch', fetch);
    const run = analyzeRoomVideo(req);
    await vi.advanceTimersByTimeAsync(5000);
    await expect(run).resolves.toMatchObject({ seats: [], photos: [] });
  });

  it('그만두면 서버 작업도 취소한다', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn().mockResolvedValueOnce(json({ job: 'j2' })).mockResolvedValue(json({ ok: true }));
    vi.stubGlobal('fetch', fetch);
    const ctrl = new AbortController();
    const run = analyzeRoomVideo(req, { signal: ctrl.signal });
    const settled = run.catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(10);
    ctrl.abort();
    expect(await settled).toMatchObject({ name: 'AbortError' });
    expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/video/j2/cancel'), { method: 'POST', keepalive: true });
  });

  it('페이지를 닫아도 서버 작업을 취소한다', async () => {
    vi.useFakeTimers();
    const fetch = vi.fn()
      .mockResolvedValueOnce(json({ job: 'j3' }))
      .mockResolvedValue(json({ status: 'running', step: '책상 추적 중', progress: 0.5, result: null, error: null }));
    vi.stubGlobal('fetch', fetch);
    const page = new EventTarget();
    vi.stubGlobal('addEventListener', page.addEventListener.bind(page));
    vi.stubGlobal('removeEventListener', page.removeEventListener.bind(page));
    void analyzeRoomVideo(req).catch(() => undefined);
    await vi.advanceTimersByTimeAsync(10);
    page.dispatchEvent(new Event('pagehide'));
    expect(fetch).toHaveBeenCalledWith(expect.stringContaining('/video/j3/cancel'), { method: 'POST', keepalive: true });
  });
});
