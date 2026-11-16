import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

function memory(initial: Record<string, string> = {}) {
  const map = new Map(Object.entries(initial));
  return { getItem: (k: string) => map.get(k) ?? null, setItem: (k: string, v: string) => void map.set(k, v), removeItem: (k: string) => void map.delete(k) };
}

it('VITE_USE_MOCK=false 면 api 는 서버 구현이고, 예전 목업 토큰이 남아 있어도 홈을 서버에서 한 번만 읽는다', async () => {
  vi.stubEnv('VITE_USE_MOCK', 'false');
  // 목업을 켜고 쓰던 브라우저에 남은 목업 토큰(signull.token)
  vi.stubGlobal('sessionStorage', memory({ 'signull.serviceToken': 'token', 'signull.token': 'old-mock' }));
  vi.stubGlobal('localStorage', memory());
  const layout = { schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 7, depth: 9, height: 2.7, boundary: [], objects: [], seats: [], zones: [] };
  const urls: string[] = [];
  vi.stubGlobal('fetch', async (url: string) => {
    urls.push(url);
    // 홈이 자기 자신을 다시 부르면 끝없이 돌므로 멈춰서 실패하게 한다
    if (urls.length > 50) throw new Error('홈을 반복해서 읽음');
    const data = url.endsWith('/me') ? { role: 'PROCTOR', name: 'test01', examId: null, roomIds: ['3'], organizationId: '2' }
      : url.includes('/rooms/') ? { roomId: '3', name: 'A실', layoutVersion: 1, confirmed: false, layout }
        : { items: [], nextCursor: null };
    return new Response(JSON.stringify({ data }));
  });

  const { api } = await import('.');
  const { serverApi } = await import('./server');
  expect(api).toBe(serverApi);

  const home = await api.getHome();
  expect(home.room).toMatchObject({ examRoomId: '3', name: 'A실' });
  expect(home.steps.map((s) => s.state)).toEqual(['done', 'todo', 'todo', 'todo', 'todo']);
  expect(urls.filter((u) => u.endsWith('/me'))).toHaveLength(1);

  // 서버에 대응 API가 없는 기능은 501
  await expect(api.getBaseline()).rejects.toMatchObject({ status: 501 });
});
