import { describe, expect, it } from 'vitest';
import { locationText, periodPills, signalSummary } from './hqModel';

describe('본부 사건 표시 규칙', () => {
  it('교시 바는 쉬는 시간을 시각 순서대로 끼운다', () => {
    const periods = [
      { periodId: 11, periodNo: 1, subject: '국어', startAt: '08:40', endAt: '10:00' },
      { periodId: 12, periodNo: 2, subject: '수학', startAt: '10:30', endAt: '12:10' },
      { periodId: 13, periodNo: 3, subject: '영어', startAt: '13:10', endAt: '14:20' },
    ];
    const pills = periodPills(periods, 2, [{ label: '점심', startAt: '12:10' }]);
    expect(pills.map((pill) => pill.label)).toEqual(['1교시 국어', '2교시 수학', '점심', '3교시 영어']);
    expect(pills.map((pill) => (pill.kind === 'period' ? pill.state : 'break'))).toEqual(['done', 'active', 'break', 'upcoming']);
  });

  it('위치가 없으면 위치 추정 전으로 쓴다', () => {
    expect(locationText({ seatLabel: 'C3' })).toBe('C3번 좌석 주변 추정');
    expect(locationText({ seatLabel: '' })).toBe('위치 추정 전');
  });

  it('위치를 따로 보여 주는 곳에서는 사건 제목의 위치 앞부분을 뺀다', () => {
    expect(signalSummary({ seatLabel: 'A1', title: 'A1번 좌석 주변에서 미등록 무선 신호' })).toBe('미등록 무선 신호');
    expect(signalSummary({ seatLabel: 'A1', title: '복도 쪽 강한 신호' })).toBe('복도 쪽 강한 신호');
    expect(signalSummary({ seatLabel: 'A1', title: 'A1번 좌석 주변에서 미등록 무선 신호', alertLabel: 'AI 글래스 추정' })).toBe('AI 글래스 추정');
  });
});
