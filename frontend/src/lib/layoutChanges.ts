import type { Seat } from '../api/types';

/** 좌석 배열의 참조·순서 대신 실제 편집 값을 비교한다. */
export function areSeatsChanged(saved: readonly Seat[], current: readonly Seat[]): boolean {
  if (saved.length !== current.length) return true;
  const byId = new Map(saved.map((seat) => [seat.seatId, seat]));
  if (byId.size !== saved.length || new Set(current.map((seat) => seat.seatId)).size !== current.length) return true;
  return current.some((seat) => {
    const before = byId.get(seat.seatId);
    return !before || before.label !== seat.label || before.posXM !== seat.posXM || before.posYM !== seat.posYM
      || before.rowNo !== seat.rowNo || before.colNo !== seat.colNo || before.rotDeg !== seat.rotDeg;
  });
}
