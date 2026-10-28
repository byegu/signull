import type { RoomLayout, SensorExcludeReason } from '../api';

/** B-07a 사유 칩. 순서가 화면 순서 */
export const EXCLUDE_REASONS: { key: SensorExcludeReason; label: string }[] = [
  { key: 'power', label: '전원·배터리' },
  { key: 'fault', label: '고장 의심' },
  { key: 'position', label: '설치 위치 문제' },
  { key: 'other', label: '기타' },
];

/** 이 센서가 가장 가까운 센서인 좌석들. 센서를 빼면 이 좌석 주변의 탐지 정확도가 낮아진다.
 *  두 센서와 거리가 같은(1 cm 안) 좌석은 양쪽 모두에 넣는다 */
export function affectedSeats(layout: Pick<RoomLayout, 'seats' | 'sensors'>, sensorNodeId: number): string[] {
  const target = layout.sensors.find((s) => s.sensorNodeId === sensorNodeId);
  if (!target) return [];
  const dist = (x: number, y: number, s: { posXM: number; posYM: number }) => Math.hypot(x - s.posXM, y - s.posYM);
  return layout.seats
    .filter((seat) => layout.sensors.every((s) => s === target || dist(seat.posXM, seat.posYM, target) <= dist(seat.posXM, seat.posYM, s) + 0.01))
    .map((seat) => seat.label);
}
