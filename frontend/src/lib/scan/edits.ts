import { DESK_D, DESK_H, DESK_W } from '../grid';
import { roomToScan, type Front, type ObjectRole, type SeatBasis, type TwinFrame } from './toTwin';
import type { ScanObject, ScanResult } from './types';

/**
 * 스캔 확인 화면에서 사용자가 고친 내용.
 * 원본 스캔은 그대로 두고 이 기록만 따로 저장한다. 비우면 원본으로 되돌아간다.
 */
export interface ScanEdits {
  front: Front | 'auto';
  seatBasis: SeatBasis | 'auto';
  /** 물체 id 별 수정 */
  objects: Record<string, { category?: string; role?: ObjectRole; deleted?: boolean; name?: string }>;
  /** 큰 테이블 나누기: 테이블 id → 가로 cols × 세로 rows */
  splits: Record<string, { cols: number; rows: number }>;
  /** 의자 기준 자동 나누기를 끈 큰 테이블 id */
  noAutoSplit: string[];
  /** 사용자가 추가한 물체 (스캔 원본 좌표) */
  added: ScanObject[];
}

export const EMPTY_EDITS: ScanEdits = { front: 'auto', seatBasis: 'auto', objects: {}, splits: {}, noAutoSplit: [], added: [] };

export function hasEdits(e: ScanEdits): boolean {
  return (
    e.front !== 'auto' || e.seatBasis !== 'auto' || Object.keys(e.objects).length > 0 || Object.keys(e.splits).length > 0 || e.noAutoSplit.length > 0 || e.added.length > 0
  );
}

/** 확인 화면에서 바꿀 수 있는 물체 종류. 기타는 이름을 직접 붙일 수 있다 */
export const EDITABLE_CATEGORIES: { value: string; label: string }[] = [
  { value: 'table', label: '책상' },
  { value: 'chair', label: '의자' },
  { value: 'storage', label: '사물함' },
  { value: 'lectern', label: '교탁' },
  { value: 'other', label: '기타' },
];

/** 기타 이름 빠른 입력 */
export const OTHER_NAME_SUGGESTIONS = ['정수기', '에어컨', '기둥', '책장'];
export const OTHER_NAME_MAX = 10;

/** 추가하는 물체 기본 크기 (m) */
const ADD_SIZE: Record<string, { w: number; d: number; h: number }> = {
  table: { w: DESK_W, d: DESK_D, h: DESK_H },
  chair: { w: 0.45, d: 0.45, h: 0.85 },
  storage: { w: 0.8, d: 0.4, h: 1.0 },
};

/** 테이블을 자기 축 기준으로 cols × rows 조각으로 나눈다. 조각 id 는 `원본id:행-열` */
export function splitTable(t: ScanObject, cols: number, rows: number): ScanObject[] {
  const w = t.w / cols;
  const d = t.d / rows;
  const c = Math.cos(t.yaw);
  const s = Math.sin(t.yaw);
  const pieces: ScanObject[] = [];
  for (let r = 0; r < rows; r++) {
    for (let k = 0; k < cols; k++) {
      const dx = -t.w / 2 + w * (k + 0.5);
      const dy = -t.d / 2 + d * (r + 0.5);
      pieces.push({ ...t, id: `${t.id}:${r + 1}-${k + 1}`, cx: t.cx + dx * c - dy * s, cy: t.cy + dx * s + dy * c, w, d, parentId: null });
    }
  }
  return pieces;
}

/** 교실 좌표 (x, y) 에 새 물체를 만든다. 교실 축과 나란하게 놓인다 */
export function newObject(frame: TwinFrame, category: string, x: number, y: number): ScanObject {
  const size = ADD_SIZE[category] ?? ADD_SIZE.storage;
  const p = roomToScan(frame, x, y);
  return {
    id: `added-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
    category,
    ...p,
    ...size,
    yCenter: frame.floorY + size.h / 2,
    confidence: 'high',
    parentId: null,
  };
}

/**
 * 원본 스캔 + 수정 기록 → 수정이 반영된 스캔과 역할 지정.
 * 나누기 → 추가 → 종류 변경·삭제 순서로 적용한다. 나눈 조각과 추가한 책상은 좌석으로 시작한다.
 */
export function applyEdits(scan: ScanResult, edits: ScanEdits): { scan: ScanResult; roles: Record<string, ObjectRole> } {
  const roles: Record<string, ObjectRole> = {};
  const objects: ScanObject[] = [];
  for (const o of scan.objects) {
    const split = edits.splits[o.id];
    if (split && o.category === 'table') {
      for (const p of splitTable(o, split.cols, split.rows)) {
        roles[p.id] = 'seat';
        objects.push(p);
      }
    } else objects.push(o);
  }
  for (const a of edits.added) {
    if (a.category === 'table') roles[a.id] = 'seat';
    objects.push(a);
  }

  const result: ScanObject[] = [];
  for (const o of objects) {
    const e = edits.objects[o.id];
    if (e?.deleted) continue;
    // 종류를 바꾸면 자동 역할이 다시 정해지도록 기본 좌석 지정은 지운다
    if (e?.category && e.category !== o.category) delete roles[o.id];
    if (e?.role) roles[o.id] = e.role;
    const category = e?.category ?? o.category;
    // 이름은 기타일 때만 쓴다
    const name = category === 'other' ? e?.name?.trim().slice(0, OTHER_NAME_MAX) || undefined : undefined;
    result.push(e?.category || name ? { ...o, category, name } : o);
  }
  return { scan: { ...scan, objects: result }, roles };
}
