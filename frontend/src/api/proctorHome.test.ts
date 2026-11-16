import { afterEach, expect, it, vi } from 'vitest';
import { db, resetMockDb } from './mock/db';
import { loadServerProctorHome, preparationSteps, proctorLiveRoom, rowCount } from './proctorHome';
import type { SensorNode } from './types';

afterEach(() => vi.unstubAllGlobals());

const layout = { schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 7.4, depth: 9, height: 2.7, boundary: [], objects: [], seats: [], zones: [] };
function memory(initial: Record<string, string> = {}) {
  const map = new Map(Object.entries(initial));
  return { getItem: (k: string) => map.get(k) ?? null, setItem: (k: string, v: string) => void map.set(k, v), removeItem: (k: string) => void map.delete(k) };
}
function stub(room: Record<string, unknown>, mockSession = false, sensors: unknown[] = []) {
  const urls: string[] = [];
  vi.stubGlobal('sessionStorage', memory({ 'signull.serviceToken': 'token', ...(mockSession ? { 'signull.token': 'mock' } : {}) }));
  vi.stubGlobal('localStorage', memory());
  vi.stubGlobal('fetch', async (url: string) => {
    urls.push(url);
    const data = url.endsWith('/me') ? { role: 'PROCTOR', name: 'test01', examId: '2', examName: '2027학년도 대학수학능력시험', roomIds: ['3'], organizationId: '2' }
      : url.includes('/rooms/') ? room
        : url.includes('/exams/') ? { examId: '2', name: '수능', examDate: '2026-11-19', status: 'PREPARING', periods: [
          { periodId: '8', periodNo: 2, name: '2교시 수학', status: 'PREPARING', scheduledStart: '2026-11-19T01:30:00Z', scheduledEnd: '2026-11-19T03:10:00Z', sessions: [] },
          { periodId: '7', periodNo: 1, name: '1교시 국어', status: 'PREPARING', scheduledStart: '2026-11-18T23:40:00Z', scheduledEnd: '2026-11-19T01:00:00Z', sessions: [] }] }
          : { items: sensors, nextCursor: null };
    return new Response(JSON.stringify({ data }));
  });
  return urls;
}

it('서버 감독관 홈은 배정 고사실·시험·교시를 목업 홈과 같은 모양으로 준다', async () => {
  stub({ roomId: '3', name: 'A실', layoutVersion: 2, confirmed: true, layout });
  const home = await loadServerProctorHome();
  expect(home.exam).toEqual({ examId: '2', name: '2027학년도 대학수학능력시험', examDate: '2026-11-19' });
  expect(home.proctorName).toBe('test01');
  expect(home.room).toMatchObject({ examRoomId: '3', name: 'A실', widthM: 7.4, depthM: 9 });
  expect(home.periods.map((p) => [p.periodNo, p.subject, p.startAt, p.endAt])).toEqual([[1, '국어', '08:40', '10:00'], [2, '수학', '10:30', '12:10']]);
  expect(home.steps.map((s) => [s.key, s.state])).toEqual([['room', 'done'], ['layout', 'done'], ['placement', 'todo'], ['sensors', 'todo']]);
});

it('배치가 아직 없으면 고사실 등록 전으로 둔다', async () => {
  stub({ roomId: '3', name: 'A실', layoutVersion: 0, confirmed: false, layout });
  const home = await loadServerProctorHome();
  expect(home.room).toBeNull();
  // 등록 전에도 배정된 고사실 이름은 홈 제목에 보여 준다
  expect(home.assignedRoomName).toBe('A실');
  expect(home.layout).toBeNull();
  expect(home.steps[0]).toMatchObject({ key: 'room', state: 'todo' });
});

const seatsLayout = { ...layout, seats: [
  { id: 's1', label: 'A1', x: 1, y: 2 }, { id: 's2', label: 'A2', x: 3, y: 2.2 }, { id: 's3', label: 'B1', x: 1, y: 3.5 },
] };

it('좌석 행 번호가 없어도 앞뒤 위치로 행을 센다', () => {
  expect(rowCount([{ posYM: 2 }, { posYM: 2.2 }, { posYM: 3.5 }, { posYM: 3.4 }, { posYM: 5 }])).toBe(3);
  expect(rowCount([])).toBe(0);
});

it('목업 세션이 있으면 서버 배치를 목업에 옮기고, 같은 고사실의 새 배치에는 목업에서 지정한 구역을 이어 붙인다', async () => {
  stub({ roomId: '3', name: 'A실', layoutVersion: 2, confirmed: true, layout: seatsLayout }, true);
  resetMockDb();
  await loadServerProctorHome();
  expect(String(db().room?.examRoomId)).toBe('3');
  expect(db().layout?.seats).toHaveLength(3);
  const zone = { zoneId: 'z1', zoneType: 'collection' as const, label: '수거함', xM: 0, yM: 0, wM: 1, hM: 1 };
  db().layout!.zones.push(zone);
  db().placementSaved = true;
  stub({ roomId: '3', name: 'A실', layoutVersion: 3, confirmed: true, layout: seatsLayout }, true);
  const home = await loadServerProctorHome();
  expect(db().layout?.versionNo).toBe(3);
  expect(db().layout?.zones.map((z) => z.zoneType)).toContain('collection');
  expect(db().placementSaved).toBe(true);
  expect(home.steps[1]).toMatchObject({ key: 'layout', summary: '3석 · 2행' });
});

it('홈의 센서 목록과 연결 상태는 목업이 아니라 고사실에 등록된 서버 센서다', async () => {
  const urls = stub({ roomId: '3', name: 'A실', layoutVersion: 2, confirmed: true, layout }, true, [
    { nodeId: '73', label: 'S1', status: 'ONLINE', roomId: '3', observedAt: null, placement: { x: 0.3, y: 0.3, z: 1.2, enabled: true } },
    { nodeId: '85', label: 'W1', status: 'UNKNOWN', roomId: '3', observedAt: null, placement: { x: 0.3, y: 0.3, z: 1.2, enabled: true } },
    { nodeId: '75', label: 'S3', status: 'UNKNOWN', roomId: '3', observedAt: null, placement: { enabled: false, reason: '영상 등록에서 센서 시트를 못 찾음' } },
  ]);
  resetMockDb();
  const home = await loadServerProctorHome();
  expect(urls.some((u) => u.includes('/sensors?roomId=3'))).toBe(true);
  expect(home.sensors.map((n) => [n.name, n.status, n.serverNodeId])).toEqual([['S1', 'online', '73'], ['W1', 'offline', '85'], ['S3', 'offline', '75']]);
  // 평면도에는 꺼지지 않은 센서만, 목록과 같은 화면 번호로 놓인다
  expect(home.layout?.sensors.map((p) => [p.sensorNodeId, p.anchorNo])).toEqual([[1, 1], [101, 1]]);
});

it('실시간 탐지는 배정 고사실만 연다. 주소의 고사실이 배정이 아니면 요청하지 않고 첫 배정 고사실을 연다', async () => {
  const urls = stub({ roomId: '3', name: 'A실', layoutVersion: 2, confirmed: true, layout });
  const room = await proctorLiveRoom('99');
  expect(room).toMatchObject({ roomId: '3', name: 'A실', rooms: [{ roomId: '3', name: 'A실' }] });
  expect(urls.some((u) => u.includes('/rooms/99'))).toBe(false);
  expect((await proctorLiveRoom('3')).roomId).toBe('3');
});

it('03·04 진행은 목업 세션이 아니라 서버 고사실 센서로 판정한다', () => {
  const node = (id: number, name: string, status: SensorNode['status']) => ({ sensorNodeId: id, name, positionHint: '', macSuffix: '', status, lastRssi: null, lastSeenAt: null });
  const at = (id: number) => ({ sensorNodeId: id, anchorNo: id, posXM: 1, posYM: 1, heightM: 1 });
  const nodes = [node(1, 'B1', 'online'), node(2, 'B2', 'offline'), node(4, 'B4', 'online'), node(5, 'B5', 'online'), node(6, 'B6', 'offline')];
  // 위치가 최소 개수보다 적으면 둘 다 해야 할 일
  expect(preparationSteps(nodes, [at(1), at(2)], true).map((s) => s.state)).toEqual(['todo', 'todo']);
  // 쓸 센서 중 하나가 끊겨 있으면 03 완료·04 경고. 쓰지 않는 B6 은 끊겨 있어도 보지 않는다
  const warn = preparationSteps(nodes, [at(1), at(2), at(4), at(5)], true);
  expect(warn.map((s) => [s.key, s.state])).toEqual([['placement', 'done'], ['sensors', 'warn']]);
  expect(warn[1].summary).toBe('B2 미연결 · 3 / 4 온라인');
  // 쓸 센서가 모두 온라인이면 04 완료
  expect(preparationSteps(nodes, [at(1), at(4), at(5)], true).map((s) => s.state)).toEqual(['done', 'done']);
});
