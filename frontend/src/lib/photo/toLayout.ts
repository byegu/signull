import type { LayoutDeskObject, LayoutResult, SeatTemplate } from '../../api/layout';
import type { MarkerSensor, ScanLayoutInput, Seat } from '../../api/types';
import { DESK_FORWARD, round2 } from '../grid';

const isDesk = (o: { type: string }): o is LayoutDeskObject => o.type === 'desk';

/** 행 라벨이 A~Z 라 26행까지 (분석 서버 MAX_ROWS·MAX_COLS 와 같다) */
export const MAX_ROWS = 26;
export const MAX_COLS = 30;

/**
 * 좌석 배치 입력 → 분석 요청 값.
 * 둘 다 비우면 null (검출 위치 그대로), 하나만 넣었거나 범위를 벗어나면 안내 문구.
 * 짝꿍은 한 행 좌석 수가 짝수일 때만 둘씩 묶을 수 있다.
 */
export function seatTemplate(rows: string, cols: string, pairs: boolean): { template: SeatTemplate | null } | { error: string } {
  if (!rows.trim() && !cols.trim()) return { template: null };
  const r = Number(rows);
  const c = Number(cols);
  if (!rows.trim() || !cols.trim()) return { error: '행 수와 한 행 좌석 수는 둘 다 넣거나 둘 다 비워 주세요' };
  if (!Number.isInteger(r) || r < 1 || r > MAX_ROWS) return { error: `행 수는 1~${MAX_ROWS} 사이로 넣어 주세요` };
  if (!Number.isInteger(c) || c < 1 || c > MAX_COLS) return { error: `한 행 좌석 수는 1~${MAX_COLS} 사이로 넣어 주세요` };
  if (pairs && c % 2) return { error: '짝꿍 배치는 한 행 좌석 수가 짝수여야 해요' };
  return { template: { rows: r, cols: c, pairs } };
}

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

/**
 * 확정할 때 기존 고사실 등록 API(importScanLayout)에 그대로 넘길 값. 벽은 교실 사각형, 구역은 다음 단계에서 잡는다.
 * sensors: 센서 시트로 찾은 센서 위치 (영상 등록). 없으면 센서는 기본 위치(네 모서리, 5·6번은 좌우 벽 가운데)
 */
export function toScanLayoutInput(result: LayoutResult, name: string, sensors?: MarkerSensor[]): ScanLayoutInput {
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
    ...(sensors?.length ? { sensors } : {}),
  };
}
