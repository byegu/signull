import { expect, it } from 'vitest';
import type { Seat } from '../../api';
import type { HqIncident } from './hqModel';
import { planMarks } from './planMarks';

const seat = (seatId: string, label: string, x: number): Seat => ({ seatId, label, posXM: x, posYM: 1, rowNo: null, colNo: null, rotDeg: 0 });
const seats = [seat('s1', 'A1', 1), seat('s2', 'A2', 2), seat('s3', 'B1', 3)];
const incident = (id: string, labels: string[], ackedAt?: string) =>
  ({ incidentId: id, candidates: labels.map((seatLabel) => ({ seatLabel, pct: 50 })), ackedAt }) as unknown as HqIncident;

it('감독관이 확인한 사건은 빨간 책상·빨간 신호 없이 회색 신호만 남긴다', () => {
  const before = planMarks([incident('1', ['A1', 'A2'])], seats);
  expect([...before.alerts]).toEqual(['s1', 's2']);
  expect(before.hits).toEqual([{ no: 1, xM: 1, yM: 1 }]);
  const after = planMarks([incident('1', ['A1', 'A2'], '10:00:00')], seats);
  expect(after.alerts.size).toBe(0);
  expect(after.hits).toEqual([{ no: 1, xM: 1, yM: 1, quiet: true }]);
});

it('같은 좌석에 확인 안 한 사건이 남아 있으면 빨간 신호만 그린다', () => {
  const marks = planMarks([incident('1', ['B1'], '10:00:00'), incident('2', ['B1'])], seats);
  expect([...marks.alerts]).toEqual(['s3']);
  expect(marks.hits).toEqual([{ no: 1, xM: 3, yM: 1 }]);
});
