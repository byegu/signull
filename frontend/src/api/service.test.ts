import { afterEach, describe, expect, it, vi } from 'vitest';
import { toScanLayoutInput } from '../lib/photo/toLayout';
import { videoSensors } from '../lib/video/sensors';
import type { LayoutResult, VideoLayoutResult } from './layout';
import result from './mock/fixtures/room103.json';
import { fromRoom04, toRoom04, saveRoomZones, saveServerRoom, isServerProctor, serviceLogin, serviceLogout, serviceMe, serviceProctorLogin } from './service';

afterEach(() => vi.unstubAllGlobals());

it('같은 브라우저에서 본부와 감독관 탭의 로그인 및 로그아웃을 분리한다', async () => {
  const hqTab = new Map<string, string>();
  const proctorTab = new Map<string, string>();
  let tab = hqTab;
  const browserStore = (getMap: () => Map<string, string>) => ({
    getItem: (key: string) => getMap().get(key) ?? null,
    setItem: (key: string, value: string) => { getMap().set(key, value); },
    removeItem: (key: string) => { getMap().delete(key); },
  });
  const shared = new Map<string, string>([['signull.serviceToken', 'legacy-token']]);
  vi.stubGlobal('sessionStorage', browserStore(() => tab));
  vi.stubGlobal('localStorage', browserStore(() => shared));
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    if (url.endsWith('/auth/organization/login')) return Response.json({ data: { accessToken: 'hq-token' } });
    if (url.endsWith('/auth/proctor/login')) return Response.json({ data: { accessToken: 'proctor-token' } });
    const token = new Headers(options.headers).get('Authorization');
    return Response.json({ data: { role: token === 'Bearer hq-token' ? 'ORG' : 'PROCTOR', organizationId: '1', roomIds: [] } });
  });

  await serviceLogin('hq', 'fixture-password');
  tab = proctorTab;
  await serviceProctorLogin('감독관', 'P-' + 'a'.repeat(32));
  tab = hqTab;
  expect((await serviceMe()).role).toBe('hq_admin');
  serviceLogout();
  expect(hqTab.size).toBe(0);
  tab = proctorTab;
  expect((await serviceMe()).role).toBe('proctor');
  expect(shared.get('signull.serviceToken')).toBe('legacy-token');
});

it.each(['ORG', 'PROCTOR'])('%s 계정의 실제 소속기관명을 현재 사용자에 보존한다', async (role) => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'server-token' });
  const fetch = vi.fn(async () => new Response(JSON.stringify({ data: {
    name: role === 'ORG' ? '기관 계정' : '감독관A', role, organizationId: '7',
    organizationName: '실제 소속 기관', roomIds: ['12'],
  } })));
  vi.stubGlobal('fetch', fetch);
  expect(await serviceMe()).toMatchObject({ organizationName: '실제 소속 기관', email: '' });
  expect(fetch).toHaveBeenCalledWith('/api/v1/me', expect.objectContaining({
    headers: expect.objectContaining({ Authorization: 'Bearer server-token' }),
  }));
});

it.each([
  ['개발용 가입 감독관(등록 기록 없음)', 'PROCTOR', undefined, true],
  ['초대로 승인된 감독관', 'PROCTOR', 'APPROVED', true],
  ['승인 대기 감독관', 'PENDING_PROCTOR', 'PENDING', false],
  ['기관 계정', 'ORG', undefined, false],
] as const)('%s의 서버 감독관 여부', async (_, role, status, expected) => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'server-token' });
  vi.stubGlobal('fetch', async () => Response.json({ data: { name: '이름', role, organizationId: '1', roomIds: ['1'], enrollmentStatus: status } }));
  const user = await serviceMe();
  // 서버가 보낸 등록 상태는 바꾸지 않는다 (계정 화면이 그대로 보여 준다)
  expect(user.enrollmentStatus).toBe(status ?? null);
  expect(isServerProctor(user)).toBe(expected);
});

it('배정 조회 중 로그인 토큰이 바뀌면 새 로그인으로 저장 요청을 이어 가지 않는다', async () => {
  let session = 'test-session-A';
  vi.stubGlobal('sessionStorage', { getItem: () => session });
  const methods: string[] = [];
  vi.stubGlobal('fetch', async (_url: string, options: RequestInit) => {
    methods.push(options.method!);
    session = 'test-session-B';
    return new Response(JSON.stringify({ data: { role: 'PROCTOR', roomIds: ['A'], roomId: 'A', layoutVersion: 1 } }));
  });
  const input = toScanLayoutInput(result as unknown as LayoutResult, 'A교실');
  await expect(saveServerRoom(input, 'A')).rejects.toThrow();
  expect(methods).toEqual(['GET']);
});

it('점군 삭제 응답을 기다리는 동안 취소되면 이후 배치 PUT을 보내지 않는다', async () => {
  const ctrl = new AbortController();
  const methods: string[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    methods.push(options.method!);
    if (options.method === 'DELETE') {
      ctrl.abort();
      return new Response(null, { status: 204 });
    }
    const data = url.endsWith('/me') ? { role: 'PROCTOR', roomIds: ['A'] } : { roomId: 'A', layoutVersion: 1 };
    return new Response(JSON.stringify({ data }));
  });
  const input = toScanLayoutInput(result as unknown as LayoutResult, 'A교실');
  await expect(saveServerRoom(input, 'A', ctrl.signal)).rejects.toMatchObject({ name: 'AbortError' });
  expect(methods).toEqual(['GET', 'GET', 'DELETE']);
});

it.each([{ roomIds: ['B'] }, { roomIds: [] }])('영상 결과의 배정 고사실 A가 현재 $roomIds이면 저장하지 않는다', async ({ roomIds }) => {
  const requests: string[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    requests.push(`${options.method} ${url}`);
    const data = url.endsWith('/me') ? { role: 'PROCTOR', roomIds } : { roomId: 'B', layoutVersion: 1, items: [{ roomId: 'B' }] };
    return new Response(JSON.stringify({ data }));
  });
  const input = toScanLayoutInput(result as unknown as LayoutResult, 'A교실');
  await expect(saveServerRoom(input, 'A')).rejects.toThrow();
  expect(requests.every((request) => request.startsWith('GET '))).toBe(true);
});

/** 서버(LayoutValidator)처럼 책상 좌상단·크기·중심 기준 회전으로 네 모서리를 구한다 */
function deskCorners(o: { x: number; y: number; width: number; depth: number; rotation?: number }): [number, number][] {
  const rad = ((o.rotation ?? 0) * Math.PI) / 180;
  const [cx, cy] = [o.x + o.width / 2, o.y + o.depth / 2];
  return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([dx, dy]) => {
    const [ox, oy] = [(dx * o.width) / 2, (dy * o.depth) / 2];
    return [cx + ox * Math.cos(rad) - oy * Math.sin(rad), cy + ox * Math.sin(rad) + oy * Math.cos(rad)];
  });
}
/** 서버 허용 오차(1e-9 m) 그대로: 책상 모서리·좌석이 모두 교실 안 */
function expectInside(room: ReturnType<typeof toRoom04>) {
  for (const o of room.objects) {
    for (const [x, y] of deskCorners(o)) {
      expect(x, o.id).toBeGreaterThanOrEqual(-1e-9);
      expect(x, o.id).toBeLessThanOrEqual(room.width + 1e-9);
      expect(y, o.id).toBeGreaterThanOrEqual(-1e-9);
      expect(y, o.id).toBeLessThanOrEqual(room.depth + 1e-9);
    }
  }
  for (const s of room.seats) {
    expect(s.x).toBeGreaterThanOrEqual(0); expect(s.x).toBeLessThanOrEqual(room.width);
    expect(s.y).toBeGreaterThanOrEqual(0); expect(s.y).toBeLessThanOrEqual(room.depth);
  }
}

describe('ROOM-04 변환: 벽에 붙은 회전 책상', () => {
  const base = { name: '수능 제2고사실', deskWM: 0.85, deskDM: 0.55, deskHM: 0.75, heightM: 2.7, walls: [], zones: [] };
  const seat = (label: string, posXM: number, posYM: number, rotDeg: number) => ({ seatId: label, label, posXM, posYM, rowNo: null, colNo: null, rotDeg });

  it('103_test_9-1 실제 요청: 뒷벽 35.6° 책상(E3)이 mm 반올림으로 벽을 넘지 않는다', () => {
    // 2026-11-11 INVALID_LAYOUT 으로 거절된 요청의 좌석. 고치기 전에는 E3 끝이 9.690005 m 였다
    const seats = [
      seat('A2', 3.36, 2.33, -0.2), seat('A3', 4.45, 2.3, -0.2), seat('B1', 1.33, 4.77, 8), seat('B2', 3.41, 3.29, -4.6),
      seat('B3', 4.4, 4.12, 5.7), seat('B4', 6.05, 4.16, 3.2), seat('B5', 7.25, 3.26, 2.4), seat('C1', 0.8, 5.82, 14.1),
      seat('C3', 4.4, 5.78, -2), seat('C4', 6.15, 5.82, -5), seat('D2', 3.33, 6.83, 1.8), seat('D5', 7.25, 6.93, -1.6),
      seat('E3', 4.01, 9.51, 35.6),
    ];
    expectInside(toRoom04({ ...base, widthM: 8.88, depthM: 9.69, seats }));
  });

  it('0~180° 어느 각도로 네 벽에 밀어 붙여도 책상 모서리가 교실 안', () => {
    for (let deg = 0; deg <= 180; deg += 0.7) {
      const seats = [seat('L', -1, 4, deg), seat('R', 99, 4, deg), seat('F', 4, -1, deg), seat('K', 4, 99, deg)];
      expectInside(toRoom04({ ...base, widthM: 8.8836, depthM: 9.6907, seats }));
    }
  });
});

describe('ROOM-04 변환 (103호 영상 결과)', () => {
  const r = result as unknown as LayoutResult & Pick<VideoLayoutResult, 'sensors'>;
  const input = toScanLayoutInput(r, '103호', videoSensors(r));
  const room = toRoom04(input);

  it('책상은 교실 안, 좌석은 자기 책상을 가리킨다', () => {
    expectInside(room);
    const ids = new Set(room.objects.map((o) => o.id));
    expect(room.seats.every((s) => ids.has(s.deskId!))).toBe(true);
  });

  it('구역은 방 안 사각형 다각형이 되고, 두께 없는 문은 안쪽으로 두께를 준 뒤 종류·높이를 되살린다', () => {
    const zoned = toRoom04({
      ...input,
      zones: [
        { zoneId: 'door-1', zoneType: 'door', label: null, xM: 0, yM: 2, wM: 0, hM: 0.9, zM: 0, heightM: 2.1 },
        { zoneId: 'cab-1', zoneType: 'obstacle', label: '사물함', xM: 7, yM: 8.5, wM: 1, hM: 1 },
      ],
    });
    expect(zoned.zones.map((z) => [z.type, z.label, z.polygon])).toEqual([
      ['DOOR', '문', [[0, 2], [0.05, 2], [0.05, 2.9], [0, 2.9]]],
      ['OBSTACLE', '사물함', [[7, 8.5], [7.41, 8.5], [7.41, 9.04], [7, 9.04]]],
    ]);
    const [door] = fromRoom04(zoned, 1, []).zones;
    expect(door).toMatchObject({ zoneId: 'door-1', zoneType: 'door', xM: 0, yM: 2, wM: 0.05, hM: 0.9, zM: 0, heightM: 2.1 });
  });

  it('다시 화면 배치로 풀면 좌석 위치는 같고 책상은 모두 앞을 본다', () => {
    expect(input.seats.some((s) => s.rotDeg !== 0)).toBe(true);
    const back = fromRoom04(room, 1, []);
    expect(back.seats.map((s) => [s.label, s.posXM, s.posYM, s.rotDeg])).toEqual(input.seats.map((s) => [s.label, s.posXM, s.posYM, 0]));
  });
});

it('03 에서 옮긴 구역만 서버 배치에 사각형으로 저장하고, 나머지 구역·버전·확인 여부는 그대로 보낸다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token' });
  const bodies: { url: string; body: { expectedVersion: number; confirmed: boolean; layout: { zones: unknown[] } } }[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    bodies.push({ url, body: JSON.parse(String(options.body)) });
    return Response.json({ data: { roomId: '3', layoutVersion: 5, confirmed: true } });
  });
  const lectern = { id: 'z-lectern', type: 'LECTERN', label: '교탁', polygon: [[1, 0.5], [2, 0.5], [2, 1], [1, 1]] as [number, number][], zoneType: 'lectern' as const };
  const door = { id: 'z-door', type: 'DOOR', label: '문', polygon: [[0, 3], [0.05, 3], [0.05, 4], [0, 4]] as [number, number][] };
  const room = { roomId: '3', name: 'A실', layoutVersion: 4, confirmed: true,
    layout: { schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 7, depth: 9, height: 2.7, boundary: [], objects: [], seats: [], zones: [lectern, door] } };
  const zones = fromRoom04(room.layout as never, 4, []).zones;

  // 아무것도 안 옮겼으면 요청하지 않는다
  expect(await saveRoomZones(room as never, zones)).toBeNull();
  expect(bodies).toHaveLength(0);

  await saveRoomZones(room as never, zones.map((z) => (z.zoneId === 'z-lectern' ? { ...z, xM: 3, yM: 2 } : z)));
  expect(bodies).toHaveLength(1);
  expect(bodies[0].url).toBe('/api/v1/rooms/3/layout');
  expect(bodies[0].body.expectedVersion).toBe(4);
  expect(bodies[0].body.confirmed).toBe(true);
  expect(bodies[0].body.layout.zones).toEqual([
    { ...lectern, polygon: [[3, 2], [4, 2], [4, 2.5], [3, 2.5]] },
    door,
  ]);
});
