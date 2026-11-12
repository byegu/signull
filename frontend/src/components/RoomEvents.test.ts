import { describe, expect, it } from 'vitest';
import type { HqEvent } from '../api/hq';
import type { Seat } from '../api/types';
import { eventHits, eventSeatIds } from './RoomEvents';

const seat = (label: string, x: number): Seat => ({ seatId: `s-${label}`, label, posXM: x, posYM: 1, rowNo: null, colNo: null, rotDeg: 0 });
const event = (eventId: string, status: string, lastObservedAt: string, seatLabel?: string): HqEvent => ({
  eventId, sessionId: '1', roomId: '1', eventVersion: '0', revision: 1, severity: 'HIGH', status, firstObservedAt: lastObservedAt, lastObservedAt,
  seatCandidates: seatLabel ? [{ seatLabel, score: 0.7 }] : null, message: null,
});

describe('eventHits', () => {
  it('끝나지 않은 사건만 최근 관측 순으로 번호를 매기고, 좌석을 못 찾은 사건은 번호만 차지한다', () => {
    const seats = [seat('A2', 2), seat('B1', 3), seat('C3', 4)];
    const hits = eventHits([
      event('1', 'CLOSED', '2026-11-10T09:09:00Z', 'C3'),
      event('2', 'OPEN', '2026-11-10T09:00:00Z', 'A2'),
      event('3', 'OPEN', '2026-11-10T09:05:00Z', 'B1'),
      event('4', 'REVIEWING', '2026-11-10T09:07:00Z'),
    ], seats);
    // 목록 순서: 4(09:07, 위치 없음)=1, 3(B1)=2, 2(A2)=3. 닫힌 1은 번호 없음
    expect(hits).toEqual([{ no: 2, xM: 3, yM: 1 }, { no: 3, xM: 2, yM: 1 }]);
  });
  it('목록이 없으면 빈 배열', () => {
    expect(eventHits(null, [seat('A1', 1)])).toEqual([]);
  });
});

describe('eventSeatIds', () => {
  it('끝나지 않은 사건의 후보 좌석만 빨간 좌석으로 고르고, 없는 좌석 이름은 버린다', () => {
    const seats = [seat('A1', 1), seat('A2', 2), seat('C3', 4)];
    const ids = eventSeatIds([
      event('1', 'OPEN', '2026-11-10T09:00:00Z', 'A1'),
      event('2', 'CLOSED', '2026-11-10T09:01:00Z', 'C3'),
      event('3', 'REVIEWING', '2026-11-10T09:02:00Z', 'Z9'),
      event('4', 'OPEN', '2026-11-10T09:03:00Z'),
    ], seats);
    expect([...ids]).toEqual(['s-A1']);
    expect(eventSeatIds(null, seats).size).toBe(0);
  });
});
