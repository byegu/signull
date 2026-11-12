import { afterEach, expect, it, vi } from 'vitest';
import { placementHint } from '../pages/setup/SensorConnectPage';
import { pollRoomSensors, sensorStatus } from './service';
import type { RoomLayout, SensorNode } from './types';

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it('서버 센서 상태: ONLINE 만 연결, DELAYED 는 지연, 보고 전·OFFLINE 은 확인 필요', () => {
  expect(['ONLINE', 'DELAYED', 'OFFLINE', 'UNKNOWN', ''].map(sensorStatus)).toEqual(['online', 'delayed', 'offline', 'offline', 'offline']);
});

it('고사실 센서를 주기적으로 다시 읽고 수집기 상태·장치 UID·마지막 수신 시각을 넘긴다', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  const statuses = ['UNKNOWN', 'ONLINE'];
  let calls = 0;
  vi.stubGlobal('fetch', async () => {
    const status = statuses[Math.min(calls++, statuses.length - 1)];
    return new Response(JSON.stringify({ data: { items: [
      { nodeId: '13', nodeUid: 'OBS-B01', label: 'S1', status, roomId: '3', observedAt: '2026-11-12T03:00:00.000Z', placement: null },
    ], nextCursor: null } }));
  });
  const seen: SensorNode[][] = [];
  const stop = pollRoomSensors('3', (nodes) => seen.push(nodes), (err) => { throw err; }, 1000);
  await vi.advanceTimersByTimeAsync(0);
  expect(seen.at(-1)?.[0]).toMatchObject({ sensorNodeId: 1, name: 'S1', status: 'offline', nodeUid: 'OBS-B01', lastSeenAt: '2026-11-12T03:00:00.000Z' });
  await vi.advanceTimersByTimeAsync(1000);
  expect(seen.at(-1)?.[0].status).toBe('online');
  stop();
  const after = calls;
  await vi.advanceTimersByTimeAsync(5000);
  expect(calls).toBe(after);
});

it('조회 실패는 오류로 알리고 계속 다시 읽는다', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  let calls = 0;
  vi.stubGlobal('fetch', async () => {
    calls++;
    return new Response(JSON.stringify({ error: { message: '잠시 후 다시' } }), { status: 503 });
  });
  const errors: unknown[] = [];
  const stop = pollRoomSensors('3', () => {}, (err) => errors.push(err), 1000);
  await vi.advanceTimersByTimeAsync(1000);
  stop();
  expect(errors.length).toBeGreaterThanOrEqual(1);
  expect(calls).toBe(2);
});

it('위치 안내는 저장된 설치 좌표로만 만든다 (원점 앞-왼쪽)', () => {
  const room = { widthM: 8, depthM: 10 };
  const layout = { sensors: [
    { sensorNodeId: 1, anchorNo: 1, posXM: 0.2, posYM: 0.2 },
    { sensorNodeId: 4, anchorNo: 4, posXM: 7.8, posYM: 9.8 },
  ] } as unknown as RoomLayout;
  expect(placementHint(layout, room, 1)).toBe('앞 왼쪽');
  expect(placementHint(layout, room, 4)).toBe('뒤 오른쪽');
  expect(placementHint(layout, room, 2)).toBe('설치 위치 미입력');
  expect(placementHint(null, room, 1)).toBe('설치 위치 미입력');
});
