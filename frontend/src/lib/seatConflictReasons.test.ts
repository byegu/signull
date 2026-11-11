import { describe, expect, it } from 'vitest';
import type { Seat, Zone } from '../api/types';
import { seatConflicts } from './grid';
import { seatConflictReasons } from './seatConflictReasons';

const W = 0.65;
const D = 0.45; // 좌석 세트 깊이 = 0.45 + 0.06 + 0.38 = 0.89
const seat = (id: string, x: number, y: number): Seat => ({ seatId: id, label: id, posXM: x, posYM: y, rowNo: null, colNo: null, rotDeg: 0 });
const obstacle: Zone = { zoneId: 'z1', zoneType: 'obstacle', label: '기둥', xM: 5, yM: 5, wM: 1, hM: 1 };

describe('겹친 좌석 원인 나누기', () => {
  it('앞뒤 0.7 m·좌우 0.63 m 로 붙은 좌석은 너무 가까운 좌석이다 (수능 제1고사실 사례)', () => {
    const seats = [seat('B1', 1.04, 3.07), seat('B2', 1.07, 3.78), seat('D1', 1.92, 7.37), seat('D2', 1.29, 7.36), seat('B3', 3.61, 3.37)];
    const r = seatConflictReasons(seats, [], W, D);
    expect([...r.tooClose].sort()).toEqual(['B1', 'B2', 'D1', 'D2']);
    expect(r.onObstacle.size).toBe(0);
  });

  it('장애물에 책상이 걸린 좌석은 장애물 원인으로만 나눈다', () => {
    const r = seatConflictReasons([seat('on', 5.5, 5.6), seat('far', 1, 1)], [obstacle], W, D);
    expect([...r.onObstacle]).toEqual(['on']);
    expect(r.tooClose.size).toBe(0);
  });

  it('문·창문 같은 구역은 막는 구역으로 보지 않는다', () => {
    const door: Zone = { ...obstacle, zoneType: 'door' };
    expect(seatConflictReasons([seat('on', 5.5, 5.6)], [door], W, D).onObstacle.size).toBe(0);
  });

  it('두 원인을 합치면 기존 seatConflicts 결과와 같다', () => {
    const seats = [seat('a', 5.5, 5.6), seat('b', 5.6, 5.9), seat('c', 1, 1), seat('d', 1.3, 1.5), seat('e', 3, 3)];
    const r = seatConflictReasons(seats, [obstacle], W, D);
    const union = new Set([...r.tooClose, ...r.onObstacle]);
    expect([...union].sort()).toEqual([...seatConflicts(seats, [obstacle], W, D)].sort());
  });
});
