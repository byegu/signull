import { afterEach, expect, it, vi } from 'vitest';
import { preparationClosed } from './proctorHome';

afterEach(() => vi.unstubAllGlobals());

/** /me 와 시험 상세에 정해 둔 응답을 돌려주고 요청 경로를 모은다 */
function stub(me: object, exam?: object) {
  const urls: string[] = [];
  vi.stubGlobal('fetch', async (url: string) => {
    urls.push(url);
    return new Response(JSON.stringify({ data: url.endsWith('/me') ? me : exam }));
  });
  return urls;
}
const proctor = { role: 'PROCTOR', examId: '2', roomIds: ['21'] };
const period = (periodNo: number, name: string, inProgress: boolean) => ({ periodId: String(periodNo), periodNo, name, status: 'PREPARING', inProgress, sessions: [] });

it('준비 쓰기가 열려 있으면 시험 상세를 읽지 않고 막지 않는다', async () => {
  const urls = stub({ ...proctor, permissions: ['ROOM_READ', 'PREPARATION_WRITE'] });
  expect(await preparationClosed()).toBeNull();
  expect(urls).toEqual(['/api/v1/me']);
});

it('준비 쓰기가 빠지면 교시 상태가 PREPARING 이어도 세션이 진행 중인 교시를 알려 준다', async () => {
  stub({ ...proctor, permissions: ['EXAM_READ', 'ROOM_READ'] },
    { status: 'PREPARING', periods: [period(5, '5교시 제2외국어', true), period(1, '1교시 국어', false), period(3, '3교시 영어', true)] });
  expect(await preparationClosed()).toEqual({ examId: '2', ended: false, running: ['3교시 영어', '5교시 제2외국어'] });
});

it('끝난 시험은 진행 중인 교시 없이 끝났다고 알린다', async () => {
  stub({ ...proctor, permissions: ['EXAM_READ'] }, { status: 'ENDED', periods: [period(1, '1교시 국어', false)] });
  expect(await preparationClosed()).toEqual({ examId: '2', ended: true, running: [] });
});

it('permissions 가 없는 구버전 서버는 막지 않는다', async () => {
  stub(proctor);
  expect(await preparationClosed()).toBeNull();
});
