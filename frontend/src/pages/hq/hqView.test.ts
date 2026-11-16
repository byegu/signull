import { expect, it } from 'vitest';
import type { HqEvent, HqEventAction, HqOverview, HqPeriod } from '../../api/hq';
import { RELAY_NOTE, activePeriod, pickExam, toServerIncident, toServerRooms } from './hqView';

const event: HqEvent = {
  eventId: '31', sessionId: '7', roomId: '3', eventVersion: '1', revision: 1, severity: 'HIGH', status: 'OPEN', fieldResult: null,
  firstObservedAt: '2026-11-19T00:10:05Z', lastObservedAt: '2026-11-19T00:12:00Z', seatCandidates: [{ seatLabel: 'C3', score: 0.62 }, { seatLabel: 'C2', score: 21 }], message: null,
};
const action = (note: string, actedAt = '2026-11-19T00:11:00Z'): HqEventAction => ({ actionId: '1', eventId: '31', actionType: 'HQ_ACK', result: null, note, actedAt, recordedAt: actedAt });
const period = (periodNo: number, status: string): HqPeriod => ({ periodId: String(periodNo), periodNo, name: `${periodNo}교시`, status, scheduledStart: '2026-11-19T00:00:00Z', scheduledEnd: '2026-11-19T01:00:00Z', sessions: [] });

it('서버 사건을 화면 사건으로 옮긴다: 한국 시각, 후보 점수 %, 신호 상세 없음', () => {
  const room = { roomId: '3', label: '101호', extension: null, proctorName: 'test01', sensorCount: 2 };
  const incident = toServerIncident(event, [], room);
  expect(incident).toMatchObject({ incidentId: '31', roomId: '3', kind: 'high', status: 'new', detectedAt: '09:10:05', seatLabel: 'C3', signal: null });
  expect(incident.candidates).toEqual([{ seatLabel: 'C3', pct: 62 }, { seatLabel: 'C2', pct: 21 }]);
  expect(incident.message).toContain('101호 C3번 좌석 주변');
});

it('현장 전달 메모로 남긴 본부 확인만 전달로 보고, 서버 CLOSED는 종결로 본다', () => {
  expect(toServerIncident(event, [action('메모만')], undefined).status).toBe('new');
  const delivered = toServerIncident(event, [action(`${RELAY_NOTE}: C3`)], undefined);
  expect(delivered).toMatchObject({ status: 'waiting', deliveredAt: '09:11:00' });
  expect(delivered.steps).toEqual([{ at: '09:11:00', title: '시험장 본부 확인', detail: `${RELAY_NOTE}: C3` }]);
  expect(toServerIncident({ ...event, status: 'CLOSED' }, [], undefined).status).toBe('closed');
  expect(toServerIncident({ ...event, seatCandidates: null }, [], undefined).seatLabel).toBe('');
});

it('진행 중 교시 → 끝나지 않은 교시 → 마지막 교시 순으로 고른다', () => {
  expect(activePeriod([period(1, 'ENDED'), period(2, 'RUNNING'), period(3, 'PREPARING')])?.periodNo).toBe(2);
  expect(activePeriod([period(1, 'ENDED'), period(2, 'READY')])?.periodNo).toBe(2);
  expect(activePeriod([period(2, 'ENDED'), period(1, 'ENDED')])?.periodNo).toBe(2);
  expect(activePeriod([])).toBeNull();
});

it('시험은 고른 것 → 진행 중 → 다가오는 → 최근 순', () => {
  const exams = [
    { examId: '1', name: '지난', examDate: '2026-11-01', status: 'ENDED' },
    { examId: '2', name: '수능', examDate: '2026-11-19', status: 'PREPARING' },
    { examId: '3', name: '필기', examDate: '2026-11-22', status: 'PREPARING' },
  ];
  expect(pickExam(exams, '3', '2026-11-11')).toBe('3');
  expect(pickExam(exams, null, '2026-11-11')).toBe('2');
  expect(pickExam(exams, null, '2026-12-01')).toBe('3');
  expect(pickExam([...exams, { examId: '4', name: '진행', examDate: '2026-11-11', status: 'RUNNING' }], null, '2026-11-11')).toBe('4');
});

it('고사실에는 배정 감독관과 등록 센서 수를 붙인다', () => {
  const overview: HqOverview = {
    exams: [], exam: null, rooms: [{ roomId: '3', name: '101호', layoutVersion: 1, confirmed: true }],
    operators: [{ operatorId: '9', name: 'test01', role: 'PROCTOR', roomIds: ['3'], contact: null }, { operatorId: '8', name: '본부', role: 'HQ', roomIds: ['3'], contact: null }],
    sensors: [{ nodeId: '1', label: 'S1', roomId: '3', status: 'UNKNOWN', heartbeatAt: null, observedAt: null, placement: null }],
  };
  expect(toServerRooms(overview)).toEqual([{ roomId: '3', label: '101호', extension: null, proctorName: 'test01', sensorCount: 1 }]);
});

it('감독관 현장 결과가 오면 결과·메모·응답자를 보여 주고 종결로 본다. 전달 뒤 감독관 확인이 있으면 재전달을 묻지 않는다', () => {
  const relay = action(`${RELAY_NOTE}: C3`, '2026-11-19T00:11:00Z');
  const ack: HqEventAction = { ...relay, actionId: '2', actionType: 'PROCTOR_ACK', note: null, actedAt: '2026-11-19T00:12:00Z', recordedAt: '2026-11-19T00:12:00Z' };
  const acked = toServerIncident(event, [relay, ack], undefined);
  expect(acked).toMatchObject({ status: 'waiting', ackedAt: '09:12:00' });
  const field: HqEventAction = { ...relay, actionId: '3', actionType: 'FIELD_RESULT', result: 'NO_DEVICE', note: '옆 교실 공유기', actedAt: '2026-11-19T00:13:00Z', recordedAt: '2026-11-19T00:13:00Z', actor: { name: 'test01', role: 'PROCTOR' } };
  const done = toServerIncident({ ...event, fieldResult: 'NO_DEVICE' }, [relay, ack, field], undefined);
  expect(done).toMatchObject({ status: 'closed', result: 'false_positive', memo: '옆 교실 공유기', respondedBy: '감독관 test01', closedAt: '09:13:00' });
  // 이전 전달에 대한 확인은 새 전달의 응답으로 치지 않는다
  const again = action(`${RELAY_NOTE}(재전달): C3`, '2026-11-19T00:14:00Z');
  expect(toServerIncident(event, [relay, ack, again], undefined).ackedAt).toBeUndefined();
});

it('감독관 기기 시계가 본부보다 늦어도 서버 기록 순서로 전달 뒤 확인을 알아본다', () => {
  const relay = action(`${RELAY_NOTE}: C3`, '2026-11-19T00:11:00Z');
  // 감독관 기기 시계가 30초 늦어 actedAt 이 전달보다 앞서지만, 서버에는 전달 뒤에 기록됐다
  const ack: HqEventAction = { ...relay, actionId: '2', actionType: 'PROCTOR_ACK', note: null, actedAt: '2026-11-19T00:10:30Z', recordedAt: '2026-11-19T00:11:05Z' };
  expect(toServerIncident(event, [relay, ack], undefined).ackedAt).toBe('09:10:30');
  // 반대로 전달 전에 기록된 확인은 시계가 앞서 있어도 이번 전달의 응답이 아니다
  const early: HqEventAction = { ...ack, actionId: '0', actedAt: '2026-11-19T00:12:00Z' };
  expect(toServerIncident(event, [early, relay], undefined).ackedAt).toBeUndefined();
});
