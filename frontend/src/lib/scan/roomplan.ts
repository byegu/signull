import { ScanParseError, type ScanConfidence, type ScanObject, type ScanResult, type ScanSurface } from './types';

/**
 * Apple RoomPlan CapturedRoom JSON(room.json) 어댑터.
 * transform 은 열 우선 4x4 행렬이고 y 가 위쪽이다. 바닥 평면은 x, z 를 쓴다.
 * coreModel(바이너리) 같은 나머지 항목은 읽지 않는다.
 */

type Raw = Record<string, unknown>;

const CONFIDENCES: ScanConfidence[] = ['low', 'medium', 'high'];

const isObject = (v: unknown): v is Raw => typeof v === 'object' && v !== null && !Array.isArray(v);

/** {"chair": {}} 처럼 키 하나짜리 열거형 */
function enumKey(v: unknown): string | null {
  if (!isObject(v)) return null;
  const keys = Object.keys(v);
  return keys.length === 1 ? keys[0] : null;
}

function numbers(v: unknown, length: number): number[] | null {
  return Array.isArray(v) && v.length === length && v.every((n) => typeof n === 'number' && Number.isFinite(n)) ? v : null;
}

/** 공통 필드: 위치, 각도, 크기, 신뢰도 */
function readPose(raw: unknown, where: string) {
  if (!isObject(raw)) throw new ScanParseError(`${where} 항목 형식이 올바르지 않아요`);
  const t = numbers(raw.transform, 16);
  const dim = numbers(raw.dimensions, 3);
  if (!t || !dim) throw new ScanParseError(`${where}의 위치(transform) 또는 크기(dimensions)가 없어요`);
  const conf = enumKey(raw.confidence);
  return {
    raw,
    id: typeof raw.identifier === 'string' ? raw.identifier : where,
    cx: t[12],
    cy: t[14],
    yaw: Math.atan2(t[2], t[0]),
    yCenter: t[13],
    dim,
    confidence: (CONFIDENCES as string[]).includes(conf ?? '') ? (conf as ScanConfidence) : 'low',
  };
}

function readSurfaces(list: unknown, name: string): ScanSurface[] {
  if (list === undefined) return [];
  if (!Array.isArray(list)) throw new ScanParseError(`${name} 항목이 목록이 아니에요`);
  return list.map((item, i) => {
    const p = readPose(item, `${name}[${i}]`);
    return { id: p.id, cx: p.cx, cy: p.cy, length: p.dim[0], height: p.dim[1], yaw: p.yaw, yCenter: p.yCenter, confidence: p.confidence };
  });
}

function readObjects(list: unknown[]): ScanObject[] {
  return list.map((item, i) => {
    const p = readPose(item, `objects[${i}]`);
    const category = enumKey(p.raw.category);
    if (!category) throw new ScanParseError(`objects[${i}]의 종류(category)가 없어요`);
    return {
      id: p.id,
      category,
      cx: p.cx,
      cy: p.cy,
      w: p.dim[0],
      d: p.dim[2],
      h: p.dim[1],
      yaw: p.yaw,
      yCenter: p.yCenter,
      confidence: p.confidence,
      parentId: typeof p.raw.parentIdentifier === 'string' ? p.raw.parentIdentifier : null,
    };
  });
}

/** room.json 인지 내용으로 판별한다 (파일 이름은 보지 않는다) */
export function isRoomPlanJson(raw: unknown): boolean {
  return isObject(raw) && Array.isArray(raw.walls) && Array.isArray(raw.objects);
}

export function parseRoomPlan(raw: unknown): ScanResult {
  if (!isRoomPlanJson(raw)) {
    throw new ScanParseError('RoomPlan 스캔 파일(room.json)이 아니에요. 벽(walls)과 물체(objects) 항목이 있는 JSON을 올려 주세요');
  }
  const r = raw as Raw;
  const walls = readSurfaces(r.walls, 'walls');
  if (walls.length === 0) throw new ScanParseError('벽이 하나도 인식되지 않았어요. 교실 벽을 따라 다시 스캔해 주세요');
  return {
    scanner: 'roomplan',
    walls,
    doors: readSurfaces(r.doors, 'doors'),
    windows: readSurfaces(r.windows, 'windows'),
    openings: readSurfaces(r.openings, 'openings'),
    objects: readObjects(r.objects as unknown[]),
  };
}
