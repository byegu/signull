import type { Seat, SensorPlacement, Zone } from '../api/types';

/** 책상 상판 크기 (m). 표준 학생 책상 */
export const DESK_W = 0.65;
export const DESK_D = 0.45;
/** 교실 앞쪽 칠판·교탁 공간, 뒤쪽·옆 여백 (m) */
const FRONT_GAP = 1.6;
const BACK_GAP = 0.9;
const SIDE_GAP = 1.0;

const ROW_LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

export const round2 = (v: number) => Math.round(v * 100) / 100;

export function seatLabel(row: number, col: number) {
  return `${ROW_LETTERS[row - 1] ?? `R${row}`}${col}`;
}

/** 교실 크기와 행·열로 등간격 격자를 만든다. 행 A 가 칠판 쪽 */
export function generateSeats(widthM: number, depthM: number, rows: number, cols: number): Seat[] {
  const usableW = Math.max(widthM - SIDE_GAP * 2, DESK_W);
  const usableD = Math.max(depthM - FRONT_GAP - BACK_GAP, DESK_D);
  const stepX = cols > 1 ? usableW / (cols - 1) : 0;
  const stepY = rows > 1 ? usableD / (rows - 1) : 0;
  const x0 = cols > 1 ? SIDE_GAP : widthM / 2;
  const y0 = rows > 1 ? FRONT_GAP : depthM / 2;
  const seats: Seat[] = [];
  for (let r = 1; r <= rows; r++) {
    for (let c = 1; c <= cols; c++) {
      seats.push({
        seatId: `s-${r}-${c}-${Math.random().toString(36).slice(2, 7)}`,
        label: seatLabel(r, c),
        posXM: round2(x0 + (c - 1) * stepX),
        posYM: round2(y0 + (r - 1) * stepY),
        rowNo: r,
        colNo: c,
      });
    }
  }
  return seats;
}

/**
 * 좌석을 앞→뒤, 왼→오른 순으로 다시 번호 매긴다.
 * 같은 행은 y 가 책상 깊이 절반 안쪽으로 비슷한 좌석끼리 묶는다.
 */
export function renumberSeats(seats: Seat[]): Seat[] {
  const sorted = [...seats].sort((a, b) => a.posYM - b.posYM);
  const rows: Seat[][] = [];
  for (const s of sorted) {
    const last = rows[rows.length - 1];
    if (last && Math.abs(last[0].posYM - s.posYM) < DESK_D / 2) last.push(s);
    else rows.push([s]);
  }
  return rows.flatMap((row, ri) =>
    row
      .sort((a, b) => a.posXM - b.posXM)
      .map((s, ci) => ({ ...s, rowNo: ri + 1, colNo: ci + 1, label: seatLabel(ri + 1, ci + 1) })),
  );
}

/** 센서 4개는 네 모서리(벽에서 0.3m 안쪽)에 기본 배치. anchor 1=앞왼 2=앞오 3=뒤왼 4=뒤오 */
export function defaultSensorPlacements(widthM: number, depthM: number, nodeIds: number[]): SensorPlacement[] {
  const inset = 0.3;
  const corners: [number, number][] = [
    [inset, inset],
    [widthM - inset, inset],
    [inset, depthM - inset],
    [widthM - inset, depthM - inset],
  ];
  return nodeIds.slice(0, 4).map((id, i) => ({
    sensorNodeId: id,
    anchorNo: i + 1,
    posXM: round2(corners[i][0]),
    posYM: round2(corners[i][1]),
    heightM: 2.0,
  }));
}

/** 수거함은 앞쪽 왼편(S1 옆), 감독관은 칠판 오른쪽 끝 옆 */
export function defaultZones(widthM: number): Zone[] {
  return [
    { zoneId: 'z-collection', zoneType: 'collection', label: '수거함', xM: 1.0, yM: 0.2, wM: 1.2, hM: 0.6 },
    { zoneId: 'z-proctor', zoneType: 'proctor', label: '감독관', xM: round2(widthM * 0.7 + 0.15), yM: 0.25, wM: 0.8, hM: 0.35 },
  ];
}

/** 좌석 수로 사이 간격이 겹치는지 대략 확인 (책상끼리 닿으면 경고) */
export function seatsOverlap(seats: Seat[]): boolean {
  for (let i = 0; i < seats.length; i++) {
    for (let j = i + 1; j < seats.length; j++) {
      if (Math.abs(seats[i].posXM - seats[j].posXM) < DESK_W && Math.abs(seats[i].posYM - seats[j].posYM) < DESK_D) return true;
    }
  }
  return false;
}

export function nearestSeat(seats: Seat[], x: number, y: number): Seat | null {
  let best: Seat | null = null;
  let bestD = Infinity;
  for (const s of seats) {
    const d = (s.posXM - x) ** 2 + (s.posYM - y) ** 2;
    if (d < bestD) {
      bestD = d;
      best = s;
    }
  }
  return best;
}
