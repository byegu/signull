import { describe, expect, it } from 'vitest';
import { examRequest } from './examForm';

const draft = { name: ' 2026 모의고사 ', date: '2026-11-19', periods: [{ name: '1교시', start: '08:40', end: '10:00' }, { name: ' 2교시 ', start: '10:30', end: '12:10' }] };

describe('시험 만들기 입력 (S15P31B104-234)', () => {
  it('교시 번호를 순서대로 매기고 한국 시간을 UTC 로 바꾼다', () => {
    expect(examRequest(draft)).toEqual({ request: { name: '2026 모의고사', examDate: '2026-11-19', periods: [
      { periodNo: 1, name: '1교시', scheduledStart: '2026-11-18T23:40:00.000Z', scheduledEnd: '2026-11-19T01:00:00.000Z' },
      { periodNo: 2, name: '2교시', scheduledStart: '2026-11-19T01:30:00.000Z', scheduledEnd: '2026-11-19T03:10:00.000Z' },
    ] } });
  });

  it('서버가 거절할 입력은 보내기 전에 문구로 알려 준다', () => {
    expect(examRequest({ ...draft, name: '  ' })).toEqual({ error: '시험 이름을 입력해 주세요.' });
    expect(examRequest({ ...draft, date: '' })).toEqual({ error: '시험 날짜를 선택해 주세요.' });
    expect(examRequest({ ...draft, periods: [] })).toEqual({ error: '교시를 하나 이상 추가해 주세요.' });
    expect(examRequest({ ...draft, periods: [{ name: '1교시', start: '10:00', end: '10:00' }] })).toEqual({ error: '1번째 교시 종료 시각이 시작 시각보다 늦어야 해요.' });
    expect(examRequest({ ...draft, periods: [draft.periods[0], { name: '', start: '11:00', end: '12:00' }] })).toEqual({ error: '2번째 교시 이름을 입력해 주세요.' });
  });
});
