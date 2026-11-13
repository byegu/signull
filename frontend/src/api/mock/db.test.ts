import { afterEach, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

function stubStorage(saved: Record<string, string>) {
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => saved[k] ?? null,
    setItem: (k: string, v: string) => { saved[k] = v; },
    removeItem: (k: string) => { delete saved[k]; },
  });
}

it('처음 목업 데이터는 센서 6개 (S1~S6)', async () => {
  stubStorage({});
  const { db } = await import('./db');
  expect(db().sensors.map((s) => s.name)).toEqual(['S1', 'S2', 'S3', 'S4', 'S5', 'S6']);
});

it('센서 4개일 때 저장된 목업 데이터에도 S5·S6 을 채우고 기존 센서 상태는 그대로 둔다', async () => {
  stubStorage({});
  const { db: fresh } = await import('./db');
  const old = structuredClone(fresh());
  old.sensors = old.sensors.slice(0, 4);
  old.sensors[0].status = 'offline';
  vi.resetModules();
  stubStorage({ 'signull.mock.v2': JSON.stringify(old) });
  const { db } = await import('./db');
  const sensors = db().sensors;
  expect(sensors.map((s) => s.sensorNodeId)).toEqual([1, 2, 3, 4, 5, 6]);
  expect(sensors[0].status).toBe('offline');
});
