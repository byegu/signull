import type { Seat } from '../../api';
import type { FloorHit } from '../../components/FloorPlan';
import { seatHits, seatLevels } from '../../lib/seatMarks';
import type { HqIncident } from './hqModel';

/**
 * 평면도·3D 의 좌석 표시. 감독관이 확인하지 않은 사건만 후보 좌석을 책상 색·퍼짐 신호로 그린다. 위험은 빨강, 의심은 주황.
 * 마지막 전달 뒤 감독관이 확인한 사건(ackedAt)은 좌석 표시를 하지 않는다 (S15P31B104-220). 재전달하면 다시 확인 전이라 다시 그린다.
 * 신호는 사건의 첫 후보 좌석에 좌석마다 하나, 숫자는 그 좌석의 미확인 사건 수
 */
export function planMarks(incidents: HqIncident[], seats: Seat[]): { alerts: Set<string>; suspects: Set<string>; hits: FloorHit[] } {
  const live = incidents.filter((incident) => !incident.ackedAt);
  const high = (incident: HqIncident) => incident.kind === 'high';
  return {
    ...seatLevels(live.map((incident) => ({ high: high(incident), seats: seats.filter((seat) => incident.candidates.some((c) => c.seatLabel === seat.label)) }))),
    hits: seatHits(live.map((incident) => ({ seat: seats.find((s) => s.label === incident.candidates[0]?.seatLabel), high: high(incident) }))),
  };
}
