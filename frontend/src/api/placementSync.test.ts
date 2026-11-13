import { afterEach, expect, it, vi } from 'vitest';
import { pollUsedRoomSensors, saveRoomSensorPlacements } from './placementSync';

afterEach(() => vi.unstubAllGlobals());

const sensor = (nodeId: string, label: string, placement: Record<string, unknown> | null = null, status = 'ONLINE') =>
  ({ nodeId, nodeUid: `uid-${nodeId}`, label, status, roomId: '3', observedAt: null, placement });

const items = [
  sensor('40', 'S1', { x: 1, y: 1, z: 1, enabled: true }),
  sensor('41', 'S2', { x: 2, y: 2, z: 1, enabled: true }),
  sensor('42', 'S3', { x: 3, y: 3, z: 1, enabled: false }),
  sensor('43', 'S1', { x: 4, y: 4, z: 1, enabled: true }),
  sensor('44', 'S4'),
];

function stubServer() {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  const sent: { url: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    if (init.method === 'GET') return new Response(JSON.stringify({ data: { items, nextCursor: null } }));
    sent.push({ url, body: JSON.parse(String(init.body)) });
    return new Response(JSON.stringify({ data: {} }));
  });
  return sent;
}

it('센서·구역 지정 저장: 바뀐 센서만 위치·높이로, 화면에서 지운 센서는 사용 안 함으로 서버에 보낸다', async () => {
  const sent = stubServer();
  const room = { width: 7, depth: 9, height: 2.7 };
  await saveRoomSensorPlacements('3', room, [
    { sensorNodeId: 1, anchorNo: 1, posXM: 1, posYM: 1, heightM: 1 }, // 그대로 → 보내지 않음
    { sensorNodeId: 3, anchorNo: 3, posXM: 0, posYM: 9, heightM: 3 }, // 꺼져 있던 센서를 다시 씀, 벽·천장 안쪽으로
    { sensorNodeId: 4, anchorNo: 4, posXM: 2, posYM: 5, heightM: 0.8 }, // 좌표가 없던 센서
  ]);
  expect(sent).toEqual([
    // S2(41)·S1 두 번째(43, 화면 번호 101)는 화면에서 지웠다
    { url: '/api/v1/sensors/41/placement', body: { roomId: '3', label: 'S2', placement: { x: 2, y: 2, z: 1, enabled: false, reason: '센서·구역 지정에서 뺌' } } },
    { url: '/api/v1/sensors/42/placement', body: { roomId: '3', label: 'S3', placement: { x: 0.01, y: 8.99, z: 2.69, enabled: true } } },
    { url: '/api/v1/sensors/43/placement', body: { roomId: '3', label: 'S1', placement: { x: 4, y: 4, z: 1, enabled: false, reason: '센서·구역 지정에서 뺌' } } },
    { url: '/api/v1/sensors/44/placement', body: { roomId: '3', label: 'S4', placement: { x: 2, y: 5, z: 0.8, enabled: true } } },
  ]);
});

it('센서 연결은 사용 안 함 센서를 빼고, 화면 번호는 전체 목록 기준으로 매긴다', async () => {
  stubServer();
  const nodes = await new Promise<{ sensorNodeId: number; name: string }[]>((resolve, reject) => {
    const stop = pollUsedRoomSensors('3', (n) => { stop(); resolve(n); }, reject, 60_000);
  });
  expect(nodes.map((n) => [n.sensorNodeId, n.name])).toEqual([[1, 'S1'], [2, 'S2'], [101, 'S1'], [4, 'S4']]);
});
