import { afterEach, expect, it, vi } from 'vitest';
import { roomSensors, saveSensorPlacements, sensorPlacements } from './service';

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

it('찾은 시트는 같은 번호 센서에 위치를 저장하고, 짝이 없는 시트 번호를 돌려준다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  const sent: { url: string; method?: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    sent.push({ url, method: init.method, body: JSON.parse(String(init.body)) });
    return new Response(JSON.stringify({ data: {} }));
  });
  const node = { sensorNodeId: 1, name: 'S1', positionHint: '', macSuffix: '', status: 'offline' as const, lastRssi: null, lastSeenAt: null, serverNodeId: '40' };
  const result = await saveSensorPlacements('3', [
    { sheet: { sensorNodeId: 1, posXM: 0.5, posYM: 8.8, heightM: 0.72 }, node },
    { sheet: { sensorNodeId: 5, posXM: 3, posYM: 4, heightM: 0.72 }, node: null },
  ], 2.7);
  expect(result.missing).toEqual([5]);
  expect(sent).toEqual([{ url: '/api/v1/sensors/40/placement', method: 'PUT', body: { roomId: '3', label: 'S1', placement: { x: 0.5, y: 8.8, z: 0.72, enabled: true } } }]);
});
