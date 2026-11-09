import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { loadHqOverview, roomView, roomLayoutLabel } from './hq';

const page = (items: unknown[], nextCursor: string | null = null) => ({ items, nextCursor });
const room = (roomId: string, name = roomId) => ({ roomId, name, layoutVersion: 0, confirmed: false });
let routes: Record<string, unknown>;
let requests: string[];
beforeEach(() => {
  requests = [];
  routes = {
    '/exams?limit=100': page([{ examId: '19', name: '시험', examDate: '2026-11-09', status: 'PREPARING' }]),
    '/rooms?limit=100': page([room('9007199254740993'), room('78')]),
    '/sensors?limit=100': page([]),
    '/exams/19': { examId: '19', name: '시험', periods: [{ periodId: '61', periodNo: 2, name: '2교시', status: 'PREPARING', sessions: [{ sessionId: '10', roomId: '78', state: 'PREPARING', dataKind: 'SYNTHETIC' }] }] },
    '/exams/19/operators?limit=100': page([{ operatorId: '99', name: '담당1', role: 'PROCTOR', roomIds: ['78'] }, { operatorId: '100', name: '담당2', role: 'PROCTOR', roomIds: ['78'] }]),
  };
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const path = url.replace('/api/v1', ''); requests.push(path);
    if (!(path in routes)) return new Response(JSON.stringify({ error: { message: '접근 불가' } }), { status: 403 });
    return new Response(JSON.stringify({ data: routes[path], meta: {} }), { status: 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe('본부 실데이터 조회', () => {
  it('RoomModels.Detail의 confirmed로 실제 확정 상태를 표시한다', async () => {
    routes['/rooms/78'] = { ...room('78'), layoutVersion: 2, confirmed: true, layout: {} };
    expect(roomLayoutLabel(await roomView('78'))).toBe('배치 확정');
  });
  it('등록된 고사실이 없는 기관은 빈 목록으로 남는다', async () => {
    routes['/rooms?limit=100'] = page([]);
    expect((await loadHqOverview('', '')).rooms).toEqual([]);
  });
  it('기관 전체 조회는 큰 문자열 ID를 그대로 두고 등록 센서 0을 반환한다', async () => {
    const result = await loadHqOverview('', '');
    expect(result.rooms.map(r => r.roomId)).toEqual(['9007199254740993', '78']);
    expect(result.sensors).toEqual([]);
    expect(result.exam).toBeNull();
  });
  it('모든 페이지를 읽고 시험과 교시의 고사실 ID로 결합한다', async () => {
    routes['/rooms?limit=100'] = page([room('9007199254740993')], 'next/rooms');
    routes['/rooms?limit=100&cursor=next%2Frooms'] = page([room('78')]);
    const result = await loadHqOverview('19', '61');
    expect(result.rooms.map(r => r.roomId)).toEqual(['78']);
    expect(result.operators.map(o => o.name)).toEqual(['담당1', '담당2']);
    expect(requests).toContain('/rooms?limit=100&cursor=next%2Frooms');
  });
  it('선택한 시험이 사라지면 다른 시험으로 조용히 바꾸지 않는다', async () => {
    await expect(loadHqOverview('404', '')).rejects.toThrow('시험');
  });
  it('선택한 교시가 사라지면 전체 고사실로 조용히 확장하지 않는다', async () => {
    await expect(loadHqOverview('19', '404')).rejects.toThrow('교시');
  });
  it('권한 실패를 빈 정상 목록이나 목업으로 대체하지 않는다', async () => {
    delete routes['/rooms?limit=100'];
    await expect(loadHqOverview('', '')).rejects.toMatchObject({ status: 403 });
  });
  it('고사실 상세는 순번이 아니라 요청한 ID로 조회한다', async () => {
    routes['/rooms/78'] = { ...room('78'), layout: {} };
    const detail = await roomView('78');
    expect(detail.roomId).toBe('78');
    expect(requests).toEqual(['/rooms/78']);
  });
  it('서버 커서가 반복되면 무한 조회하지 않는다', async () => {
    routes['/rooms?limit=100'] = page([], 'repeat');
    routes['/rooms?limit=100&cursor=repeat'] = page([], 'repeat');
    await expect(loadHqOverview('', '')).rejects.toThrow('페이지');
  });
});
