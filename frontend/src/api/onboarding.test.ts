import { afterEach, expect, it, vi } from 'vitest';
import { serviceMe, serviceProctorLogin, isServerProctorCode } from './service';
import * as service from './service';

afterEach(() => vi.unstubAllGlobals());
const personal = 'P-' + 'a'.repeat(32);
it('개인 코드를 서버 코드로 분류하고 새 공개 로그인에 보낸다', async () => {
  const sent: { url: string; body: unknown }[] = [];
  vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: vi.fn() });
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    sent.push({ url, body: options.body && JSON.parse(String(options.body)) });
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { subjectId: '21', name: '김감독', role: 'PENDING_PROCTOR', organizationId: '7', roomIds: [], enrollmentStatus: 'PENDING' } : { accessToken: 'token' } }));
  });
  expect(isServerProctorCode(personal)).toBe(true);
  const user = await serviceProctorLogin(' 김감독 ', personal);
  expect(sent[0]).toEqual({ url: '/api/v1/auth/proctor/login', body: { name: '김감독', personalCode: personal } });
  expect(user).toMatchObject({ userId: '21', subjectId: '21', role: 'proctor', enrollmentStatus: 'PENDING' });
});
it('8자리 개인 코드도 같은 공개 로그인에 정규화해 보낸다', async () => {
  const sent: { url: string; body: unknown }[] = [];
  vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: vi.fn() });
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    sent.push({ url, body: options.body && JSON.parse(String(options.body)) });
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { subjectId: '22', name: '김감독', role: 'PROCTOR', organizationId: '7', roomIds: ['1'], enrollmentStatus: 'APPROVED' } : { accessToken: 'token' } }));
  });
  expect(isServerProctorCode('a1b2 – c3d4')).toBe(true);
  await serviceProctorLogin('김감독', 'a1b2 – c3d4');
  expect(sent[0]).toEqual({ url: '/api/v1/auth/proctor/login', body: { name: '김감독', personalCode: 'A1B2C3D4' } });
});
it('동일 기관 사용자도 subjectId와 시험/만료를 보존한다', async () => {
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ data: { subjectId: '9007199254740993', name: '김감독', role: 'PROCTOR', organizationId: '7', roomIds: ['12'], examName: '시험1', enrollmentStatus: 'APPROVED', credentialExpiresAt: '2026-11-16T00:00:00Z' } })));
  expect(await serviceMe()).toMatchObject({ userId: '9007199254740993', examName: '시험1', credentialExpiresAt: '2026-11-16T00:00:00Z' });
});
it('공개 등록은 이름을 정리하고 초대 코드를 요청 본문에만 전송한다', async () => {
  const requests: { url: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    requests.push({ url, body: JSON.parse(String(options.body)) });
    return new Response(JSON.stringify({ data: { personalCode: personal } }));
  });
  expect(service).toHaveProperty('registerProctor');
  await service.registerProctor(' 김감독 ', 'I-' + 'b'.repeat(24));
  expect(requests).toEqual([{ url: '/api/v1/auth/proctor/register', body: { name: '김감독', invitationCode: 'I-' + 'b'.repeat(24) } }]);
});
it('로그인 상태에서 초대가 거부돼도 현재 세션을 유지한다', async () => {
  const removeItem = vi.fn();
  const reload = vi.fn();
  vi.stubGlobal('sessionStorage', { getItem: () => 'existing-session', removeItem });
  vi.stubGlobal('window', { location: { reload } });
  const fetch = vi.fn(async (_url: string, _options: RequestInit) =>
    new Response(JSON.stringify({ error: { message: '유효하지 않은 초대 코드예요' } }), { status: 401 }));
  vi.stubGlobal('fetch', fetch);

  await expect(service.registerProctor('감독관', 'I-' + 'b'.repeat(24)))
    .rejects.toMatchObject({ status: 401, message: '유효하지 않은 초대 코드예요' });
  expect(new Headers(fetch.mock.calls[0][1].headers).has('Authorization')).toBe(false);
  expect(removeItem).not.toHaveBeenCalled();
  expect(reload).not.toHaveBeenCalled();
});
it('승인 요청에 선택된 고사실과 현재 버전을 함께 보낸다', async () => {
  const requests: { url: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    requests.push({ url, body: JSON.parse(String(options.body)) });
    return new Response(JSON.stringify({ data: { status: 'APPROVED' } }));
  });
  expect(service).toHaveProperty('approveProctor');
  await service.approveProctor('12', '31', ['2', '4'], 3);
  expect(requests).toEqual([{ url: '/api/v1/exams/12/registrations/31/approve', body: { roomIds: ['2', '4'], expectedVersion: 3 } }]);
});
it('승인 계정의 고사실을 현재 배정에서 조회하고 목업 없이 배치 수정 버전을 전송한다', async () => {
  const calls: { url: string; method: string; body: unknown }[] = [];
  const raw = { roomId: '81', name: '실제 고사실', layoutVersion: 4, layout: { schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 8, depth: 10, height: 3, boundary: [[0,0],[8,0],[8,10],[0,10]], objects: [], seats: [], zones: [] } };
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    calls.push({ url, method: options.method!, body: options.body && JSON.parse(String(options.body)) });
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { subjectId: '21', name: '김감독', role: 'PROCTOR', enrollmentStatus: 'APPROVED', examName: '실제 시험', organizationId: '7', roomIds: ['81'] } : raw }));
  });
  expect(service).toHaveProperty('loadProctorWorkspace');
  const workspace = await service.loadProctorWorkspace();
  expect(workspace.room?.examRoomId).toBe('81');
  expect(workspace.room?.name).toBe('실제 고사실');
  expect(workspace.exam.name).toBe('실제 시험');
  await service.saveProctorLayout(workspace, { ...workspace.layout!, seats: [{ seatId: 'new', label: '1', posXM: 2, posYM: 3, rowNo: null, colNo: null, rotDeg: 0 }] });
  expect(calls.at(-1)).toMatchObject({ url: '/api/v1/rooms/81/layout', method: 'PUT', body: { expectedVersion: 4, confirmed: false, layout: { seats: [{ id: 'new', label: '1', x: 2, y: 3 }] } } });
});
it('두 번째 배정을 명시해 조회하고 미배정 선택은 다른 방으로 바꾸지 않고 거부한다', async () => {
  const requested: string[] = [];
  vi.stubGlobal('fetch', async (url: string) => {
    requested.push(url);
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { role: 'PROCTOR', enrollmentStatus: 'APPROVED', roomIds: ['81', '82'] } : { roomId: url.split('/').at(-1), name: '실제 고사실', layoutVersion: 1, layout: { width: 8, depth: 10, objects: [], seats: [], zones: [] } } }));
  });
  const workspace = await service.loadProctorWorkspace('82');
  expect(workspace.room?.examRoomId).toBe('82');
  expect(await service.getServerVideoRoomId(undefined, '82')).toBe('82');
  await expect(service.loadProctorWorkspace('83')).rejects.toMatchObject({ status: 403 });
  expect(requested).not.toContain('/api/v1/rooms/83');
});
it('좌석 이름만 바꾸면 원본 책상 크기·회전·ID를 그대로 보존하고 신규 책상 ID 충돌을 피한다', async () => {
  const originalObjects = [{ id: 'desk-old', type: 'DESK', x: 1, y: 1, width: 1.2, depth: 0.8, rotation: 25 }, { id: 'desk-new', type: 'DESK', x: 4, y: 4, width: 0.8, depth: 0.5 }];
  const raw = { roomId: '81', name: '실제 고사실', layoutVersion: 4, layout: { schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 8, depth: 10, height: 3, boundary: [[0,0],[8,0],[8,10],[0,10]], objects: originalObjects, seats: [{ id: 'old', label: '원본', x: 2, y: 2, deskId: 'desk-old' }], zones: [] } };
  let saved: { layout: typeof raw.layout } | undefined;
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    if (options.method === 'PUT') saved = JSON.parse(String(options.body));
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { role: 'PROCTOR', enrollmentStatus: 'APPROVED', roomIds: ['81'] } : raw }));
  });
  const workspace = await service.loadProctorWorkspace();
  const labelOnly = { ...workspace.layout!, seats: workspace.layout!.seats.map(seat => ({ ...seat, label: '새이름' })) };
  await service.saveProctorLayout(workspace, labelOnly);
  expect(saved!.layout.objects).toEqual(originalObjects);
  expect(saved!.layout.seats[0]).toEqual({ id: 'old', label: '새이름', x: 2, y: 2, deskId: 'desk-old' });
  await service.saveProctorLayout(workspace, { ...labelOnly, seats: [...labelOnly.seats, { seatId: 'new', label: '2', posXM: 5, posYM: 6, rowNo: null, colNo: null, rotDeg: 0 }] });
  expect(new Set(saved!.layout.objects.map(o => o.id)).size).toBe(3);
  expect(saved!.layout.objects).toEqual(expect.arrayContaining(originalObjects));
});
it('화면을 연 뒤 선택 고사실 배정이 해제되면 배치를 저장하지 않는다', async () => {
  let assigned = ['81', '82']; const methods: string[] = [];
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    methods.push(options.method!);
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { role: 'PROCTOR', enrollmentStatus: 'APPROVED', roomIds: assigned } : { roomId: url.split('/').at(-1), name: '고사실', layoutVersion: 1, layout: { width: 8, depth: 10, height: 3, objects: [], seats: [], zones: [] } } }));
  });
  const workspace = await service.loadProctorWorkspace('82');
  assigned = ['81'];
  await expect(service.saveProctorLayout(workspace, workspace.layout!)).rejects.toMatchObject({ status: 403 });
  expect(methods).not.toContain('PUT');
});
it.each([
  { secondX: 4.1, accepted: true, description: '동일한 0.1m 이동의 부동소수 오차는 허용한다' },
  { secondX: 4.2, accepted: false, description: '실제로 다른 공유 책상 이동은 거부한다' },
])('$description', async ({ secondX, accepted }) => {
  const raw = { roomId: '81', name: '공유 책상 고사실', layoutVersion: 4, layout: {
    schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 8, depth: 10, height: 3,
    boundary: [[0, 0], [8, 0], [8, 10], [0, 10]],
    objects: [{ id: 'shared', type: 'DESK', x: 1, y: 1, width: 4, depth: 0.8 }],
    seats: [{ id: 'left', label: '1', x: 2, y: 2, deskId: 'shared' }, { id: 'right', label: '2', x: 4, y: 4, deskId: 'shared' }], zones: [],
  } };
  let saved: { layout: typeof raw.layout } | undefined;
  vi.stubGlobal('fetch', async (url: string, options: RequestInit) => {
    if (options.method === 'PUT') saved = JSON.parse(String(options.body));
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? { role: 'PROCTOR', enrollmentStatus: 'APPROVED', roomIds: ['81'] } : raw }));
  });
  const workspace = await service.loadProctorWorkspace();
  const moved = { ...workspace.layout!, seats: workspace.layout!.seats.map((seat, index) => ({ ...seat, posXM: index === 0 ? 2.1 : secondX, posYM: index === 0 ? 2.1 : 4.1 })) };
  const saving = service.saveProctorLayout(workspace, moved);
  if (accepted) {
    await expect(saving).resolves.toBeDefined();
    expect(saved!.layout.objects).toEqual([{ id: 'shared', type: 'DESK', x: 1.1, y: 1.1, width: 4, depth: 0.8 }]);
    expect(saved!.layout.seats.map(seat => [seat.x, seat.y])).toEqual([[2.1, 2.1], [4.1, 4.1]]);
  } else {
    await expect(saving).rejects.toMatchObject({ status: 409 });
    expect(saved).toBeUndefined();
  }
});
