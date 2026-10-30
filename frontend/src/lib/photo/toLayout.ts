import type { LayoutDeskObject, LayoutResult } from '../../api/layout';
import type { ScanLayoutInput, Seat } from '../../api/types';
import { DESK_FORWARD, round2 } from '../grid';

const isDesk = (o: { type: string }): o is LayoutDeskObject => o.type === 'desk';

/**
 * 사진 분석 결과 → 좌석 목록.
 * 서버는 책상 중심을 주고, 평면도의 좌석 좌표는 책상+의자 세트의 중심이라 책상 방향 기준 뒤쪽으로 DESK_FORWARD 만큼 옮긴다.
 * 위치·각도는 검출 그대로 쓰고 (행·열 격자에 맞추지 않음), 행·열은 좌석 번호에만 쓴다.
 */
export function photoSeats(result: LayoutResult): Seat[] {
  const desks = new Map(result.twin.objects.filter(isDesk).map((d) => [d.object_id, d]));
  return result.twin.seats.flatMap((s) => {
    const d = desks.get(s.desk_id);
    if (!d) return [];
    const rad = (d.pose.yaw_deg * Math.PI) / 180;
    return [
      {
        seatId: `photo-${s.seat_id}`,
        label: s.label,
        posXM: round2(d.pose.x - Math.sin(rad) * DESK_FORWARD),
        posYM: round2(d.pose.y + Math.cos(rad) * DESK_FORWARD),
        rowNo: s.row,
        colNo: s.col,
        rotDeg: Math.round(d.pose.yaw_deg * 10) / 10,
      },
    ];
  });
}

/** 확정할 때 기존 고사실 등록 API(importScanLayout)에 그대로 넘길 값. 벽은 교실 사각형, 구역은 다음 단계에서 잡는다 */
export function toScanLayoutInput(result: LayoutResult, name: string): ScanLayoutInput {
  return {
    name,
    widthM: round2(result.room.w),
    depthM: round2(result.room.d),
    deskWM: result.desk.w,
    deskDM: result.desk.d,
    deskHM: result.desk.h,
    heightM: result.room.h,
    walls: [],
    seats: photoSeats(result),
    zones: [],
  };
}
