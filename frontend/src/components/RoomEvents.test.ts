import { describe, expect, it } from 'vitest';
import type { Seat } from '../api/types';
import { eventHits, eventSeatIds, type RoomEvent } from './RoomEvents';

const seat = (label: string, x: number): Seat => ({ seatId: `s-${label}`, label, posXM: x, posYM: 1, rowNo: null, colNo: null, rotDeg: 0 });
const event = (eventId: string, status: string, lastObservedAt: string, seatLabel?: string, proctorAckAt: string | null = null, fieldResult: string | null = null): RoomEvent => ({
  eventId, sessionId: '1', roomId: '1', eventVersion: '0', revision: 1, severity: 'HIGH', status, firstObservedAt: lastObservedAt, lastObservedAt,
  seatCandidates: seatLabel ? [{ seatLabel, score: 0.7 }] : null, message: null, proctorAckAt, fieldResult, fieldNote: null, actions: [],
});

describe('eventHits', () => {
  it('끝나지 않은 사건을 좌석마다 하나로 합쳐 사건 수를 쓰고, 닫힌 사건·위치 없는 사건은 그리지 않는다', () => {
    const seats = [seat('A2', 2), seat('B1', 3), seat('C3', 4)];
    const hits = eventHits([
      event('1', 'CLOSED', '2026-11-10T09:09:00Z', 'C3'),
      event('2', 'OPEN', '2026-11-10T09:00:00Z', 'A2'),
      event('3', 'OPEN', '2026-11-10T09:05:00Z', 'B1'),
      event('4', 'REVIEWING', '2026-11-10T09:07:00Z'),
      event('5', 'OPEN', '2026-11-10T09:08:00Z', 'B1'),
      event('6', 'OPEN', '2026-11-10T09:06:00Z', 'B1'),
    ], seats);
    // B1 3건(최근 관측 순으로 먼저), A2 1건. 닫힌 C3·위치 없는 4는 없음
    expect(hits).toEqual([{ no: 3, xM: 3, yM: 1 }, { no: 1, xM: 2, yM: 1 }]);
  });
  it('감독관이 확인한 사건은 신호를 그리지 않고, 미확인 사건만 센다', () => {
    const seats = [seat('A1', 1), seat('B1', 3)];
    const ack = '2026-11-10T09:10:00Z';
    const hits = eventHits([
      event('1', 'OPEN', '2026-11-10T09:00:00Z', 'A1', ack),
      event('2', 'OPEN', '2026-11-10T09:01:00Z', 'A1', ack),
      event('3', 'OPEN', '2026-11-10T09:02:00Z', 'B1', ack),
      event('4', 'OPEN', '2026-11-10T09:03:00Z', 'B1'),
    ], seats);
    expect(hits).toEqual([{ no: 1, xM: 3, yM: 1 }]);
  });
  it('목록이 없으면 빈 배열', () => {
    expect(eventHits(null, [seat('A1', 1)])).toEqual([]);
  });
});

describe('의심·위험 색', () => {
  it('의심 사건 좌석은 주황(suspect), 같은 좌석에 위험 사건이 있으면 빨강', () => {
    const seats = [seat('A1', 1), seat('B1', 3)];
    const suspect = (id: string, label: string): RoomEvent => ({ ...event(id, 'OPEN', '2026-11-10T09:00:00Z', label), severity: 'SUSPICIOUS' });
    const list = [suspect('1', 'A1'), suspect('2', 'B1'), event('3', 'OPEN', '2026-11-10T09:01:00Z', 'B1')];
    const marks = eventSeatIds(list, seats);
    expect([...marks.alerts]).toEqual(['s-B1']);
    expect([...marks.suspects]).toEqual(['s-A1']);
    expect(eventHits(list, seats)).toEqual([{ no: 2, xM: 3, yM: 1 }, { no: 1, xM: 1, yM: 1, suspect: true }]);
  });
});

describe('eventSeatIds', () => {
  it('끝나지 않고 확인 전인 사건의 후보 좌석만 빨간 좌석으로 고르고, 없는 좌석 이름은 버린다', () => {
    const seats = [seat('A1', 1), seat('A2', 2), seat('C3', 4)];
    const ids = eventSeatIds([
      event('1', 'OPEN', '2026-11-10T09:00:00Z', 'A1'),
      event('2', 'CLOSED', '2026-11-10T09:01:00Z', 'C3'),
      event('3', 'REVIEWING', '2026-11-10T09:02:00Z', 'Z9'),
      event('4', 'OPEN', '2026-11-10T09:03:00Z'),
      event('5', 'OPEN', '2026-11-10T09:04:00Z', 'A2', '2026-11-10T09:05:00Z'),
      // 확인 버튼 없이 현장 결과만 남긴 사건도 처리한 것으로 본다
      event('6', 'OPEN', '2026-11-10T09:06:00Z', 'C3', null, 'DEVICE_FOUND'),
    ], seats);
    expect([...ids.alerts]).toEqual(['s-A1']);
    expect(eventSeatIds(null, seats).alerts.size).toBe(0);
  });
});
