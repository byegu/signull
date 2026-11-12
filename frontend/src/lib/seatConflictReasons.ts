import type { Seat, Zone, ZoneType } from '../api/types';
import { DESK_FORWARD, seatDepth } from './grid';

/** 좌석을 놓으면 안 되는 구역 (grid.ts 의 seatConflicts 와 같은 기준) */
const BLOCKING: ZoneType[] = ['fixed', 'obstacle'];

export interface SeatConflictReasons {
  /** 다른 좌석과 너무 가까운 좌석 (책상+의자 세트가 서로 겹친다) */
  tooClose: Set<string>;
  /** 고정 구역·장애물에 책상이 걸린 좌석 */
  onObstacle: Set<string>;
}

/**
 * seatConflicts 와 같은 판정을 원인별로 나눠 돌려준다 (S15P31B104-194).
 * 화면에서 "너무 가까운 좌석"과 "장애물에 걸린 좌석"을 따로 안내하려고 쓴다. 한 좌석이 두 원인에 함께 들 수 있다.
 * 회전은 무시하고 축에 나란한 사각형으로 대략 본다.
 */
export function seatConflictReasons(seats: Seat[], zones: Zone[], deskW: number, deskD: number): SeatConflictReasons {
  const depth = seatDepth(deskD);
  const tooClose = new Set<string>();
  const onObstacle = new Set<string>();
  for (let i = 0; i < seats.length; i++) {
    for (let j = i + 1; j < seats.length; j++) {
      if (Math.abs(seats[i].posXM - seats[j].posXM) < deskW && Math.abs(seats[i].posYM - seats[j].posYM) < depth) {
        tooClose.add(seats[i].seatId);
        tooClose.add(seats[j].seatId);
      }
    }
    const s = seats[i];
    const deskY = s.posYM - DESK_FORWARD;
    const hit = zones.some(
      (z) =>
        BLOCKING.includes(z.zoneType) &&
        s.posXM + deskW / 2 > z.xM &&
        s.posXM - deskW / 2 < z.xM + z.wM &&
        deskY + deskD / 2 > z.yM &&
        deskY - deskD / 2 < z.yM + z.hM,
    );
    if (hit) onObstacle.add(s.seatId);
  }
  return { tooClose, onObstacle };
}
