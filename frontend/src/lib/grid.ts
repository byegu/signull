import type { MarkerSensor, RoomLayout, ScanLayoutInput, Seat, SensorPlacement, Zone, ZoneType } from '../api/types';

/** 학생 책상 상판 크기 (m, 고사장 실측). 스캔에서 책상 크기를 못 잡았을 때 쓴다 */
export const DESK_W = 0.85;
export const DESK_D = 0.55;
export const DESK_H = 0.75;
/** 스캔이 없을 때 쓰는 천장 높이 (m) */
export const CEILING_H = 2.7;
/** 의자 크기와 책상 뒤 간격 (m) */
export const CHAIR_W = 0.42;
export const CHAIR_D = 0.38;
export const CHAIR_GAP = 0.06;

/**
 * 좌석 = 책상 + 뒤쪽(칠판 반대편) 의자 한 세트. 좌석 좌표는 세트의 중심이다.
 * 시험 보는 사람(글래스)은 대개 책상 뒤쪽 끝과 의자 사이에 있어서, 좌석 좌표가 곧 사람 위치가 된다.
 */
export const seatDepth = (deskD: number) => deskD + CHAIR_GAP + CHAIR_D;
/** 세트 중심에서 책상 중심까지 앞쪽 거리 (m) */
export const DESK_FORWARD = (CHAIR_GAP + CHAIR_D) / 2;

/** 좌석 좌표(세트 중심) 기준 책상·의자 중심. 좌석 회전을 반영한다 */
export function seatParts(s: { posXM: number; posYM: number; rotDeg: number }, deskD: number) {
  const rad = (s.rotDeg * Math.PI) / 180;
  // 좌석 기준 뒤쪽(+y) 거리 → 교실 좌표
  const at = (back: number): [number, number] => [s.posXM - Math.sin(rad) * back, s.posYM + Math.cos(rad) * back];
  return { rad, desk: at(-DESK_FORWARD), chair: at(-DESK_FORWARD + deskD / 2 + CHAIR_GAP + CHAIR_D / 2) };
}

/**
 * 앞뒤로 이웃한 좌석의 y 간격이 책상 깊이 × 이 값보다 작으면 같은 행.
 * 같은 행 책상은 y 범위가 겹치고, 다른 행 사이에는 의자·통로가 있어 간격이 크다.
 */
const ROW_GAP_RATIO = 0.75;

const ROW_LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

export const round2 = (v: number) => Math.round(v * 100) / 100;

export function seatLabel(row: number, col: number) {
  return `${ROW_LETTERS[row - 1] ?? `R${row}`}${col}`;
}

/**
 * y 로 정렬해 앞뒤 이웃 간격이 벌어지는 곳에서 행을 나눈다.
 * 행의 첫 좌석과 비교하면 책상이 조금씩 엇갈린 실제 교실에서 한 행이 둘로 쪼개진다.
 */
export function groupRows<T>(items: T[], y: (t: T) => number, deskD = DESK_D): T[][] {
  const gap = deskD * ROW_GAP_RATIO;
  const rows: T[][] = [];
  let prevY = -Infinity;
  for (const it of [...items].sort((a, b) => y(a) - y(b))) {
    if (rows.length && y(it) - prevY < gap) rows[rows.length - 1].push(it);
    else rows.push([it]);
    prevY = y(it);
  }
  return rows;
}

/** 좌석을 앞→뒤 행(A, B…), 왼→오른 열(1, 2…)로 다시 번호 매긴다 */
export function renumberSeats(seats: Seat[], deskD = DESK_D): Seat[] {
  return groupRows(seats, (s) => s.posYM, deskD).flatMap((row, ri) =>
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
    // 5개 이상(팀 합의: 6개까지): 5=왼벽 가운데 6=오른벽 가운데 7=앞벽 가운데 8=뒷벽 가운데
    [inset, depthM / 2],
    [widthM - inset, depthM / 2],
    [widthM / 2, inset],
    [widthM / 2, depthM - inset],
  ];
  return nodeIds.slice(0, corners.length).map((id, i) => ({
    sensorNodeId: id,
    anchorNo: i + 1,
    posXM: round2(corners[i][0]),
    posYM: round2(corners[i][1]),
    heightM: 2.0,
  }));
}

/**
 * 스캔·영상 등록 입력 → 고사실 배치. 수거함·감독관 구역은 기본 자리, 센서는 마커로 찾은 위치(없으면 네 모서리)
 */
export function scanLayout(input: ScanLayoutInput, sensorNodeIds: number[], versionNo: number): RoomLayout {
  return {
    roomLayoutId: 1,
    versionNo,
    source: 'scan',
    deskWM: input.deskWM,
    deskDM: input.deskDM,
    deskHM: input.deskHM,
    heightM: input.heightM,
    walls: input.walls,
    seats: input.seats,
    zones: [...input.zones, ...defaultZones(input.widthM, input.depthM, input.seats, input.zones, input.deskWM, input.deskDM)],
    sensors: withMarkerSensors(defaultSensorPlacements(input.widthM, input.depthM, sensorNodeIds), input.sensors),
  };
}

/** 기본 배치 위에 스캔 마커로 찾은 센서 위치를 덮어쓴다. 번호(anchorNo)는 기본 배치 것을 둔다 */
export function withMarkerSensors(base: SensorPlacement[], found: MarkerSensor[] = []): SensorPlacement[] {
  return base.map((s) => {
    const f = found.find((m) => m.sensorNodeId === s.sensorNodeId);
    return f ? { ...s, posXM: f.posXM, posYM: f.posYM, heightM: f.heightM } : s;
  });
}

type Rect = { xM: number; yM: number; wM: number; hM: number };

const overlaps = (a: Rect, b: Rect) => a.xM < b.xM + b.wM && b.xM < a.xM + a.wM && a.yM < b.yM + b.hM && b.yM < a.yM + a.hM;

/** 앞쪽(칠판 쪽)부터 훑어서 막힌 곳과 겹치지 않는 첫 자리. 없으면 첫 후보 */
function firstFree(w: number, h: number, xs: number[], ys: number[], blocked: Rect[]): Rect {
  for (const y of ys) for (const x of xs) {
    const r = { xM: round2(x), yM: round2(y), wM: w, hM: h };
    if (!blocked.some((b) => overlaps(r, b))) return r;
  }
  return { xM: round2(xs[0]), yM: round2(ys[0]), wM: w, hM: h };
}

/**
 * 수거함·감독관 기본 위치. 감독관이 다음 단계에서 옮긴다.
 * 수거함은 앞쪽 왼편부터, 감독관은 칠판 오른쪽 끝부터 찾되 좌석·고정 구역·장애물·문과 겹치지 않는 곳에 둔다.
 */
export function defaultZones(widthM: number, depthM: number, seats: Seat[] = [], zones: Zone[] = [], deskW = DESK_W, deskD = DESK_D): Zone[] {
  const blocked: Rect[] = [
    ...seats.map((s) => ({ xM: s.posXM - deskW / 2, yM: s.posYM - seatDepth(deskD) / 2, wM: deskW, hM: seatDepth(deskD) })),
    ...zones.map((z) => ({ xM: z.xM - 0.1, yM: z.yM - 0.1, wM: z.wM + 0.2, hM: z.hM + 0.2 })),
  ];
  const ys = [0.2, 0.9, 1.6].filter((y) => y < depthM - 1);
  const step = (from: number, to: number) => Array.from({ length: Math.max(1, Math.floor(Math.abs(to - from) / 0.1) + 1) }, (_, i) => from + Math.sign(to - from) * i * 0.1);
  const collection = firstFree(1.2, 0.6, step(1.0, widthM - 1.5), ys, blocked);
  const proctor = firstFree(0.8, 0.35, step(widthM * 0.7 + 0.15, 0.3).filter((x) => x <= widthM - 1.1), ys, [...blocked, collection]);
  return [
    { zoneId: 'z-collection', zoneType: 'collection', label: '수거함', ...collection },
    { zoneId: 'z-proctor', zoneType: 'proctor', label: '감독관', ...proctor },
  ];
}

/** 좌석을 놓으면 안 되는 구역 */
const BLOCKING: ZoneType[] = ['fixed', 'obstacle'];

/**
 * 겹치는 좌석 id. 회전은 무시하고 축에 나란한 사각형으로 대략 본다.
 * - 좌석끼리: 책상+의자 세트 전체로 본다
 * - 고정 구역·장애물: 책상만 본다. 의자는 밀어 넣거나 빼서 옆 구역에 걸쳐 있는 일이 흔하다
 */
export function seatConflicts(seats: Seat[], zones: Zone[], deskW: number, deskD: number): Set<string> {
  const depth = seatDepth(deskD);
  const bad = new Set<string>();
  for (let i = 0; i < seats.length; i++) {
    for (let j = i + 1; j < seats.length; j++) {
      if (Math.abs(seats[i].posXM - seats[j].posXM) < deskW && Math.abs(seats[i].posYM - seats[j].posYM) < depth) {
        bad.add(seats[i].seatId);
        bad.add(seats[j].seatId);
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
    if (hit) bad.add(s.seatId);
  }
  return bad;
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
