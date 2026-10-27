import type { Seat, Zone } from '../../api/types';
import { round2, seatLabel } from '../grid';
import type { ScanConfidence, ScanObject, ScanResult, ScanSurface } from './types';

/** 칠판 쪽 벽이 정렬된 평면도에서 어느 쪽인지 */
export type Front = 'top' | 'bottom' | 'left' | 'right';

/**
 * 물체가 배치에서 맡는 역할.
 * seat: 좌석 / fixed: 건드릴 수 없는 고정 구역 / obstacle: 장애물 / none: 평면도에 그리기만 (좌석 책상에 딸린 의자 등)
 */
export type ObjectRole = 'seat' | 'fixed' | 'obstacle' | 'none';

/** desk: 책상 하나 = 좌석 하나 / chair: 붙은 큰 테이블의 의자 하나 = 좌석 하나 */
export type SeatBasis = 'desk' | 'chair';

/** 1인용 책상으로 보는 최대 상판 면적 (m²). 학생 책상 ~0.4, 1인 사무용 ~0.7 */
export const DESK_MAX_AREA = 0.9;
/** 좌석 y 가 이 안쪽으로 비슷하면 같은 행 (m) */
const ROW_TOLERANCE = 0.35;

export type Pt = [number, number];

export interface ScanSeat extends Seat {
  /** 좌석 근거가 된 책상(또는 의자) 스캔 id */
  sourceObjectId: string;
  confidence: ScanConfidence;
}

export interface TwinRect {
  xM: number;
  yM: number;
  wM: number;
  hM: number;
}

/** 확인 화면 평면도용 선분 (벽·문·창문) */
export interface PlanSegment {
  id: string;
  a: Pt;
  b: Pt;
  /** 이 벽을 칠판 쪽으로 지정할 때 쓸 front 값 */
  side: Front;
}

/** 확인 화면 평면도용 물체 */
export interface PlanObject {
  id: string;
  category: string;
  cx: number;
  cy: number;
  corners: Pt[];
  confidence: ScanConfidence;
  parentId: string | null;
  /** 자동 판정 역할 */
  autoRole: ObjectRole;
  /** 사용자 지정까지 반영한 최종 역할 */
  role: ObjectRole;
}

/** 스캔 좌표 ↔ 교실 좌표 변환에 필요한 값. 사용자가 추가한 물체를 스캔 좌표로 되돌릴 때 쓴다 */
export interface TwinFrame {
  baseYaw: number;
  minX: number;
  minY: number;
  /** 축 정렬 후 front 적용 전 가로·세로 */
  W: number;
  D: number;
  front: Front;
}

export interface TwinDraft {
  source: 'scan';
  front: Front;
  /** TV(칠판) 위치로 front 를 정했으면 true. 직접 지정했거나 TV 가 없으면 false */
  frontDetected: boolean;
  room: { widthM: number; depthM: number; heightM: number };
  seatBasis: SeatBasis | 'none';
  seats: ScanSeat[];
  /** 문(door)과 건드릴 수 없는 큰 테이블 묶음(fixed) */
  zones: Zone[];
  windows: TwinRect[];
  /** 장애물 역할 물체 (수납장, TV 등) */
  obstacles: (TwinRect & { category: string; sourceObjectId: string })[];
  /** 화면에 그대로 보여줄 주의 문구 */
  warnings: string[];
  plan: { walls: PlanSegment[]; doors: PlanSegment[]; windows: PlanSegment[]; objects: PlanObject[] };
  frame: TwinFrame;
}

export interface ToTwinOptions {
  /** 'auto' 면 TV 가 붙은 벽을 칠판 쪽으로 본다. 기본 auto */
  front?: Front | 'auto';
  /** 기본 auto: 1인용 책상이 2개 이상이면 desk, 아니면 chair */
  seatBasis?: SeatBasis | 'auto';
  /** 물체 id 별 역할 지정. 자동 판정보다 우선한다 */
  roles?: Record<string, ObjectRole>;
}

type Placed<T> = T & { cx: number; cy: number; yaw: number };

export function rectCorners(cx: number, cy: number, w: number, d: number, yaw: number): Pt[] {
  const c = Math.cos(yaw);
  const s = Math.sin(yaw);
  return (
    [
      [-w / 2, -d / 2],
      [w / 2, -d / 2],
      [w / 2, d / 2],
      [-w / 2, d / 2],
    ] as Pt[]
  ).map(([dx, dy]) => [cx + dx * c - dy * s, cy + dx * s + dy * c]);
}

function surfaceEnds(s: { cx: number; cy: number; length: number; yaw: number }): [Pt, Pt] {
  const c = Math.cos(s.yaw);
  const n = Math.sin(s.yaw);
  return [
    [s.cx - (c * s.length) / 2, s.cy - (n * s.length) / 2],
    [s.cx + (c * s.length) / 2, s.cy + (n * s.length) / 2],
  ];
}

function boundingRect(pts: Pt[]): TwinRect {
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs);
  const y0 = Math.min(...ys);
  return { xM: round2(x0), yM: round2(y0), wM: round2(Math.max(...xs) - x0), hM: round2(Math.max(...ys) - y0) };
}

const YAW_OFFSET: Record<Front, number> = { top: 0, bottom: Math.PI, left: Math.PI / 2, right: -Math.PI / 2 };

/** 축 정렬 좌표 → 교실 좌표 (칠판 쪽이 y=0) */
function alignedToRoom(f: TwinFrame, x: number, y: number): Pt {
  const lx = x - f.minX;
  const ly = y - f.minY;
  if (f.front === 'top') return [lx, ly];
  if (f.front === 'bottom') return [f.W - lx, f.D - ly];
  if (f.front === 'left') return [f.D - ly, lx];
  return [ly, f.W - lx];
}

/** 교실 좌표 → 스캔 원본 좌표. 교실 축과 나란한 물체의 스캔 yaw 도 같이 준다 */
export function roomToScan(f: TwinFrame, x: number, y: number): { cx: number; cy: number; yaw: number } {
  const [lx, ly] = f.front === 'top' ? [x, y] : f.front === 'bottom' ? [f.W - x, f.D - y] : f.front === 'left' ? [y, f.D - x] : [f.W - y, x];
  const ax = lx + f.minX;
  const ay = ly + f.minY;
  const c = Math.cos(f.baseYaw);
  const s = Math.sin(f.baseYaw);
  return { cx: ax * c - ay * s, cy: ax * s + ay * c, yaw: f.baseYaw - YAW_OFFSET[f.front] };
}

/** 축 정렬 좌표의 한 점이 교실 네 변 중 어디에 가장 가까운지 */
function nearestSide(x: number, y: number, minX: number, maxX: number, minY: number, maxY: number): Front {
  const gaps: [Front, number][] = [
    ['top', y - minY],
    ['bottom', maxY - y],
    ['left', x - minX],
    ['right', maxX - x],
  ];
  return gaps.reduce((a, b) => (b[1] < a[1] ? b : a))[0];
}

/**
 * 공통 스캔 결과 → 트윈 배치 초안.
 * 1) 가장 긴 벽 방향으로 회전해 벽을 축에 맞춘다
 * 2) 벽 끝점으로 교실 범위를 잡고, 칠판 쪽 벽이 y=0, 왼쪽 앞 모서리가 (0,0)이 되게 옮긴다
 * 3) 물체마다 역할(좌석·고정 구역·장애물)을 정하고 좌석 번호를 매긴다
 */
export function scanToTwin(scan: ScanResult, options: ToTwinOptions = {}): TwinDraft {
  const warnings: string[] = [];
  const roles = options.roles ?? {};

  // 1) 축 정렬
  const longest = scan.walls.reduce((a, b) => (b.length > a.length ? b : a));
  const baseYaw = longest.yaw;
  const rc = Math.cos(-baseYaw);
  const rs = Math.sin(-baseYaw);
  const align = <T extends { cx: number; cy: number; yaw: number }>(it: T): T => ({
    ...it,
    cx: it.cx * rc - it.cy * rs,
    cy: it.cx * rs + it.cy * rc,
    yaw: it.yaw - baseYaw,
  });
  const walls = scan.walls.map(align);

  // 2) 교실 범위
  const ends = walls.flatMap(surfaceEnds);
  const minX = Math.min(...ends.map((p) => p[0]));
  const maxX = Math.max(...ends.map((p) => p[0]));
  const minY = Math.min(...ends.map((p) => p[1]));
  const maxY = Math.max(...ends.map((p) => p[1]));
  const side = (x: number, y: number) => nearestSide(x, y, minX, maxX, minY, maxY);

  let front: Front = options.front && options.front !== 'auto' ? options.front : 'top';
  let frontDetected = false;
  if (!options.front || options.front === 'auto') {
    const tv = scan.objects.find((o) => o.category === 'television');
    if (tv) {
      const t = align(tv);
      front = side(t.cx, t.cy);
      frontDetected = true;
    } else {
      warnings.push('칠판(TV)이 인식되지 않아 칠판 방향을 위쪽으로 가정했어요. 칠판 쪽 벽을 눌러 바꿔 주세요');
    }
  }

  const frame: TwinFrame = { baseYaw, minX, minY, W: maxX - minX, D: maxY - minY, front };
  const place = <T extends { cx: number; cy: number; yaw: number }>(it: T): Placed<T> => {
    const a = align(it);
    const [cx, cy] = alignedToRoom(frame, a.cx, a.cy);
    return { ...a, cx, cy, yaw: a.yaw + YAW_OFFSET[front] };
  };
  const segment = (s: ScanSurface): PlanSegment => {
    const a = align(s);
    const [p, q] = surfaceEnds(a);
    return { id: s.id, a: alignedToRoom(frame, ...p), b: alignedToRoom(frame, ...q), side: side(a.cx, a.cy) };
  };

  const [widthM, depthM] = front === 'top' || front === 'bottom' ? [frame.W, frame.D] : [frame.D, frame.W];
  const objects = scan.objects.map(place);
  const tables = objects.filter((o) => o.category === 'table');
  const chairs = objects.filter((o) => o.category === 'chair');

  // 3) 자동 역할
  const desks = tables.filter((t) => t.w * t.d <= DESK_MAX_AREA);
  const biggest = tables.length ? tables.reduce((a, b) => (b.w * b.d > a.w * a.d ? b : a)) : null;
  const basis: SeatBasis =
    options.seatBasis && options.seatBasis !== 'auto' ? options.seatBasis : desks.length >= 2 || !biggest ? 'desk' : 'chair';
  const autoRole = (o: Placed<ScanObject>): ObjectRole => {
    if (o.category === 'table') {
      if (basis === 'desk') return o.w * o.d <= DESK_MAX_AREA ? 'seat' : 'fixed';
      return o.id === biggest?.id ? 'none' : 'fixed';
    }
    if (o.category === 'chair') return basis === 'chair' && biggest && o.parentId === biggest.id ? 'seat' : 'none';
    return 'obstacle';
  };
  const planObjects: PlanObject[] = objects.map((o) => {
    const auto = autoRole(o);
    return {
      id: o.id,
      category: o.category,
      cx: o.cx,
      cy: o.cy,
      corners: rectCorners(o.cx, o.cy, o.w, o.d, o.yaw),
      confidence: o.confidence,
      parentId: o.parentId,
      autoRole: auto,
      role: roles[o.id] ?? auto,
    };
  });
  const roleOf = new Map(planObjects.map((p) => [p.id, p.role]));

  const seatPoints = objects.filter((o) => roleOf.get(o.id) === 'seat');
  const seatBasis: TwinDraft['seatBasis'] = seatPoints.length === 0 ? 'none' : basis;
  if (seatBasis === 'none') warnings.push('좌석이 없어요. 책상을 좌석으로 지정하거나 책상을 추가해 주세요');
  else if (seatBasis === 'chair') warnings.push('책상이 붙어 있어 의자 위치로 좌석을 잡았어요. 큰 테이블을 나누거나, 가능하면 책상을 떼고 다시 스캔해 주세요');

  const rows: Placed<ScanObject>[][] = [];
  for (const p of [...seatPoints].sort((a, b) => a.cy - b.cy)) {
    const last = rows[rows.length - 1];
    if (last && Math.abs(last[0].cy - p.cy) < ROW_TOLERANCE) last.push(p);
    else rows.push([p]);
  }
  const seats: ScanSeat[] = rows.flatMap((row, ri) =>
    [...row]
      .sort((a, b) => a.cx - b.cx)
      .map((p, ci) => ({
        seatId: `scan-${p.id}`,
        label: seatLabel(ri + 1, ci + 1),
        posXM: round2(p.cx),
        posYM: round2(p.cy),
        rowNo: ri + 1,
        colNo: ci + 1,
        sourceObjectId: p.id,
        confidence: p.confidence,
      })),
  );

  // 고정 구역: 물체(+ 테이블이면 딸린 의자 중 좌석이 아닌 것)를 감싸는 사각형
  const fixedZones: Zone[] = objects
    .filter((o) => roleOf.get(o.id) === 'fixed')
    .map((t) => {
      const members = [t, ...chairs.filter((c) => c.parentId === t.id && roleOf.get(c.id) !== 'seat')];
      const pts = members.flatMap((o) => rectCorners(o.cx, o.cy, o.w, o.d, o.yaw));
      return { zoneId: `fixed-${t.id}`, zoneType: 'fixed', label: '고정 구역', ...boundingRect(pts) };
    });

  const surfaceRect = (s: ScanSurface) => {
    const seg = segment(s);
    return boundingRect([seg.a, seg.b]);
  };
  const doorZones: Zone[] = scan.doors.map((d) => ({ zoneId: `door-${d.id}`, zoneType: 'door', label: '문', ...surfaceRect(d) }));

  return {
    source: 'scan',
    front,
    frontDetected,
    room: { widthM: round2(widthM), depthM: round2(depthM), heightM: round2(Math.max(...scan.walls.map((w) => w.height))) },
    seatBasis,
    seats,
    zones: [...doorZones, ...fixedZones],
    windows: scan.windows.map(surfaceRect),
    obstacles: objects
      .filter((o) => roleOf.get(o.id) === 'obstacle')
      .map((o) => ({ category: o.category, sourceObjectId: o.id, ...boundingRect(rectCorners(o.cx, o.cy, o.w, o.d, o.yaw)) })),
    warnings,
    plan: { walls: scan.walls.map(segment), doors: scan.doors.map(segment), windows: scan.windows.map(segment), objects: planObjects },
    frame,
  };
}
