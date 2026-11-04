import { DESK_D, DESK_H, DESK_W } from '../grid';
import type { ScanObject, ScanResult } from './types';

/**
 * 스캔에서 빠지는 좌석을 자동으로 채운다.
 * - 붙은 책상이 큰 테이블 하나로 잡히면, 딸린 의자(parentId)마다 의자 쪽 가장자리에 1인용 조각을 만든다
 * - 책상판이 붙은 일체형 의자처럼 책상 없이 의자만 잡히면, 의자 앞에 책상을 만든다
 * 거리·크기는 같은 스캔에서 책상·의자가 둘 다 잡힌 쌍의 중앙값을 쓴다.
 * 좌표는 스캔 원본 바닥 평면 그대로다. 의자 앞(+z)은 rectCorners 의 세로(d) 방향과 같다.
 */

/** 1인용 책상으로 보는 최대 상판 면적 (m²). 학생 책상 ~0.4, 1인 사무용 ~0.7 */
export const DESK_MAX_AREA = 0.9;
/** 의자 중심끼리 이보다 가까우면 같은 의자를 두 번 잡은 것 (m) */
const DUP_CHAIR = 0.3;
/** 의자 앞으로 이 거리 안에 테이블이 닿으면 책상이 있는 의자 (m) */
const FRONT_REACH = 0.8;
/** 나누고 남은 부분이 이보다 짧으면 버린다 (m) */
const MIN_REST = 0.5;
/** 쌍이 하나도 없을 때 의자 중심 → 책상 중심 거리 (m) */
const DEFAULT_OFFSET = 0.3;

type Vec = [number, number];

export const median = (v: number[]) => {
  const s = [...v].sort((a, b) => a - b);
  return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
};
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), hi);
const isTable = (o: ScanObject) => o.category === 'table';
const isDesk = (o: ScanObject) => isTable(o) && o.w * o.d <= DESK_MAX_AREA;

/** 의자 앞 방향 (단위 벡터) */
export const chairForward = (yaw: number): Vec => [-Math.sin(yaw), Math.cos(yaw)];

function toLocal(o: ScanObject, x: number, y: number): Vec {
  const c = Math.cos(o.yaw);
  const s = Math.sin(o.yaw);
  const dx = x - o.cx;
  const dy = y - o.cy;
  return [dx * c + dy * s, -dx * s + dy * c];
}

function toWorld(o: ScanObject, lx: number, ly: number): Vec {
  const c = Math.cos(o.yaw);
  const s = Math.sin(o.yaw);
  return [o.cx + lx * c - ly * s, o.cy + lx * s + ly * c];
}

function contains(o: ScanObject, x: number, y: number): boolean {
  const [lx, ly] = toLocal(o, x, y);
  return Math.abs(lx) <= o.w / 2 && Math.abs(ly) <= o.d / 2;
}

/** 의자 앞으로 FRONT_REACH 안에 닿는 테이블 */
function tableInFront(chair: ScanObject, tables: ScanObject[]): ScanObject | undefined {
  const [fx, fy] = chairForward(chair.yaw);
  for (let t = 0.1; t <= FRONT_REACH + 1e-9; t += 0.05) {
    const hit = tables.find((o) => contains(o, chair.cx + fx * t, chair.cy + fy * t));
    if (hit) return hit;
  }
  return undefined;
}

export interface DeskStats {
  /** 의자 중심 → 책상 중심, 의자 앞 방향 거리 (m) */
  offset: number;
  /** 의자 기준 책상 가로(옆 방향)·깊이(앞 방향)·높이 (m) */
  w: number;
  d: number;
  h: number;
  /** 근거가 된 책상·의자 쌍 수. 0 이면 기본값 */
  pairs: number;
}

/** 책상·의자가 둘 다 잡힌 쌍(딸린 책상, 없으면 앞에 닿는 책상)의 중앙값 */
export function deskStats(objects: ScanObject[]): DeskStats {
  const byId = new Map(objects.map((o) => [o.id, o]));
  const desks = objects.filter(isDesk);
  const pairs: { off: number; w: number; d: number; h: number }[] = [];
  for (const c of objects.filter((o) => o.category === 'chair')) {
    const parent = byId.get(c.parentId ?? '');
    const desk = parent && isDesk(parent) ? parent : tableInFront(c, desks);
    if (!desk) continue;
    const [fx, fy] = chairForward(c.yaw);
    const off = (desk.cx - c.cx) * fx + (desk.cy - c.cy) * fy;
    if (off <= 0) continue;
    // 책상을 의자 축으로 돌려 본 가로·깊이
    const a = desk.yaw - c.yaw;
    const cos = Math.abs(Math.cos(a));
    const sin = Math.abs(Math.sin(a));
    pairs.push({ off, w: desk.w * cos + desk.d * sin, d: desk.w * sin + desk.d * cos, h: desk.h });
  }
  if (pairs.length === 0) return { offset: DEFAULT_OFFSET, w: DESK_W, d: DESK_D, h: DESK_H, pairs: 0 };
  const h = median(pairs.map((p) => p.h));
  return {
    offset: clamp(median(pairs.map((p) => p.off)), 0.1, 0.6),
    w: clamp(median(pairs.map((p) => p.w)), 0.4, 1.2),
    d: clamp(median(pairs.map((p) => p.d)), 0.3, 0.9),
    h: h >= 0.55 && h <= 1.0 ? h : DESK_H,
    pairs: pairs.length,
  };
}

/**
 * 큰 테이블을 딸린 의자마다 1인용 조각으로 나눈다.
 * 의자가 앉은 쪽 가장자리에 붙이고, 긴 변을 따라 의자 위치에 둔다. 조각끼리 겹치지 않게 폭을 줄이고 밀어낸다.
 * 의자가 없는 부분이 MIN_REST 이상 남으면 그 부분은 rest 조각(고정 구역)으로 남긴다.
 */
function splitByChairs(t: ScanObject, kids: ScanObject[], stats: DeskStats): { pieces: ScanObject[]; chairOf: Map<string, string> } {
  const longX = t.w >= t.d;
  const L = longX ? t.w : t.d;
  const S = longX ? t.d : t.w;
  const at = (along: number, across: number) => (longX ? toWorld(t, along, across) : toWorld(t, across, along));
  const size = (along: number, across: number) => (longX ? { w: along, d: across } : { w: across, d: along });
  const local = kids.map((c) => {
    const [lx, ly] = toLocal(t, c.cx, c.cy);
    // 의자 앞 방향을 테이블 축으로 본 값. 앞이 긴 변을 따라가면 테이블 끝(짧은 변)에 앉은 의자
    const [fx, fy] = chairForward(c.yaw);
    const fa = fx * Math.cos(t.yaw) + fy * Math.sin(t.yaw);
    const fb = -fx * Math.sin(t.yaw) + fy * Math.cos(t.yaw);
    return { c, along: longX ? lx : ly, across: longX ? ly : lx, facesAlong: Math.abs(longX ? fa : fb) > Math.abs(longX ? fb : fa) };
  });
  // 끝마다 의자 하나만 끝 조각을 받는다. 나머지는 긴 변 의자처럼 나눈다
  const ends = new Map<number, (typeof local)[number]>();
  for (const k of local) if (k.facesAlong && !ends.has(Math.sign(k.along || 1))) ends.set(Math.sign(k.along || 1), k);
  const endChairs = new Set([...ends.values()]);
  const sides = local.filter((k) => !endChairs.has(k));
  const groups = [sides.filter((k) => k.across < 0), sides.filter((k) => k.across >= 0)].filter((g) => g.length > 0);
  const depth = Math.min(stats.d, S / Math.max(groups.length, 1));

  const pieces: ScanObject[] = [];
  const chairOf = new Map<string, string>();
  const spans: [number, number][] = [];
  // 끝에 앉은 의자: 그쪽 끝에서 깊이만큼을 조각으로 (긴 변 방향이 조각의 깊이)
  const endDepth = Math.min(stats.d, L / 4);
  for (const [end, k] of ends) {
    const along = end * (L / 2 - endDepth / 2);
    const [cx, cy] = at(along, 0);
    const id = `${t.id}:auto-end${end < 0 ? 1 : 2}`;
    pieces.push({ ...t, id, cx, cy, ...size(endDepth, Math.min(stats.w, S)), parentId: null, auto: 'split', sourceId: t.id });
    chairOf.set(k.c.id, id);
    spans.push([along - endDepth / 2, along + endDepth / 2]);
  }
  // 긴 변 조각은 끝 조각을 뺀 구간 [lo, hi] 안에 둔다
  const lo = -L / 2 + (ends.has(-1) ? endDepth : 0);
  const hi = L / 2 - (ends.has(1) ? endDepth : 0);
  for (const g of groups) {
    const width = Math.min(stats.w, (hi - lo) / g.length);
    const sorted = [...g].sort((a, b) => a.along - b.along);
    const pos = sorted.map((k) => clamp(k.along, lo + width / 2, hi - width / 2));
    for (let i = 1; i < pos.length; i++) pos[i] = Math.max(pos[i], pos[i - 1] + width);
    for (let i = pos.length - 1; i >= 0; i--) pos[i] = Math.min(pos[i], i === pos.length - 1 ? hi - width / 2 : pos[i + 1] - width);
    const across = (sorted[0].across < 0 ? -1 : 1) * (S / 2 - depth / 2);
    sorted.forEach((k, i) => {
      const [cx, cy] = at(pos[i], across);
      const id = `${t.id}:auto-${pieces.length + 1}`;
      pieces.push({ ...t, id, cx, cy, ...size(width, depth), parentId: null, auto: 'split', sourceId: t.id });
      chairOf.set(k.c.id, id);
      spans.push([pos[i] - width / 2, pos[i] + width / 2]);
    });
  }

  const gaps: [number, number][] = [];
  let cur = -L / 2;
  for (const [a, b] of spans.sort((p, q) => p[0] - q[0])) {
    if (a - cur >= MIN_REST) gaps.push([cur, a]);
    cur = Math.max(cur, b);
  }
  if (L / 2 - cur >= MIN_REST) gaps.push([cur, L / 2]);
  gaps.forEach(([a, b], i) => {
    const [cx, cy] = at((a + b) / 2, 0);
    pieces.push({ ...t, id: `${t.id}:rest-${i + 1}`, cx, cy, ...size(b - a, S), parentId: null, auto: 'rest', sourceId: t.id });
  });
  return { pieces, chairOf };
}

export interface AutoSeatOptions {
  /** 자동으로 나누지 않을 테이블 id (사용자가 끈 것, 직접 나누기한 것) */
  skip?: Iterable<string>;
}

/**
 * 원본 스캔 → 자동 조각·책상을 더한 스캔.
 * 나눈 큰 테이블은 조각으로 바뀌고, 의자는 새로 생긴 조각·책상에 딸린 것으로 바꾼다.
 * 수납장 등 테이블이 아닌 물체에 딸린 의자(교사용일 수 있음)와 중복으로 잡힌 의자는 건드리지 않는다.
 */
export function expandAutoSeats(scan: ScanResult, options: AutoSeatOptions = {}): ScanResult {
  const skip = new Set(options.skip ?? []);
  const objects = scan.objects;
  const byId = new Map(objects.map((o) => [o.id, o]));
  const tables = objects.filter(isTable);
  const stats = deskStats(objects);

  const chairs = objects.filter((o) => o.category === 'chair');
  const dup = new Set<string>();
  chairs.forEach((c, i) => {
    if (chairs.slice(0, i).some((p) => !dup.has(p.id) && Math.hypot(p.cx - c.cx, p.cy - c.cy) < DUP_CHAIR)) dup.add(c.id);
  });

  const reparent = new Map<string, string>();
  const out: ScanObject[] = [];
  for (const o of objects) {
    const kids = isTable(o) && !isDesk(o) && !o.auto && !skip.has(o.id) ? chairs.filter((c) => c.parentId === o.id && !dup.has(c.id)) : [];
    if (kids.length === 0) {
      out.push(o);
      continue;
    }
    const { pieces, chairOf } = splitByChairs(o, kids, stats);
    out.push(...pieces);
    chairOf.forEach((piece, chair) => reparent.set(chair, piece));
  }

  for (const c of chairs) {
    if (dup.has(c.id) || byId.has(c.parentId ?? '') || tableInFront(c, tables)) continue;
    const [fx, fy] = chairForward(c.yaw);
    const cx = c.cx + fx * stats.offset;
    const cy = c.cy + fy * stats.offset;
    if (tables.some((t) => contains(t, cx, cy))) continue;
    const id = `${c.id}:desk`;
    out.push({
      id,
      category: 'table',
      cx,
      cy,
      w: stats.w,
      d: stats.d,
      h: stats.h,
      yaw: c.yaw,
      yCenter: c.yCenter === undefined ? undefined : c.yCenter - c.h / 2 + stats.h / 2,
      confidence: c.confidence,
      parentId: null,
      auto: 'chair',
      sourceId: c.id,
    });
    reparent.set(c.id, id);
  }

  return { ...scan, objects: out.map((o) => (reparent.has(o.id) ? { ...o, parentId: reparent.get(o.id)! } : o)) };
}
