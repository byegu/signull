import { afterEach, expect, it, vi } from 'vitest';
import { displayNumbers, roomSensors, saveSensorPlacements, sensorPlacements } from './service';

afterEach(() => vi.unstubAllGlobals());

const sensor = (nodeId: string, label: string, roomId: string | null, placement: Record<string, unknown> | null = null) =>
  ({ nodeId, nodeUid: `uid-${nodeId}`, label, status: 'UNKNOWN', roomId, observedAt: null, placement });

it('서버 센서의 화면 번호는 DB ID가 아니라 라벨의 설치 번호다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  const urls: string[] = [];
  vi.stubGlobal('fetch', async (url: string) => {
    urls.push(url);
    return new Response(JSON.stringify({ data: { items: [
      sensor('41', 'S2', '3', { x: 1, y: 2, z: 0.7, enabled: true }), sensor('40', 'S1', '3'), sensor('77', '창가', '3'),
    ], nextCursor: null } }));
  });
  const { nodes, placements } = await roomSensors('3');
  expect(urls).toEqual(['/api/v1/sensors?roomId=3&limit=100']);
  expect(nodes.map((n) => [n.sensorNodeId, n.name, n.serverNodeId])).toEqual([[2, 'S2', '41'], [1, 'S1', '40'], [1002, '창가', '77']]);
  expect(placements).toEqual([{ sensorNodeId: 2, anchorNo: 2, posXM: 1, posYM: 2, heightM: 0.7 }]);
});

it('사용 안 함·다른 고사실 센서는 평면도에서 뺀다', () => {
  expect(sensorPlacements([sensor('1', 'S1', '3', { x: 1, y: 1, enabled: false }), sensor('2', 'S2', '4', { x: 1, y: 1 })], '3')).toEqual([]);
});

it('찾은 시트는 같은 번호 센서에 벽 안쪽 좌표로 저장하고, 못 찾은 번호 센서는 빼고, 짝 없는 시트 번호를 돌려준다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  const sent: { url: string; method?: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    if (init.method === 'GET') return new Response(JSON.stringify({ data: { items: [
      sensor('40', 'S1', '3', { x: 1, y: 1, z: 1, enabled: true }), sensor('41', 'S2', '3', { x: 2, y: 2, z: 1, enabled: true }),
      sensor('42', 'S3', '3', { x: 3, y: 3, z: 1, enabled: false }), sensor('43', '창가', '3'),
    ], nextCursor: null } }));
    sent.push({ url, method: init.method, body: JSON.parse(String(init.body)) });
    return new Response(JSON.stringify({ data: {} }));
  });
  const room = { widthM: 7, depthM: 9, heightM: 2.7 };
  const result = await saveSensorPlacements('3', [
    { sensorNodeId: 1, posXM: 0, posYM: 9, heightM: 0.72 },
    { sensorNodeId: 5, posXM: 3, posYM: 4, heightM: 0.72 },
  ], room);
  expect(result.missing).toEqual([5]);
  expect(sent).toEqual([
    { url: '/api/v1/sensors/40/placement', method: 'PUT', body: { roomId: '3', label: 'S1', placement: { x: 0.01, y: 8.99, z: 0.72, enabled: true } } },
    // S2는 시트를 못 찾아 기존 위치 그대로 뺀다. 이미 빠진 S3·번호 없는 센서는 건드리지 않는다
    { url: '/api/v1/sensors/41/placement', method: 'PUT', body: { roomId: '3', label: 'S2', placement: { x: 2, y: 2, z: 1, enabled: false, reason: '영상 등록에서 센서 시트를 못 찾음' } } },
  ]);
});

it('시트를 하나도 못 찾았으면 센서를 건드리지 않는다', async () => {
  const fetch = vi.fn();
  vi.stubGlobal('fetch', fetch);
  expect(await saveSensorPlacements('3', [], { widthM: 7, depthM: 9, heightM: 2.7 })).toEqual({ missing: [] });
  expect(fetch).not.toHaveBeenCalled();
});

it('한 시트에 BLE·와이파이 센서(S1·W1)를 함께 두면 둘 다 그 시트 위치로 저장한다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  const sent: string[] = [];
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    if (init.method === 'GET') return new Response(JSON.stringify({ data: { items: [sensor('40', 'S1', '3'), sensor('50', 'W1', '3'), sensor('41', 'S2', '3')], nextCursor: null } }));
    const body = JSON.parse(String(init.body));
    sent.push(`${url.split('/')[4]}:${body.label}:${body.placement.x},${body.placement.y}:${body.placement.enabled}`);
    return new Response(JSON.stringify({ data: {} }));
  });
  await saveSensorPlacements('3', [{ sensorNodeId: 1, posXM: 2, posYM: 3, heightM: 0.72 }], { widthM: 7, depthM: 9, heightM: 2.7 });
  expect(sent).toEqual(['40:S1:2,3:true', '50:W1:2,3:true', '41:S2:3.5,4.5:false']);
});

it('화면 번호는 같은 설치 번호의 두 번째 센서부터 100씩 더해 겹치지 않는다', () => {
  expect(displayNumbers(['S1', 'W1', 'S2', '창가', 'B1'])).toEqual([
    { id: 1, anchor: 1, no: 1 }, { id: 101, anchor: 1, no: 1 }, { id: 2, anchor: 2, no: 2 }, { id: 1003, anchor: 1003, no: null }, { id: 201, anchor: 1, no: 1 },
  ]);
  // 개발 DB 라벨: 받침 S3 의 BLE·와이파이 센서는 같은 받침 번호 (S15P31B104-197)
  expect(displayNumbers(['S3-B', 'S3-W'])).toEqual([{ id: 3, anchor: 3, no: 3 }, { id: 103, anchor: 3, no: 3 }]);
});
