import { describe, expect, it } from 'vitest';
import { canRecord, locationText, periodPills, type HqIncident } from './hqModel';

describe('본부 사건 표시 규칙', () => {
  it('교시 바는 기준선을 빼고 쉬는 시간을 시각 순서대로 끼운다', () => {
    const periods = [
      { periodId: 10, periodNo: 0, subject: '기준선', startAt: '08:00', endAt: null },
      { periodId: 11, periodNo: 1, subject: '국어', startAt: '08:40', endAt: '10:00' },
      { periodId: 12, periodNo: 2, subject: '수학', startAt: '10:30', endAt: '12:10' },
      { periodId: 13, periodNo: 3, subject: '영어', startAt: '13:10', endAt: '14:20' },
    ];
    const pills = periodPills(periods, 2, [{ label: '점심', startAt: '12:10' }]);
    expect(pills.map((pill) => pill.label)).toEqual(['1교시 국어', '2교시 수학', '점심', '3교시 영어']);
    expect(pills.map((pill) => (pill.kind === 'period' ? pill.state : 'break'))).toEqual(['done', 'active', 'break', 'upcoming']);
  });

  it('결과는 전달 뒤·판단 보류·수정 중에만, 교시 종료 뒤에는 남은 사건 모두 기록할 수 있다', () => {
    const at = (status: HqIncident['status']) => ({ status }) as HqIncident;
    expect(canRecord(at('new'))).toBe(false);
    expect(canRecord(at('waiting'))).toBe(true);
    expect(canRecord(at('new'), true)).toBe(true);
    expect(canRecord(at('closed'), true)).toBe(false);
  });

  it('위치가 없으면 위치 추정 전으로 쓴다', () => {
    expect(locationText({ seatLabel: 'C3' })).toBe('C3번 좌석 주변 추정');
    expect(locationText({ seatLabel: '' })).toBe('위치 추정 전');
  });
});
