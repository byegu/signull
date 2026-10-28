import { describe, expect, it } from 'vitest';
import { INITIAL_HQ_STATE, addHighAlert, endExam, markDelivered, markRedelivered, periodPills, recordResult, reviseResult } from './hqMock';

describe('본부 사건 목업 처리', () => {
  it('전달 전에는 결과를 기록하지 못하고, 전달 후에는 사건을 종결할 수 있다', () => {
    const initial = structuredClone(INITIAL_HQ_STATE);
    const beforeDelivery = recordResult(initial, '001', 'found', '기기 확인', 1_000);
    expect(beforeDelivery.incidents[0].status).toBe('new');
    const waiting = markDelivered(beforeDelivery, '001', 2_000);
    expect(waiting.incidents[0]).toMatchObject({ status: 'waiting', deliveredAtMs: 2_000 });
    const closed = recordResult(waiting, '001', 'false_positive', '  확인 완료  ', 3_000);
    expect(closed.incidents[0]).toMatchObject({ status: 'closed', result: 'false_positive', memo: '확인 완료' });
    expect(closed.incidents[0].closedAt).toBeDefined();
    expect(closed.incidents[0].steps.map((step) => [step.title, step.detail])).toEqual([
      ['복도감독관 전달', ''],
      ['결과 기록', '기기 없음 · 오탐 · 확인 완료'],
    ]);
  });

  it('판단 보류는 미처리로 남으며 나중에 종결할 수 있다', () => {
    const waiting = markDelivered(structuredClone(INITIAL_HQ_STATE), '001', 2_000);
    const deferred = recordResult(waiting, '001', 'hold', '재확인 필요', 3_000);
    expect(deferred.incidents[0].status).toBe('deferred');
    expect(deferred.incidents[0].closedAt).toBeUndefined();
    expect(recordResult(deferred, '001', 'found', '확인', 4_000).incidents[0].status).toBe('closed');
  });

  it('시험이 종료되면 전달·재전달·종결 결과 수정은 할 수 없다', () => {
    const ended = { ...structuredClone(INITIAL_HQ_STATE), ended: true };
    expect(markDelivered(ended, '001')).toEqual(ended);
    const waiting = markDelivered(structuredClone(INITIAL_HQ_STATE), '001', 2_000);
    const endedWaiting = endExam(waiting);
    expect(markRedelivered(endedWaiting, '001', 3_000)).toEqual(endedWaiting);
    const endedClosed = endExam(recordResult(waiting, '001', 'found', '', 3_000));
    expect(reviseResult(endedClosed, '001', 4_000)).toEqual(endedClosed);
    expect(recordResult(endedClosed, '001', 'false_positive', '', 5_000)).toEqual(endedClosed);
  });

  it('종료 후에도 남은 사건은 전달 없이 결과를 기록해 처리 대기를 없앨 수 있다', () => {
    const ended = endExam(structuredClone(INITIAL_HQ_STATE));
    const closed = recordResult(ended, '001', 'false_positive', '종료 후 확인', 5_000);
    expect(closed.incidents[0]).toMatchObject({ status: 'closed', result: 'false_positive' });
    expect(closed.incidents[0].steps.at(-1)).toMatchObject({ title: '종료 후 결과 기록', detail: '기기 없음 · 오탐 · 종료 후 확인' });
    const deferred = endExam(recordResult(markDelivered(structuredClone(INITIAL_HQ_STATE), '001', 2_000), '001', 'hold', '', 3_000));
    expect(recordResult(deferred, '001', 'found', '', 6_000).incidents[0].status).toBe('closed');
  });

  it('대기 중에 재전달하면 대기 시간을 새로 계산한다', () => {
    const initial = structuredClone(INITIAL_HQ_STATE);
    expect(markRedelivered(initial, '001', 3_000).incidents[0].status).toBe('new');
    const waiting = markDelivered(initial, '001', 2_000);
    expect(markRedelivered(waiting, '001', 3_000).incidents[0].deliveredAtMs).toBe(3_000);
  });

  it('높은 등급 예시 사건은 진행 중에 하나만 추가되고 종료 후에는 추가되지 않는다', () => {
    const initial = structuredClone(INITIAL_HQ_STATE);
    const alerted = addHighAlert(initial, 1234);
    expect(alerted.incidents[0]).toMatchObject({ incidentId: 'ai-1234', kind: 'high', status: 'new' });
    expect(addHighAlert(alerted, 2000)).toEqual(alerted);
    const ended = { ...initial, ended: true };
    expect(addHighAlert(ended, 3000)).toEqual(ended);
  });

  it('종결된 결과는 시험 중에만 수정 단계로 되돌릴 수 있다', () => {
    const waiting = markDelivered(structuredClone(INITIAL_HQ_STATE), '001', 2_000);
    const closed = recordResult(waiting, '001', 'found', '확인', 3_000);
    const revising = reviseResult(closed, '001', 4_000);
    expect(revising.incidents[0]).toMatchObject({ status: 'revising', deliveredAtMs: 2_000 });
    expect(revising.incidents[0].result).toBeUndefined();
    expect(revising.incidents[0].steps.at(-1)?.title).toBe('결과 수정 시작');
    expect(reviseResult({ ...closed, ended: true }, '001')).toEqual({ ...closed, ended: true });
  });

  it('결과 수정 중에는 재전달 대기로 돌아가지 않고 결과만 다시 기록한다', () => {
    const waiting = markDelivered(structuredClone(INITIAL_HQ_STATE), '001', 2_000);
    const revising = reviseResult(recordResult(waiting, '001', 'found', '확인', 3_000), '001', 600_000);
    expect(markRedelivered(revising, '001', 601_000)).toEqual(revising);
    const closed = recordResult(revising, '001', 'false_positive', '오기입 정정', 602_000);
    expect(closed.incidents[0]).toMatchObject({ status: 'closed', result: 'false_positive', memo: '오기입 정정', deliveredAtMs: 2_000 });
  });

  it('교시 종료는 미처리 사건을 지우지 않고 이후 상태 변경만 잠근다', () => {
    const ended = endExam(structuredClone(INITIAL_HQ_STATE));
    expect(ended).toMatchObject({ ended: true, incidents: [{ incidentId: '001', status: 'new' }] });
    expect(markDelivered(ended, '001')).toEqual(ended);
  });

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
});
