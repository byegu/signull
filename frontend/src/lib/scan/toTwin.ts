import type { Seat, Zone } from '../../api/types';
import { round2, seatLabel } from '../grid';
import type { ScanConfidence, ScanObject, ScanResult, ScanSurface } from './types';

/** 칠판 쪽 벽이 정렬된 평면도에서 어느 쪽인지 */
export type Front = 'top' | 'bottom' | 'left' | 'right';

/** 1인용 책상으로 보는 최대 상판 면적 (m²). 학생 책상 ~0.4, 1인 사무용 ~0.7 */
export const DESK_MAX_AREA = 0.9;
/** 좌석 y 가 이 안쪽으로 비슷하면 같은 행 (m) */
const ROW_TOLERANCE = 0.35;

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

export interface TwinDraft {
  source: 'scan';
  front: Front;
  /** TV(칠판) 위치로 front 를 정했으면 true. 직접 지정했거나 TV 가 없으면 false */
  frontDetected: boolean;
  room: { widthM: number; depthM: number; heightM: number };
  /** desk: 책상 하나 = 좌석 하나 / chair: 붙은 큰 테이블의 의자 하나 = 좌석 하나 */
  seatBasis: 'desk' | 'chair' | 'none';
  seats: ScanSeat[];
  /** 문(door)과 건드릴 수 없는 큰 테이블 묶음(fixed) */
  zones: Zone[];
  windows: TwinRect[];
  /** 책상·의자 외 물체 (수납장, TV 등) */
  obstacles: (TwinRect & { category: string; sourceObjectId: string })[];
  /** 화면에 그대로 보여줄 주의 문구 */
  warnings: string[];
}

export interface ToTwinOptions {
  /** 'auto' 면 TV 가 붙은 벽을 칠판 쪽으로 본다. 기본 auto */
  front?: Front | 'auto';
}

type Placed<T> = T & { cx: number; cy: number; yaw: number };
type Pt = [number, number];

function rectCorners(cx: number, cy: number, w: number, d: number, yaw: number): Pt[] {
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

function surfaceEnds(s: { cx: number; cy: number; length: number; yaw: number }): Pt[] {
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

/**
 * 공통 스캔 결과 → 트윈 배치 초안.
 * 1) 가장 긴 벽 방향으로 회전해 벽을 축에 맞춘다
 * 2) 벽 끝점으로 교실 범위를 잡고, 칠판 쪽 벽이 y=0, 왼쪽 앞 모서리가 (0,0)이 되게 옮긴다
 * 3) 책상(또는 의자)으로 좌석을, 나머지 큰 테이블로 고정 구역을 만든다
 */
export function scanToTwin(scan: ScanResult, options: ToTwinOptions = {}): TwinDraft {
  const warnings: string[] = [];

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
  const W = maxX - minX;
  const D = maxY - minY;

  let front: Front = options.front && options.front !== 'auto' ? options.front : 'top';
  let frontDetected = false;
  if (!options.front || options.front === 'auto') {
    const tv = scan.objects.find((o) => o.category === 'television');
    if (tv) {
      const t = align(tv);
      const gaps: [Front, number][] = [
        ['top', t.cy - minY],
        ['bottom', maxY - t.cy],
        ['left', t.cx - minX],
        ['right', maxX - t.cx],
      ];
      front = gaps.reduce((a, b) => (b[1] < a[1] ? b : a))[0];
      frontDetected = true;
    } else {
      warnings.push('칠판(TV)이 인식되지 않아 칠판 방향을 위쪽으로 가정했어요. 확인 화면에서 바꿔 주세요');
    }
  }

  const toRoom = (x: number, y: number): Pt => {
    const lx = x - minX;
    const ly = y - minY;
    if (front === 'top') return [lx, ly];
    if (front === 'bottom') return [W - lx, D - ly];
    if (front === 'left') return [D - ly, lx];
    return [ly, W - lx];
  };
  const yawOffset = { top: 0, bottom: Math.PI, left: Math.PI / 2, right: -Math.PI / 2 }[front];
  const place = <T extends { cx: number; cy: number; yaw: number }>(it: T): Placed<T> => {
    const a = align(it);
    const [cx, cy] = toRoom(a.cx, a.cy);
    return { ...a, cx, cy, yaw: a.yaw + yawOffset };
  };

  const [widthM, depthM] = front === 'top' || front === 'bottom' ? [W, D] : [D, W];
  const objects = scan.objects.map(place);
  const tables = objects.filter((o) => o.category === 'table');
  const chairs = objects.filter((o) => o.category === 'chair');

  // 3) 좌석
  let seatBasis: TwinDraft['seatBasis'] = 'none';
  let seatPoints: Placed<ScanObject>[] = [];
  let seatTableIds = new Set<string>();
  const desks = tables.filter((t) => t.w * t.d <= DESK_MAX_AREA);
  if (desks.length >= 2) {
    seatBasis = 'desk';
    seatPoints = desks;
    seatTableIds = new Set(desks.map((t) => t.id));
  } else if (tables.length > 0) {
    // 책상이 붙어서 큰 테이블 하나로 합쳐진 경우: 거기 딸린 의자가 좌석
    const biggest = tables.reduce((a, b) => (b.w * b.d > a.w * a.d ? b : a));
    seatPoints = chairs.filter((c) => c.parentId === biggest.id);
    seatTableIds = new Set([biggest.id]);
    if (seatPoints.length > 0) seatBasis = 'chair';
  }
  if (seatBasis === 'none') warnings.push('책상이 인식되지 않았어요. 확인 화면에서 좌석을 직접 추가해 주세요');
  else if (seatBasis === 'chair') warnings.push('책상이 붙어 있어 의자 위치로 좌석을 잡았어요. 가능하면 책상을 떼고 다시 스캔해 주세요');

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

  // 나머지 테이블은 건드릴 수 없는 고정 구역: 테이블 + 딸린 의자를 감싸는 사각형
  const fixedZones: Zone[] = tables
    .filter((t) => !seatTableIds.has(t.id))
    .map((t) => {
      const pts = [t, ...chairs.filter((c) => c.parentId === t.id)].flatMap((o) => rectCorners(o.cx, o.cy, o.w, o.d, o.yaw));
      return { zoneId: `fixed-${t.id}`, zoneType: 'fixed', label: '고정 구역', ...boundingRect(pts) };
    });

  const surfaceRect = (s: ScanSurface) => {
    const p = place(s);
    return boundingRect(surfaceEnds(p));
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
      .filter((o) => o.category !== 'table' && o.category !== 'chair')
      .map((o) => ({ category: o.category, sourceObjectId: o.id, ...boundingRect(rectCorners(o.cx, o.cy, o.w, o.d, o.yaw)) })),
    warnings,
  };
}
