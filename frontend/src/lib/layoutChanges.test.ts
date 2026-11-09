import { describe, expect, it } from 'vitest';
import type { Seat } from '../api/types';
import { areSeatsChanged } from './layoutChanges';

const seat: Seat = { seatId: 's-1', label: 'A1', posXM: 1, posYM: 2, rowNo: 1, colNo: 1, rotDeg: 0 };

describe('배치 편집 이탈의 변경 판정', () => {
  it('같은 값을 새 객체로 만들거나 순서를 바꿔도 변경이 아니다', () => {
    const other = { ...seat, seatId: 's-2' };
    expect(areSeatsChanged([seat, other], [{ ...other }, { ...seat }])).toBe(false);
  });
  it.each(['label', 'posXM', 'posYM', 'rowNo', 'colNo', 'rotDeg'] as const)('%s 변경을 감지한다', (key) => {
    const changed = { ...seat, [key]: key === 'label' ? 'A2' : 3 };
    expect(areSeatsChanged([seat], [changed])).toBe(true);
  });
  it('추가·삭제·다른 좌석으로 교체를 감지한다', () => {
    expect(areSeatsChanged([], [seat])).toBe(true);
    expect(areSeatsChanged([seat], [])).toBe(true);
    expect(areSeatsChanged([seat], [{ ...seat, seatId: 'different' }])).toBe(true);
  });
  it('변경 후 원래 값으로 되돌리면 변경이 아니다', () => {
    const edited = { ...seat, label: 'changed', posXM: 4 };
    expect(areSeatsChanged([seat], [{ ...edited, label: seat.label, posXM: seat.posXM }])).toBe(false);
  });
  it('중복 ID를 같은 배치로 오인하지 않는다', () => {
    const other = { ...seat, seatId: 's-2' };
    expect(areSeatsChanged([seat, other], [seat, seat])).toBe(true);
    expect(areSeatsChanged([seat, seat], [seat, other])).toBe(true);
  });
});
