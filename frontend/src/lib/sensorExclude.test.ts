import { describe, expect, it } from 'vitest';
import type { Seat, SensorPlacement } from '../api';
import { affectedSeats } from './sensorExclude';

const seat = (label: string, posXM: number, posYM: number): Seat => ({ seatId: label, label, posXM, posYM, rowNo: null, colNo: null, rotDeg: 0 });
const sensor = (sensorNodeId: number, posXM: number, posYM: number): SensorPlacement => ({ sensorNodeId, anchorNo: sensorNodeId, posXM, posYM, heightM: 2 });

// 9 × 8 m 교실 네 모서리에 센서, 3×3 좌석
const layout = {
  sensors: [sensor(1, 0.3, 0.3), sensor(2, 8.7, 0.3), sensor(3, 0.3, 7.7), sensor(4, 8.7, 7.7)],
  seats: [
    seat('A1', 2, 2), seat('A2', 4.5, 2), seat('A3', 7, 2),
    seat('B1', 2, 4), seat('B2', 4.5, 4), seat('B3', 7, 4),
    seat('C1', 2, 6), seat('C2', 4.5, 6), seat('C3', 7, 6),
  ],
};

describe('B-07a 센서를 뺄 때 영향 받는 좌석', () => {
  it('그 센서가 가장 가까운 좌석만 고른다 (두 센서와 거리가 같으면 둘 다에 넣는다)', () => {
    expect(affectedSeats(layout, 2)).toEqual(['A2', 'A3', 'B2', 'B3']);
    expect(affectedSeats(layout, 3)).toEqual(['B1', 'B2', 'C1', 'C2']);
    expect(affectedSeats({ ...layout, seats: [seat('X', 8, 1)] }, 1)).toEqual([]);
  });

  it('배치에 없는 센서는 빈 목록', () => {
    expect(affectedSeats(layout, 9)).toEqual([]);
  });
});
