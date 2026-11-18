import type { Seat } from '../api/types';
import type { FloorHit } from '../components/FloorPlan';

/** 좌석마다 신호 표시 하나. 원 안 숫자는 그 좌석에 잡힌 사건 수. 그 좌석에 위험 사건이 없으면 의심(주황)으로 그린다. 배치에 없는 좌석은 버린다 */
export function seatHits(marks: { seat: Seat | undefined; high: boolean }[], quiet = false): FloorHit[] {
  const count = new Map<Seat, { n: number; high: boolean }>();
  for (const { seat, high } of marks) if (seat) count.set(seat, { n: (count.get(seat)?.n ?? 0) + 1, high: high || !!count.get(seat)?.high });
  return [...count].map(([seat, c]) => ({ no: c.n, xM: seat.posXM, yM: seat.posYM, ...(c.high ? {} : { suspect: true }), ...(quiet ? { quiet } : {}) }));
}

/** 책상 색: 위험 사건 후보 좌석은 alerts(빨강), 의심 사건 후보만 있는 좌석은 suspects(주황) */
export function seatLevels(marks: { seats: Seat[]; high: boolean }[]): { alerts: Set<string>; suspects: Set<string> } {
  const ids = (high: boolean) => marks.filter((m) => m.high === high).flatMap((m) => m.seats.map((s) => s.seatId));
  const alerts = new Set(ids(true));
  return { alerts, suspects: new Set(ids(false).filter((id) => !alerts.has(id))) };
}
