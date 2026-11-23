import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import type { HqIncident, HqRoom } from './hqModel';
import { HqLivePage } from './HqLivePage';

const rooms: HqRoom[] = [
  { roomId: 'A', label: '제1고사실', extension: null, proctorName: '감독관1', sensorCount: 4 },
  { roomId: 'B', label: '제2고사실', extension: null, proctorName: '감독관2', sensorCount: 4 },
];
const incident = (incidentId: string, roomId: string, status: HqIncident['status'], sessionId?: string): HqIncident => ({
  incidentId, sessionId, roomId, status, kind: 'high', title: '미등록 무선 신호', detectedAt: '10:00:00', seatLabel: 'A1',
  candidates: [], signal: null, message: '전달 문구', steps: [],
});

let incidents: HqIncident[] = [];
let resettable = false;
let periodSessions: { sessionId: string; roomId: string }[] = [];
vi.mock('./hqView', () => ({
  useHqView: () => ({
    incidents, rooms, ended: false, error: null, loading: false, exams: [], examLabel: '시험', pills: [],
    periodSessions, activeLabel: '1교시', activeTime: '', periodStartsAt: null, live: true, startable: false, resettable, examId: '19',
    summaryLink: '/hq/summary/1', refresh: () => {}, selectExam: () => {}, deliver: async () => {}, redeliver: async () => {},
    loadPlan: () => new Promise(() => {}),
    room: (id: string) => rooms.find((r) => r.roomId === id)!,
  }),
}));

const render = (url: string) => renderToStaticMarkup(<MemoryRouter initialEntries={[url]}><HqLivePage /></MemoryRouter>);

describe('본부 실시간 탐지 화면 구성 (S15P31B104-225)', () => {
  it('메뉴로 들어왔는데 남은 사건이 없으면 아무 고사실이나 열지 않고 안내한다', () => {
    incidents = [incident('1', 'A', 'closed')];
    const html = render('/hq/live');
    expect(html).toContain('지금 확인할 사건이 없어요');
    expect(html).not.toContain('추정 위치');
  });

  it('고사실을 골라 들어오면 사건이 없어도 그 고사실을 보여 준다', () => {
    incidents = [];
    const html = render('/hq/live?room=B');
    expect(html).toContain('확인할 사건이 없어요');
    expect(html).toContain('감독관2');
  });

  it('남은 사건을 위에, 끝난 사건은 접어 두고, 다른 고사실의 다음 미처리 사건으로 가는 버튼을 둔다', () => {
    incidents = [incident('1', 'A', 'waiting'), incident('2', 'A', 'closed'), incident('3', 'B', 'new')];
    const html = render('/hq/live?room=A&incident=1');
    expect(html).toContain('미처리 1건');
    expect(html).toContain('처리 끝난 사건 1건');
    expect(html.indexOf('#1')).toBeLessThan(html.indexOf('처리 끝난 사건'));
    expect(html).toContain('다음 미처리 사건');
    expect(html).toContain('href="/hq/live?room=B&amp;incident=3"');
  });

  it('남은 미처리가 지금 사건뿐이면 다음 버튼을 두지 않는다', () => {
    incidents = [incident('1', 'A', 'new')];
    expect(render('/hq/live?room=A')).not.toContain('다음 미처리 사건');
  });

  it('시작했거나 끝난 교시가 있을 때만 개발 서버용 되돌리기 버튼을 둔다 (S15P31B104-218)', () => {
    incidents = [];
    resettable = false;
    expect(render('/hq/live')).not.toContain('시험 시작 전으로 되돌리기');
    resettable = true;
    expect(render('/hq/live')).toContain('시험 시작 전으로 되돌리기');
    resettable = false;
  });

  it('개발 서버용 신호 지우기 버튼은 보이는 사건의 세션을 쓴다 (S15P31B104-218)', () => {
    // 지금 교시 세션이 있어도 보이는 사건이 없으면 지울 것이 없다
    incidents = [];
    periodSessions = [{ sessionId: '34', roomId: 'A' }];
    expect(render('/hq/live?room=A')).not.toContain('이 고사실 신호 다 지우기');
    // 끝난 교시(지금 교시 세션 34가 아닌 22) 사건만 남아도 버튼을 둔다
    incidents = [incident('1', 'A', 'closed', '22')];
    expect(render('/hq/live?room=A')).toContain('이 고사실 신호 다 지우기');
    // 다른 고사실(B)의 사건은 A 화면에서 세지 않는다
    incidents = [incident('2', 'B', 'closed', '88')];
    expect(render('/hq/live?room=A')).not.toContain('이 고사실 신호 다 지우기');
    periodSessions = [];
  });
});
