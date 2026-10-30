import type { Seat, WallSegment, Zone } from '../../api/types';
import { DESK_D, DESK_FORWARD, DESK_H, DESK_W, groupRows, round2, seatLabel } from '../grid';
import { DESK_MAX_AREA, expandAutoSeats, median } from './autoSeats';
import type { ScanConfidence, ScanObject, ScanResult, ScanSurface } from './types';

export { DESK_MAX_AREA };

/** 칠판 쪽 벽이 정렬된 평면도에서 어느 쪽인지 */
export type Front = 'top' | 'bottom' | 'left' | 'right';

/**
 * 물체가 배치에서 맡는 역할.
 * seat: 좌석 / fixed: 건드릴 수 없는 고정 구역 / obstacle: 장애물 / none: 평면도에 그리기만 (좌석 책상에 딸린 의자 등)
 */
export type ObjectRole = 'seat' | 'fixed' | 'obstacle' | 'none';

/** desk: 책상 하나 = 좌석 하나 / chair: 붙은 큰 테이블의 의자 하나 = 좌석 하나 */
export type SeatBasis = 'desk' | 'chair';

/** 스캔 물체 종류 한글 이름 */
export const CATEGORY_LABEL: Record<string, string> = {
  table: '책상',
  chair: '의자',
  storage: '사물함',
  lectern: '교탁',
  other: '기타',
  television: 'TV·칠판',
  refrigerator: '냉장고',
  sofa: '소파',
  sink: '싱크대',
  stove: '난로',
  oven: '오븐',
  bed: '침대',
  fireplace: '벽난로',
  stairs: '계단',
};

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
  /** 기타 물체에 사용자가 붙인 이름 */
  name?: string;
  cx: number;
  cy: number;
  corners: Pt[];
  confidence: ScanConfidence;
  parentId: string | null;
  /** 자동으로 만든 조각·책상이면 종류 (ScanObject.auto) */
  auto?: ScanObject['auto'];
  sourceId?: string;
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
  /** 바닥의 세로 좌표 (스캐너 원점 기준). 높이 계산의 기준 */
  floorY: number;
}

/** 스캔 사진 마커로 찾은 센서 위치 (교실 좌표) */
export interface ScanSensor {
  /** 마커 번호 = 센서 노드 번호 */
  sensorNodeId: number;
  posXM: number;
  posYM: number;
  /** 바닥에서 높이 (m) */
  heightM: number;
  spreadCm: number;
}

export interface TwinDraft {
  source: 'scan';
  front: Front;
  /** TV(칠판) 위치로 front 를 정했으면 true. 직접 지정했거나 TV 가 없으면 false */
  frontDetected: boolean;
  room: { widthM: number; depthM: number; heightM: number };
  seatBasis: SeatBasis | 'none';
  seats: ScanSeat[];
  /** 좌석 책상 표시 크기. 좌석 책상들의 중앙값을 5cm 단위로 */
  desk: { wM: number; dM: number; hM: number };
  /** 문·창문(door·window), 건드릴 수 없는 큰 테이블 묶음(fixed), 장애물(obstacle) */
  zones: Zone[];
  walls: WallSegment[];
  /** 화면에 그대로 보여줄 주의 문구 */
  warnings: string[];
  plan: { walls: PlanSegment[]; doors: PlanSegment[]; windows: PlanSegment[]; objects: PlanObject[] };
  /** 스캔 사진 마커로 찾은 센서. 마커를 찾지 않았으면 빈 배열 */
  sensors: ScanSensor[];
  frame: TwinFrame;
}

export interface ToTwinOptions {
  /** 'auto' 면 TV 가 붙은 벽을 칠판 쪽으로 본다. 기본 auto */
  front?: Front | 'auto';
  /**
   * 기본 auto: 큰 테이블을 의자마다 나누고 책상 없는 의자 앞에 책상을 만든 뒤(autoSeats.ts),
   * 1인용 책상이 2개 이상이면 desk, 아니면 chair
   */
  seatBasis?: SeatBasis | 'auto';
  /** auto 일 때 자동 나누기·책상 만들기를 할지. 이미 해 둔 스캔(buildTwin)이면 false. 기본 true */
  autoSeats?: boolean;
  /** 물체 id 별 역할 지정. 자동 판정보다 우선한다 */
  roles?: Record<string, ObjectRole>;
}

type Placed<T> = T & { cx: number; cy: number; yaw: number };

const round05 = (v: number) => Math.round(v * 20) / 20;
/** 센서 마커가 벽 밖으로 이만큼(m)까지 나가도 벽에 붙은 것으로 본다 (스캔 벽 위치 오차) */
const MARKER_MARGIN = 0.3;

/**
 * 책상 방향을 교실 축 기준 (-45, 45] 도로 정규화한다.
 * 사각형은 180° 돌려도 같고, 90° 돌리면 가로·세로가 바뀐다. 스캐너가 축을 어느 쪽으로 잡았든 같은 책상이 같은 값이 되게 한다.
 */
function normalizeDesk(yaw: number, w: number, d: number): { deg: number; w: number; d: number } {
  let deg = (((yaw * 180) / Math.PI) % 180 + 180) % 180;
  if (deg > 90) deg -= 180;
  if (deg > 45) return { deg: Math.round((deg - 90) * 10) / 10, w: d, d: w };
  if (deg <= -45) return { deg: Math.round((deg + 90) * 10) / 10, w: d, d: w };
  return { deg: Math.round(deg * 10) / 10, w, d };
}

/** 좌석 책상 크기 중앙값. 학생 책상으로 보기 어려운 값이면 표준 크기 */
function deskSize(desks: { w: number; d: number; h: number }[]): { wM: number; dM: number; hM: number } {
  if (desks.length === 0) return { wM: DESK_W, dM: DESK_D, hM: DESK_H };
  const wM = round05(median(desks.map((t) => t.w)));
  const dM = round05(median(desks.map((t) => t.d)));
  const hM = round05(median(desks.map((t) => t.h)));
  return {
    ...(wM >= 0.4 && wM <= 1.2 && dM >= 0.3 && dM <= 0.9 ? { wM, dM } : { wM: DESK_W, dM: DESK_D }),
    hM: hM >= 0.55 && hM <= 1.0 ? hM : DESK_H,
  };
}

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
 * 좌석 기준이 auto 면 그 전에 큰 테이블 나누기·책상 없는 의자 앞 책상 만들기를 한다
 */
export function scanToTwin(input: ScanResult, options: ToTwinOptions = {}): TwinDraft {
  const warnings: string[] = [];
  const roles = options.roles ?? {};
  const isAuto = !options.seatBasis || options.seatBasis === 'auto';
  const scan = isAuto && options.autoSeats !== false ? expandAutoSeats(input) : input;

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

  // 바닥 = 벽 아래 끝 중 가장 낮은 곳. 예전에 저장한 스캔처럼 세로 좌표가 없으면 0
  const wallBottoms = scan.walls.filter((w) => w.yCenter !== undefined).map((w) => w.yCenter! - w.height / 2);
  const floorY = wallBottoms.length ? Math.min(...wallBottoms) : 0;
  /** 바닥에서 물체 아래 끝까지 높이. 세로 좌표가 없으면 fallback */
  const elevation = (yCenter: number | undefined, h: number, fallback = 0) =>
    yCenter === undefined ? fallback : round2(Math.max(0, yCenter - h / 2 - floorY));
  const frame: TwinFrame = { baseYaw, minX, minY, W: maxX - minX, D: maxY - minY, front, floorY };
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
      // 나누고 남은 부분은 앉을 의자가 없는 테이블
      if (o.auto === 'rest') return 'fixed';
      if (basis === 'desk') return o.auto || o.w * o.d <= DESK_MAX_AREA ? 'seat' : 'fixed';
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
      name: o.name,
      cx: o.cx,
      cy: o.cy,
      corners: rectCorners(o.cx, o.cy, o.w, o.d, o.yaw),
      confidence: o.confidence,
      parentId: o.parentId,
      auto: o.auto,
      sourceId: o.sourceId,
      autoRole: auto,
      role: roles[o.id] ?? auto,
    };
  });
  const roleOf = new Map(planObjects.map((p) => [p.id, p.role]));

  const seatPoints = objects.filter((o) => roleOf.get(o.id) === 'seat');
  const seatBasis: TwinDraft['seatBasis'] = seatPoints.length === 0 ? 'none' : basis;
  if (seatBasis === 'none') warnings.push('좌석이 없어요. 책상을 좌석으로 지정하거나 책상을 추가해 주세요');
  else if (seatBasis === 'chair') warnings.push('책상이 붙어 있어 의자 위치로 좌석을 잡았어요. 큰 테이블을 나누거나, 가능하면 책상을 떼고 다시 스캔해 주세요');
  const splitTables = new Set(objects.filter((o) => o.auto === 'split').map((o) => o.sourceId)).size;
  const madeDesks = objects.filter((o) => o.auto === 'chair').length;
  if (splitTables > 0) warnings.push(`붙은 테이블 ${splitTables}개를 의자 위치에 맞춰 나눴어요. 점선 책상이 맞는지 확인해 주세요`);
  if (madeDesks > 0) warnings.push(`책상이 안 보이는 의자 ${madeDesks}개 앞에 책상을 만들었어요. 점선 책상이 맞는지 확인해 주세요`);

  // 의자로 잡은 좌석은 딸린 테이블 방향을, 딸린 테이블이 없으면 의자 방향을 따른다
  const tableById = new Map(tables.map((t) => [t.id, t]));
  const seatDesk = (p: Placed<ScanObject>) => {
    const t = p.category === 'table' ? p : tableById.get(p.parentId ?? '');
    return t ? { ...normalizeDesk(t.yaw, t.w, t.d), h: t.h } : { ...normalizeDesk(p.yaw, DESK_W, DESK_D), h: DESK_H };
  };
  const desk = deskSize(seatPoints.filter((p) => p.category === 'table').map(seatDesk));
  // 좌석 좌표 = 책상+의자 세트 중심. 책상이면 책상 중심에서 뒤로 옮기고, 의자로 잡은 좌석은 의자 위치 그대로
  const seatPos = new Map(
    seatPoints.map((p) => {
      if (p.category !== 'table') return [p.id, { x: p.cx, y: p.cy }];
      const rad = (seatDesk(p).deg * Math.PI) / 180;
      return [p.id, { x: p.cx - Math.sin(rad) * DESK_FORWARD, y: p.cy + Math.cos(rad) * DESK_FORWARD }];
    }),
  );
  const rows = groupRows(seatPoints, (p) => seatPos.get(p.id)!.y, desk.dM);
  const seats: ScanSeat[] = rows.flatMap((row, ri) =>
    [...row]
      .sort((a, b) => seatPos.get(a.id)!.x - seatPos.get(b.id)!.x)
      .map((p, ci) => ({
        seatId: `scan-${p.id}`,
        label: seatLabel(ri + 1, ci + 1),
        posXM: round2(seatPos.get(p.id)!.x),
        posYM: round2(seatPos.get(p.id)!.y),
        rowNo: ri + 1,
        colNo: ci + 1,
        rotDeg: seatDesk(p).deg,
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
      const heightM = round2(Math.max(...members.map((o) => o.h)));
      return { zoneId: `fixed-${t.id}`, zoneType: 'fixed', label: '고정 구역', ...boundingRect(pts), zM: 0, heightM };
    });

  const surfaceRect = (s: ScanSurface) => {
    const seg = segment(s);
    return boundingRect([seg.a, seg.b]);
  };
  const doorZones: Zone[] = scan.doors.map((d) => ({
    zoneId: `door-${d.id}`,
    zoneType: 'door',
    label: '문',
    ...surfaceRect(d),
    zM: elevation(d.yCenter, d.height),
    heightM: round2(d.height),
  }));
  // 창턱 높이를 모르면 보통 교실 창턱 0.9m
  const windowZones: Zone[] = scan.windows.map((w) => ({
    zoneId: `window-${w.id}`,
    zoneType: 'window',
    label: '창문',
    ...surfaceRect(w),
    zM: elevation(w.yCenter, w.height, 0.9),
    heightM: round2(w.height),
  }));
  const obstacleZones: Zone[] = objects
    .filter((o) => roleOf.get(o.id) === 'obstacle')
    .map((o) => ({
      zoneId: `obstacle-${o.id}`,
      zoneType: 'obstacle',
      label: o.name || (CATEGORY_LABEL[o.category] ?? o.category),
      ...boundingRect(rectCorners(o.cx, o.cy, o.w, o.d, o.yaw)),
      zM: elevation(o.yCenter, o.h),
      heightM: round2(o.h),
    }));
  const planWalls = scan.walls.map(segment);

  // 센서 마커: 3D (x, 세로 y, z) → 바닥 평면 (x, z) 를 물체와 같은 변환으로. 교실 밖이면 다른 물건에 붙은 마커로 보고 뺀다
  const sensors: ScanSensor[] = [];
  for (const m of scan.markers ?? []) {
    const p = place({ cx: m.x, cy: m.z, yaw: 0 });
    if (p.cx < -MARKER_MARGIN || p.cy < -MARKER_MARGIN || p.cx > widthM + MARKER_MARGIN || p.cy > depthM + MARKER_MARGIN) {
      warnings.push(`마커 ${m.id}번이 교실 밖에 있어 센서 위치로 쓰지 않았어요`);
      continue;
    }
    sensors.push({
      sensorNodeId: m.id,
      posXM: round2(Math.min(Math.max(p.cx, 0), widthM)),
      posYM: round2(Math.min(Math.max(p.cy, 0), depthM)),
      heightM: round2(Math.max(0, m.y - floorY)),
      spreadCm: m.spreadCm,
    });
  }

  return {
    source: 'scan',
    front,
    frontDetected,
    room: { widthM: round2(widthM), depthM: round2(depthM), heightM: round2(Math.max(...scan.walls.map((w) => w.height))) },
    seatBasis,
    seats,
    desk,
    zones: [...doorZones, ...windowZones, ...fixedZones, ...obstacleZones],
    walls: planWalls.map((w) => ({ x1: round2(w.a[0]), y1: round2(w.a[1]), x2: round2(w.b[0]), y2: round2(w.b[1]) })),
    warnings,
    plan: { walls: planWalls, doors: scan.doors.map(segment), windows: scan.windows.map(segment), objects: planObjects },
    sensors,
    frame,
  };
}
