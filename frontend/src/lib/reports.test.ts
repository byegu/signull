import { describe, expect, it } from 'vitest';
import type { ReportIncident, ReportRow } from '../api/report';
import { averageUptime, durationText, filterReports, incidentTotals, latestExamName, periodOptions, reportRowTotals, subjectParticle } from './reports';

const row = (reportId: string, periodNo: number, roomName: string, incidentCount: number, examName = '2026 수능'): ReportRow => ({
  reportId,
  examName,
  examDate: '2026-11-13',
  periodNo,
  subject: '',
  roomName,
  incidentCount,
  topKind: null,
});

const rows = [row('1A', 1, '교육장 A', 0), row('2A', 2, '교육장 A', 1), row('1B', 1, '교육장 B', 2), row('2B', 2, '교육장 B', 2), row('x', 1, '교육장 A', 5, '모의고사')];

describe('filterReports', () => {
  it('최신순: 교시 내림차순, 같은 교시는 고사실 순(A → B)', () => {
    expect(filterReports(rows, { examName: '2026 수능', periodNo: null, sort: 'latest' }).map((r) => r.reportId)).toEqual(['2A', '2B', '1A', '1B']);
  });

  it('고사실 번호는 숫자 순으로 비교한다 (제2 < 제10)', () => {
    const rooms = ['제10고사실', '제2고사실', '제1고사실', '제9고사실'].map((name) => row(name, 1, name, 0));
    expect(filterReports(rooms, { examName: null, periodNo: null, sort: 'latest' }).map((r) => r.roomName)).toEqual(['제1고사실', '제2고사실', '제9고사실', '제10고사실']);
  });

  it('고사실 검색은 공백·대소문자를 무시하고, 미처리만 보기는 미처리가 있는 리포트만 남긴다', () => {
    const list = [{ ...row('a', 1, '제 3 고사실', 1), pendingCount: 1 }, { ...row('b', 1, '제13고사실', 1), pendingCount: 0 }, row('c', 1, '교육장 A', 0)];
    const ids = (f: Partial<Parameters<typeof filterReports>[1]>) => filterReports(list, { examName: null, periodNo: null, sort: 'latest', ...f }).map((r) => r.reportId);
    expect(ids({ query: '3고사실' })).toEqual(['a', 'b']);
    expect(ids({ query: '교육장a' })).toEqual(['c']);
    expect(ids({ pendingOnly: true })).toEqual(['a']);
  });

  it('교시 필터', () => {
    expect(filterReports(rows, { examName: null, periodNo: 1, sort: 'latest' }).map((r) => r.reportId)).toEqual(['1A', '1B', 'x']);
  });

  it('사건 많은 순, 같으면 최신순', () => {
    expect(filterReports(rows, { examName: '2026 수능', periodNo: null, sort: 'incidents' }).map((r) => r.reportId)).toEqual(['2B', '1B', '2A', '1A']);
  });

  it('가장 최근 시험 이름', () => {
    expect(latestExamName([{ ...row('a', 1, 'A', 0, '모의고사'), examDate: '2026-09-01' }, row('b', 1, 'A', 0, '2026 수능')])).toBe('2026 수능');
    expect(latestExamName([])).toBeNull();
  });
});

describe('incidentTotals', () => {
  it('처리 결과별로 센다', () => {
    const inc = (result: ReportIncident['result']) => ({ result }) as ReportIncident;
    expect(incidentTotals([inc('found'), inc('false_positive'), inc('pending'), inc('no_issue')])).toEqual({ total: 4, found: 1, falsePositive: 1, pending: 1, sensor: 0 });
  });
  it('센서 이상은 사건·미처리와 따로 센다', () => {
    const inc = (result: ReportIncident['result'], kind: ReportIncident['kind'] = 'suspect') => ({ result, kind }) as ReportIncident;
    expect(incidentTotals([inc('pending'), inc('unrecovered', 'sensor'), inc('no_issue', 'sensor')])).toEqual({ total: 1, found: 0, falsePositive: 0, pending: 1, sensor: 2 });
  });
});

describe('averageUptime', () => {
  it('평균을 소수 첫째 자리로', () => {
    expect(averageUptime([{ pct: 100 }, { pct: 100 }, { pct: 100 }, { pct: 97.4 }])).toBe(99.4);
    expect(averageUptime([])).toBe(0);
  });
});

describe('durationText', () => {
  it('시간과 분', () => {
    expect(durationText('10:30', '12:10')).toBe('1시간 40분');
    expect(durationText('08:40', '09:40')).toBe('1시간');
    expect(durationText('17:05', '17:45')).toBe('40분');
  });
});

describe('subjectParticle', () => {
  it('받침에 따라 이/가', () => {
    expect(subjectParticle('수학')).toBe('이');
    expect(subjectParticle('국어')).toBe('가');
    expect(subjectParticle('한국사·탐구')).toBe('가');
    expect(subjectParticle('영어')).toBe('가');
    expect(subjectParticle('제2외국어')).toBe('가');
  });
});

describe('미처리 정렬과 목록 요약', () => {
  const withPending = [{ ...row('a', 1, '교육장 A', 2), pendingCount: 0 }, { ...row('b', 2, '교육장 B', 3), pendingCount: 2, sensorFaultCount: 1 }, { ...row('c', 2, '교육장 A', 1), pendingCount: 1 }];

  it('미처리 많은 순, 같으면 최신순', () => {
    expect(filterReports(withPending, { examName: null, periodNo: null, sort: 'pending' }).map((r) => r.reportId)).toEqual(['b', 'c', 'a']);
  });

  it('보이는 행의 사건·미처리·센서 이상과 미처리 고사실 수를 센다', () => {
    expect(reportRowTotals(withPending)).toEqual({ reports: 3, incidents: 6, pending: 3, sensorFaults: 1, pendingRooms: 2 });
    expect(reportRowTotals(rows)).toMatchObject({ pending: 0, sensorFaults: 0 });
  });
});

describe('periodOptions', () => {
  it('리포트의 교시 이름을 교시 순으로 쓰고, 리포트가 없으면 기본값', () => {
    const fallback = { 1: '1교시 국어' };
    expect(periodOptions([{ ...row('a', 2, 'A', 0), subject: '수학' }, { ...row('b', 1, 'A', 0), subject: '국어' }], fallback)).toEqual({ 1: '1교시 국어', 2: '2교시 수학' });
    expect(periodOptions([], fallback)).toBe(fallback);
  });
});
