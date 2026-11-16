import type { Seat } from '../../api';
import type { FloorHit } from '../../components/FloorPlan';
import { seatHits } from '../../components/RoomEvents';
import type { HqIncident } from './hqModel';

/**
 * 평면도·3D 의 좌석 표시. 감독관이 확인하지 않은 사건은 후보 좌석을 빨간 책상·빨간 퍼짐 신호로,
 * 마지막 전달 뒤 감독관이 확인한 사건(ackedAt)은 빨간 책상 없이 회색 정지 신호로 둔다 (감독관 화면 eventHits 와 같은 규칙, S15P31B104-220).
 * 신호는 사건의 첫 후보 좌석에 좌석마다 하나, 숫자는 그 좌석 사건 수. 빨간 신호가 있는 좌석에는 회색을 겹치지 않는다
 */
export function planMarks(incidents: HqIncident[], seats: Seat[]): { alerts: Set<string>; hits: FloorHit[] } {
  const live = incidents.filter((incident) => !incident.ackedAt);
  const labels = new Set(live.flatMap((incident) => incident.candidates.map((candidate) => candidate.seatLabel)));
  const seatOf = (incident: HqIncident) => seats.find((s) => s.label === incident.candidates[0]?.seatLabel);
  const red = seatHits(live.map(seatOf));
  const taken = new Set(red.map((h) => `${h.xM}:${h.yM}`));
  const quiet = seatHits(incidents.filter((incident) => incident.ackedAt).map(seatOf), true).filter((h) => !taken.has(`${h.xM}:${h.yM}`));
  return { alerts: new Set(seats.filter((seat) => labels.has(seat.label)).map((seat) => seat.seatId)), hits: [...red, ...quiet] };
}
