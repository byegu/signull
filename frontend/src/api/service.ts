import { DESK_D, DESK_FORWARD, DESK_W } from '../lib/grid';
import { setToken } from './token';
import { ApiError, type MarkerSensor, type ProctorHome, type RoomLayout, type ScanLayoutInput, type SensorNode, type SensorPlacement, type User, type Zone, type ZoneType } from './types';

/**
 * service-api(/api/v1) 직접 연결. 로그인·감독관 등록/관리·고사실 배치·점군 계약을 연결한다.
 * 기관 계정은 본부 화면을 BE 데이터로 그리고, 감독관(개발 서버 테스트 로그인 S15P31B104-145)은 영상 등록 결과를 배정 고사실에 저장한다.
 * 기관·배정 범위는 BE 가 토큰으로 막는다 (다른 기관·미배정 고사실 403).
 */
export const SERVICE_API = import.meta.env.VITE_SERVICE_API === 'true';

const KEY = 'signull.serviceToken';
const storage = {
  get: () => {
    try {
      return sessionStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  set: (token: string | null) => {
    try {
      if (token) sessionStorage.setItem(KEY, token);
      else sessionStorage.removeItem(KEY);
    } catch {
      // 저장이 막힌 환경에서는 새로고침 시 다시 로그인
    }
  },
};
export const hasServiceToken = () => storage.get() !== null;
/** fetch 로 직접 읽어야 하는 스트림(사건 SSE)용. 일반 요청은 serviceRequest 를 쓴다 */
export const serviceToken = () => storage.get();
/**
 * 서버 계정 감독관인지. 개발용 가입·provision 감독관은 등록 기록이 없어 enrollmentStatus가 null이지만 서버가 PROCTOR로 인정하므로 포함한다.
 * 아니면 목업 감독관 화면과 브라우저 저장을 쓴다
 */
export const isServerProctor = (user: Pick<User, 'role' | 'enrollmentStatus'> | null | undefined) =>
  user?.role === 'proctor' && user.enrollmentStatus !== 'PENDING' && hasServiceToken();

export async function serviceRequest<T>(method: string, path: string, body?: unknown, signal?: AbortSignal, useSession = true): Promise<T> {
  signal?.throwIfAborted();
  const token = useSession ? storage.get() : null;
  const res = await fetch(`/api/v1${path}`, {
    method,
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
    // 폴링 조회만 제한한다. 기존 배치/대용량 점군 업로드의 시간 제한은 변경하지 않는다.
    signal: method === 'GET' ? signal ? AbortSignal.any([signal, AbortSignal.timeout(15_000)]) : AbortSignal.timeout(15_000) : signal,
    cache: 'no-store',
  });
  if (!res.ok) {
    const err = await res.json().catch(() => null);
    if (res.status === 401 && token) {
      // 화면에 남은 로그인 상태로 목업 고사실을 서버 것처럼 그리지 않게, 토큰을 지우고 새로 불러 로그인 화면으로 보낸다
      storage.set(null);
      setToken(null); // 같이 연 목업 감독관 세션도 닫는다 (안 닫으면 새로고침 뒤 목업 감독관으로 남는다)
      window.location.reload();
      throw new ApiError(401, '서버 로그인이 만료됐어요. 다시 로그인해 주세요');
    }
    throw new ApiError(res.status, err?.error?.message ?? `서버 요청에 실패했어요 (${res.status})`);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()).data as T);
}
const call = serviceRequest;

interface ServerMe {
  examId?: string | null;
  subjectId?: string;
  examName?: string | null;
  enrollmentStatus?: User['enrollmentStatus'];
  credentialExpiresAt?: string | null;
  name: string;
  role: string;
  organizationId: string;
  /** 서버의 현재 소속기관명. 배포 전 구버전 응답에서는 없을 수 있다. */
  organizationName?: string;
  /** 감독관의 배정 고사실. 기관 계정은 빈 배열 */
  roomIds: string[];
  /** 지금 가능한 기능. 감독관은 시험이 시작되면 PREPARATION_WRITE 가 빠진다 */
  permissions?: string[];
}
/** 대기 감독관도 감독관으로 분류하되 enrollmentStatus로 업무 화면 진입을 차단한다. */
const toUser = (me: ServerMe): User => ({
  userId: me.subjectId ?? `${me.role}:${me.organizationId}`,
  subjectId: me.subjectId,
  examName: me.examName ?? null,
  enrollmentStatus: me.enrollmentStatus ?? null,
  credentialExpiresAt: me.credentialExpiresAt ?? null,
  roomIds: me.roomIds,
  name: me.name,
  email: '',
  organizationName: me.organizationName ?? '',
  role: ['PROCTOR', 'PENDING_PROCTOR'].includes(me.role) ? 'proctor' : 'hq_admin',
  createdAt: '',
});

export async function serviceLogin(loginId: string, password: string): Promise<User> {
  const { accessToken } = await call<{ accessToken: string }>('POST', '/auth/organization/login', { loginId, password });
  storage.set(accessToken);
  return serviceMe();
}
/** 감독관 개인 코드는 16진 8자리, 이전 발급분은 P-+32자리 (docs/exam-proctor-onboarding.md). 목업 데모 코드는 서버로 보내지 않는다 */
export const isPersonalCode = (code: string) => /^p[0-9a-f]{32}$/i.test(code.replace(/[\s-]/g, ''));
export const isInvitationCode = (code: string) => /^i[0-9a-f]{24}$/i.test(code.replace(/[\s-]/g, ''));
export const isServerProctorCode = (code: string) => isPersonalCode(code) || /^[0-9a-f]{8}$/i.test(code.replace(/[^0-9a-z]/gi, ''));
export async function serviceProctorLogin(name: string, code: string): Promise<User> {
  const c = code.replace(/[^0-9a-z]/gi, '');
  // 개발 서버의 8자리 개발 계정(docs/dev-proctor-login.md)도 서버가 같은 경로에서 받는다
  const { accessToken } = await call<{ accessToken: string }>('POST', '/auth/proctor/login',
    { name: name.trim(), personalCode: isPersonalCode(code) ? code.trim() : c.toUpperCase() });
  storage.set(accessToken);
  return serviceMe();
}
/** 개발자용 임시 가입 (개발 서버 테스트 시험의 A/B실). 코드는 응답에서 한 번만 보인다 */
export interface DevProctorIssued {
  name: string;
  accessCode: string;
  roomId: string;
  expiresAt: string;
}
export const serviceProctorSignup = (name: string, room: 'A' | 'B') =>
  call<DevProctorIssued>('POST', '/auth/dev/proctor/signup', { name: name.trim(), room });
export const serviceMe = async () => toUser(await call<ServerMe>('GET', '/me'));
/** BE 토큰은 서버에 폐기 API 가 없어 이 브라우저에서만 지운다 */
export const serviceLogout = () => storage.set(null);

/** ROOM-04 schemaVersion 1 배치 (docs/exam-room-api.md). x/y m, 원점 앞-왼쪽, 책상 x/y 는 회전 전 좌상단, rotation 시계 방향 + */
export interface Room04 {
  schemaVersion: 1;
  unit: 'm';
  origin: 'FRONT_LEFT';
  width: number;
  depth: number;
  height: number;
  boundary: [number, number][];
  objects: { id: string; type: string; x: number; y: number; width: number; depth: number; rotation?: number }[];
  seats: { id: string; label: string; x: number; y: number; deskId?: string }[];
  /** 화면 구역은 사각형이라 polygon 은 네 꼭짓점. zoneType·높이는 확장 필드로 둔다 */
  zones: { id: string; type: string; label: string; polygon: [number, number][]; zoneType?: ZoneType; zM?: number; heightM?: number }[];
}
interface RoomDetail {
  roomId: string;
  name: string;
  layoutVersion: number;
  /** 배치 확인(02)을 마쳤는지. 서버 GET /rooms/{id} 응답에 들어 있다 */
  confirmed?: boolean;
  layout: Room04;
}

/**
 * 센서 라벨의 설치 번호. "S1"·"s01"·"W1"·"B1"·"1"·"센서 1"·"S1-B"·"S1-W" → 1. 번호가 없으면 null.
 * 센서 보드와 받침 시트를 같은 번호로 짝지어 설치한다(설치 번호 = 시트 번호, 연결 규칙 A).
 * 한 시트에 BLE(S·B)와 와이파이(W) 센서를 함께 두면 둘 다 같은 번호다. 개발 DB 는 "B3"·"W3"(종류+받침 번호)를 쓴다
 */
export function installNo(label: string | null | undefined): number | null {
  const match = /^\s*(?:s|w|b|센서)?\s*0*([1-9]\d*)\s*(?:-\s*[bw])?\s*$/i.exec(label ?? '');
  return match ? Number(match[1]) : null;
}

/**
 * 화면용 센서 번호. 설치 번호가 처음 나오면 그 번호, 같은 번호의 다음 센서는 100·200…을 더하고(한 시트의 BLE·와이파이),
 * 번호가 없으면 1000번대. 평면도 이름표(anchorNo)는 설치 번호로 둔다
 */
export function displayNumbers(labels: string[]): { id: number; anchor: number; no: number | null }[] {
  const seen = new Map<number, number>();
  return labels.map((label, i) => {
    const no = installNo(label);
    if (no === null) return { id: 1000 + i, anchor: 1000 + i, no };
    const k = seen.get(no) ?? 0;
    seen.set(no, k + 1);
    return { id: no + 100 * k, anchor: no, no };
  });
}

/** 센서 목록의 설치 위치를 평면도용으로. 화면 번호는 라벨의 설치 번호(없으면 1000번대)라 목록 순서가 바뀌어도 같다 */
export function sensorPlacements(sensors: { label: string; roomId: string | null; placement: { x?: number; y?: number; z?: number; enabled?: boolean } | null }[], roomId: string): SensorPlacement[] {
  const inRoom = sensors.filter((s) => s.roomId === roomId);
  const numbers = displayNumbers(inRoom.map((s) => s.label));
  return inRoom.flatMap((s, i) => {
    const p = s.placement;
    return typeof p?.x === 'number' && typeof p.y === 'number' && p.enabled !== false
      ? [{ sensorNodeId: numbers[i].id, anchorNo: numbers[i].anchor, posXM: p.x, posYM: p.y, heightM: p.z ?? 1.2 }] : [];
  });
}

interface ServerSensor {
  nodeId: string; nodeUid?: string; label: string; status: string; roomId: string | null; observedAt: string | null;
  placement: { x?: number; y?: number; z?: number; enabled?: boolean } | null;
}
/**
 * 고사실에 등록된 서버 센서 → 화면용 센서 목록과 저장된 설치 위치.
 * 화면 번호(sensorNodeId)는 DB ID가 아니라 라벨의 설치 번호다. 번호가 없는 센서는 시트와 짝지을 수 없게 1000번대를 준다
 */
async function listRoomSensors(roomId: string, signal?: AbortSignal): Promise<ServerSensor[]> {
  const items: ServerSensor[] = [];
  let cursor: string | null = null;
  do {
    const query: string = `/sensors?roomId=${encodeURIComponent(roomId)}&limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`;
    const page: { items: ServerSensor[]; nextCursor: string | null } = await call('GET', query, undefined, signal);
    items.push(...page.items);
    cursor = page.nextCursor;
  } while (cursor);
  return items;
}
/** 서버 sensor_node.status → 화면 상태. UNKNOWN(보고 전)·OFFLINE 은 확인 필요 */
export function sensorStatus(status: string): SensorNode['status'] {
  return status === 'ONLINE' ? 'online' : status === 'DELAYED' ? 'delayed' : 'offline';
}

/**
 * 고사실 센서 상태를 주기적으로 다시 읽는다 (S15P31B104-197).
 * 상태는 현장 노트북 전달기가 PUT /api/v1/collector/sensor-heartbeats 로 올린 값이다. 서버 푸시 계약이 없어 폴링한다.
 * 이전 요청이 끝나기 전에는 다음 요청을 보내지 않는다. 반환 함수로 멈춘다
 */
export function pollRoomSensors(roomId: string, onChange: (nodes: SensorNode[]) => void, onError: (err: unknown) => void, intervalMs = 1000): () => void {
  const abort = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = async () => {
    try {
      onChange((await roomSensors(roomId, abort.signal)).nodes);
    } catch (err) {
      if (abort.signal.aborted) return;
      onError(err);
    }
    if (!abort.signal.aborted) timer = setTimeout(tick, intervalMs);
  };
  void tick();
  return () => {
    abort.abort();
    clearTimeout(timer);
  };
}

export async function roomSensors(roomId: string, signal?: AbortSignal): Promise<{ nodes: SensorNode[]; placements: SensorPlacement[] }> {
  const items = await listRoomSensors(roomId, signal);
  const numbers = displayNumbers(items.map((s) => s.label));
  const nodes: SensorNode[] = items.map((s, i) => ({
    sensorNodeId: numbers[i].id, name: s.label, positionHint: '', macSuffix: '', status: sensorStatus(s.status),
    lastRssi: null, lastSeenAt: s.observedAt, serverNodeId: s.nodeId, nodeUid: s.nodeUid,
  }));
  return { nodes, placements: sensorPlacements(items, roomId) };
}

/**
 * 영상 등록으로 찾은 센서 시트 위치를 같은 설치 번호의 고사실 센서에 저장한다(SENSOR-02). 배치를 먼저 저장해야 새 경계로 검사된다.
 * - 번호가 있는 센서 중 시트를 못 찾은 센서는 배치에서 뺀다(enabled: false). 시트를 하나도 못 찾았으면(시트 없이 찍은 영상) 센서를 건드리지 않는다
 * - 서버는 빼는 센서도 새 배치 안의 좌표를 요구하고 경계 위 점은 거절할 수 있어 벽에서 1 cm 안쪽으로 둔다
 * 같은 번호의 등록 센서가 없는 시트 번호를 돌려준다
 */
export async function saveSensorPlacements(roomId: string, found: MarkerSensor[], room: { widthM: number; depthM: number; heightM: number }, signal?: AbortSignal) {
  if (!found.length) return { missing: [] as number[] };
  const sensors = await listRoomSensors(roomId, signal);
  // 한 시트에 BLE·와이파이 센서를 함께 두면 같은 번호의 센서가 여럿이라 모두 같은 위치로 저장한다
  const byNo = new Map<number, ServerSensor[]>();
  for (const s of sensors) {
    const no = installNo(s.label);
    if (no !== null) byNo.set(no, [...(byNo.get(no) ?? []), s]);
  }
  const inside = (v: number, max: number) => r3(clamp(v, 0.01, max - 0.01));
  const put = (s: ServerSensor, x: number, y: number, z: number, enabled: boolean) => {
    signal?.throwIfAborted();
    return call('PUT', `/sensors/${encodeURIComponent(s.nodeId)}/placement`, {
      roomId, label: s.label,
      placement: { x: inside(x, room.widthM), y: inside(y, room.depthM), z: inside(z, room.heightM), enabled, ...(enabled ? {} : { reason: '영상 등록에서 센서 시트를 못 찾음' }) },
    }, signal);
  };
  const missing: number[] = [];
  for (const sheet of found) {
    const group = byNo.get(sheet.sensorNodeId);
    if (!group) { missing.push(sheet.sensorNodeId); continue; }
    for (const sensor of group) await put(sensor, sheet.posXM, sheet.posYM, sheet.heightM ?? 1.2, true);
  }
  for (const [no, group] of byNo) {
    if (found.some((f) => f.sensorNodeId === no)) continue;
    for (const sensor of group) {
      const p = sensor.placement;
      if (p?.enabled === false) continue;
      // 좌표가 없던 센서는 방 가운데에 둔 채로 뺀다 (화면에는 안 그려진다)
      await put(sensor, p?.x ?? room.widthM / 2, p?.y ?? room.depthM / 2, p?.z ?? room.heightM / 2, false);
    }
  }
  return { missing };
}

const ZONE_TYPES: ZoneType[] = ['collection', 'proctor', 'lectern', 'door', 'window', 'fixed', 'obstacle'];
const ZONE_LABEL: Record<ZoneType, string> = { collection: '물품 보관', proctor: '감독관', lectern: '교탁', door: '문', window: '창문', fixed: '고정 구역', obstacle: '장애물' };
/** 문·창문은 벽 위 선분(두께 0)이라 서버 다각형이 되게 이만큼 두께를 준다 (m) */
const ZONE_MIN = 0.05;

const r3 = (v: number) => Math.round(v * 1000) / 1000;
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
const median = (v: number[], fallback: number) => (v.length ? [...v].sort((a, b) => a - b)[v.length >> 1] : fallback);

/** BE 배치 → 화면 배치. 책상은 모두 칠판 쪽을 보게 그린다(저장된 책상 회전은 쓰지 않음). 구역은 다각형을 감싸는 사각형 */
export function fromRoom04(l: Room04, versionNo: number, sensors: SensorPlacement[]): RoomLayout {
  const desks = new Map(l.objects.filter((o) => o.type === 'DESK').map((o) => [o.id, o]));
  return {
    roomLayoutId: 0,
    versionNo,
    source: 'scan',
    deskWM: median([...desks.values()].map((d) => d.width), DESK_W),
    deskDM: median([...desks.values()].map((d) => d.depth), DESK_D),
    heightM: l.height,
    walls: [],
    seats: l.seats.map((s) => ({ seatId: s.id, label: s.label, posXM: s.x, posYM: s.y, rowNo: null, colNo: null, rotDeg: 0 })),
    zones: l.zones.map((z) => {
      const xs = z.polygon.map((p) => p[0]);
      const ys = z.polygon.map((p) => p[1]);
      const [x, y] = [Math.min(...xs), Math.min(...ys)];
      const type = z.zoneType ?? (ZONE_TYPES.find((t) => t === z.type.toLowerCase()) || 'obstacle');
      return { zoneId: z.id, zoneType: type, label: z.label, xM: x, yM: y, wM: r3(Math.max(...xs) - x), hM: r3(Math.max(...ys) - y), zM: z.zM, heightM: z.heightM };
    }),
    sensors,
  };
}

/** 화면 구역 → 서버 구역. 방 안으로 자르고, 두께가 없는 선분(문·창문)은 방 안쪽으로 ZONE_MIN 만큼 두께를 준다 */
function toZone(z: Zone, W: number, D: number): Room04['zones'][number] {
  const thick = (lo: number, size: number, max: number): [number, number] => {
    const a = clamp(lo, 0, max);
    const b = clamp(lo + size, 0, max);
    if (b - a >= ZONE_MIN) return [a, b];
    return a + ZONE_MIN <= max ? [a, a + ZONE_MIN] : [max - ZONE_MIN, max];
  };
  const [x1, x2] = thick(z.xM, z.wM, W);
  const [y1, y2] = thick(z.yM, z.hM, D);
  return {
    id: z.zoneId,
    type: z.zoneType.toUpperCase(),
    label: z.label?.trim() || ZONE_LABEL[z.zoneType],
    polygon: [[r3(x1), r3(y1)], [r3(x2), r3(y1)], [r3(x2), r3(y2)], [r3(x1), r3(y2)]],
    zoneType: z.zoneType,
    ...(z.zM === undefined ? {} : { zM: z.zM }),
    ...(z.heightM === undefined ? {} : { heightM: z.heightM }),
  };
}

/**
 * 영상·스캔 등록 결과 → BE 배치. 좌석(책상+의자 중심)에서 책상 중심을 되돌리고, 책상이 벽을 넘지 않게 안쪽으로 붙인다.
 * ponytail: 경계는 교실 사각형. 벽 선분(walls)을 다각형으로 잇는 건 오목한 교실 스캔이 생기면 한다
 */
/**
 * 벽에 붙인 책상·좌석을 이만큼 안쪽에 둔다 (m). 좌표를 mm로 반올림하면 최대 0.5 mm 밀리는데,
 * 서버는 회전 책상이 벽을 1e-9 m만 넘어도 배치 전체를 거절한다(INVALID_LAYOUT)
 */
const WALL_GAP = 0.005;

export function toRoom04(input: ScanLayoutInput): Room04 {
  const { widthM: W, depthM: D, deskWM: w, deskDM: d } = input;
  const objects: Room04['objects'] = [];
  const seats: Room04['seats'] = input.seats.map((s, i) => {
    const rad = (s.rotDeg * Math.PI) / 180;
    const hx = (Math.abs(Math.cos(rad)) * w + Math.abs(Math.sin(rad)) * d) / 2;
    const hy = (Math.abs(Math.sin(rad)) * w + Math.abs(Math.cos(rad)) * d) / 2;
    const cx = clamp(s.posXM + Math.sin(rad) * DESK_FORWARD, hx + WALL_GAP, W - hx - WALL_GAP);
    const cy = clamp(s.posYM - Math.cos(rad) * DESK_FORWARD, hy + WALL_GAP, D - hy - WALL_GAP);
    const rotation = ((((s.rotDeg + 180) % 360) + 360) % 360) - 180;
    const id = `desk-${String(i + 1).padStart(3, '0')}`;
    objects.push({ id, type: 'DESK', x: r3(cx - w / 2), y: r3(cy - d / 2), width: w, depth: d, rotation: rotation === -180 ? 180 : rotation });
    return { id: s.seatId, label: s.label, x: r3(clamp(s.posXM, WALL_GAP, W - WALL_GAP)), y: r3(clamp(s.posYM, WALL_GAP, D - WALL_GAP)), deskId: id };
  });
  return {
    schemaVersion: 1,
    unit: 'm',
    origin: 'FRONT_LEFT',
    width: W,
    depth: D,
    height: input.heightM,
    boundary: [[0, 0], [W, 0], [W, D], [0, D]],
    objects,
    seats,
    zones: input.zones.map((z) => toZone(z, W, D)),
  };
}

async function roomAt(index: number): Promise<RoomDetail | null> {
  const room = (await call<{ items: { roomId: string }[] }>('GET', `/rooms?limit=${index + 1}`)).items[index];
  return room ? call<RoomDetail>('GET', `/rooms/${room.roomId}`) : null;
}

/** 감독관은 배정 고사실(여럿이면 첫 번째), 기관 계정은 첫 고사실 */
async function myRoom(): Promise<RoomDetail | null> {
  const [id] = (await call<ServerMe>('GET', '/me')).roomIds;
  return id ? call<RoomDetail>('GET', `/rooms/${id}`) : roomAt(0);
}


/** 선택한 배정 고사실을 확인한다. 선택이 없는 기존 개발 흐름은 첫 배정을 사용한다. */
export async function getServerVideoRoomId(signal?: AbortSignal, selectedRoomId?: string): Promise<string> {
  const me = await call<ServerMe>('GET', '/me', undefined, signal);
  if (me.role !== 'PROCTOR' || !me.roomIds[0]) throw new ApiError(403, '영상 등록을 진행할 배정 고사실이 없어요');
  if (selectedRoomId && !me.roomIds.includes(selectedRoomId)) throw new ApiError(403, '선택한 고사실의 배정이 없어요. 본부에 확인해 주세요.');
  return selectedRoomId || me.roomIds[0];
}

/**
 * 영상 등록 확정: 배치와 점군을 BE 고사실에 저장한다. 점군이 없으면(사진 등록 등) 점군 없이 둔다.
 * 이전 점군을 먼저 지워서, 중간에 실패해도 새 배치에 이전 점군이 겹쳐 보이지 않게 한다.
 * 영상 작업은 시작 시 고사실을 전달해 배정 변경을 확인한다. 다른 등록 흐름은 기존 첫 고사실 계약을 유지한다.
 */
export async function saveServerRoom(input: ScanLayoutInput, expectedRoomId?: string, signal?: AbortSignal) {
  signal?.throwIfAborted();
  const sessionToken = storage.get();
  const saveCall = <T>(method: string, path: string, body?: unknown) => {
    signal?.throwIfAborted();
    if (storage.get() !== sessionToken) throw new ApiError(401, '로그인이 변경됐어요. 영상 등록을 다시 시작해 주세요');
    return call<T>(method, path, body, signal);
  };
  if (expectedRoomId !== undefined && await getServerVideoRoomId(signal, expectedRoomId) !== expectedRoomId) {
    throw new ApiError(409, '배정 고사실이 바뀌었어요. 영상 등록 화면을 다시 열어 주세요');
  }
  const room = expectedRoomId !== undefined ? await saveCall<RoomDetail>('GET', `/rooms/${expectedRoomId}`) : await myRoom();
  if (!room) throw new ApiError(404, '서버에 저장할 고사실이 없어요');
  await saveCall('DELETE', `/rooms/${room.roomId}/cloud`);
  await saveCall('PUT', `/rooms/${room.roomId}/layout`, { expectedVersion: room.layoutVersion, layout: toRoom04(input), confirmed: false });
  const c = input.cloud;
  if (c) await saveCall('PUT', `/rooms/${room.roomId}/cloud`, { count: c.count, positions: c.positions, colors: c.colors, board: c.board });
}

/** 시험 초대/등록 관리. 비밀 코드는 발급 응답에만 존재하며 저장하지 않는다. */
export interface PersonalCodeIssued { operatorId: string; personalCode: string; expiresAt: string; version?: number }
export interface ProctorRegistered extends PersonalCodeIssued { name: string; examId: string; examName: string; organizationName: string }
export interface InvitationStatus { available: boolean; issuedAt: string | null; expiresAt: string | null; revokedAt: string | null; maxRegistrations: number; registrationCount: number }
export interface InvitationIssued { invitationCode: string; issuedAt: string; expiresAt: string; maxRegistrations: number; registrationCount: number }
export interface ProctorRegistration { operatorId: string; name: string; status: 'PENDING' | 'APPROVED' | 'REVOKED'; roomIds: string[]; createdAt: string; expiresAt: string; version: number }
/** 시험 등록은 공개 요청이라 초대 인증 실패가 기존 로그인에 영향을 주지 않는다. */
export const registerProctor = (name: string, invitationCode: string) =>
  call<ProctorRegistered>('POST', '/auth/proctor/register', { name: name.trim(), invitationCode: invitationCode.trim() }, undefined, false);
export const invitationStatus = (examId: string, signal?: AbortSignal) => call<InvitationStatus>('GET', `/exams/${encodeURIComponent(examId)}/invitations`, undefined, signal);
export const issueInvitation = (examId: string) => call<InvitationIssued>('POST', `/exams/${encodeURIComponent(examId)}/invitations`);
export const revokeInvitation = (examId: string) => call<void>('DELETE', `/exams/${encodeURIComponent(examId)}/invitations`);
const registrationPath = (examId: string, operatorId: string) => `/exams/${encodeURIComponent(examId)}/registrations/${encodeURIComponent(operatorId)}`;
export const approveProctor = (examId: string, operatorId: string, roomIds: string[], expectedVersion: number) => call<ProctorRegistration>('POST', `${registrationPath(examId, operatorId)}/approve`, { roomIds, expectedVersion });
export const revokeProctor = (examId: string, operatorId: string, expectedVersion: number) => call<ProctorRegistration>('POST', `${registrationPath(examId, operatorId)}/revoke`, { expectedVersion });
export const reissuePersonalCode = (examId: string, operatorId: string, expectedVersion: number) => call<PersonalCodeIssued>('POST', `${registrationPath(examId, operatorId)}/personal-code`, { expectedVersion });

export interface ProctorWorkspace extends ProctorHome { serverRoom: RoomDetail; assignedRooms: RoomDetail[]; /** 배치 편집·영상 등록 가능 여부. 시험 중이면 false */ canPrepare: boolean }
/** 관리형 감독관의 선택 고사실 편집 자료. 센서·측정 결과를 목업으로 채우지 않는다. */
export async function loadProctorWorkspace(selectedRoomId?: string): Promise<ProctorWorkspace> {
  const me = await call<ServerMe>('GET', '/me');
  if (me.role !== 'PROCTOR' || !me.roomIds.length) throw new ApiError(403, '승인된 고사실 배정이 없어요. 본부에 확인해 주세요.');
  if (selectedRoomId && !me.roomIds.includes(selectedRoomId)) throw new ApiError(403, '선택한 고사실의 배정이 없어요. 본부에 확인해 주세요.');
  const rooms = await Promise.all(me.roomIds.map(id => call<RoomDetail>('GET', `/rooms/${encodeURIComponent(id)}`)));
  const room = rooms.find(item => item.roomId === selectedRoomId) ?? rooms[0]; const raw = room.layout;
  // 고사실에 등록된 센서와 저장된 설치 위치. 측정 결과는 목업으로 채우지 않는다
  const sensors = await roomSensors(room.roomId).catch(() => ({ nodes: [] as SensorNode[], placements: [] as SensorPlacement[] }));
  return { serverRoom: room, assignedRooms: rooms, canPrepare: me.permissions?.includes('PREPARATION_WRITE') ?? true, exam: { examId: me.examId ?? '', name: me.examName ?? '', examDate: '' }, proctorName: me.name,
    room: { examRoomId: room.roomId, name: room.name, building: '', widthM: raw.width, depthM: raw.depth },
    layout: fromRoom04(raw, room.layoutVersion, sensors.placements), periods: [], steps: [], sensors: sensors.nodes };
}
/** 화면에서 읽은 버전을 사용해 타 사용자의 수정 덮어쓰기를 막고 기존 경계·구역을 보존한다. */
export async function saveProctorLayout(workspace: ProctorWorkspace, layout: RoomLayout) {
  const token = storage.get();
  const currentRoom = await getServerVideoRoomId(undefined, workspace.serverRoom.roomId);
  if (token !== storage.get() || currentRoom !== workspace.serverRoom.roomId) throw new ApiError(409, '배정 또는 로그인이 변경됐어요. 홈에서 고사실을 다시 확인해 주세요.');
  const raw = workspace.serverRoom.layout;
  const originals = new Map(raw.seats.map(seat => [seat.id, seat]));
  const oldDesks = new Set(raw.seats.map(seat => seat.deskId));
  const usedIds = new Set(raw.objects.map(object => object.id));
  const movements = new Map<string, { x: number; y: number }>();
  const additions: Room04['objects'] = [];
  const seats = layout.seats.map(seat => {
    const original = originals.get(seat.seatId);
    if (original) {
      if (original.deskId) {
        // 저장 좌표와 같은 mm 정밀도로 비교해 동일 이동의 부동소수 오차를 없앤다.
        const delta = { x: r3(seat.posXM - original.x), y: r3(seat.posYM - original.y) };
        const previous = movements.get(original.deskId);
        if (previous && (previous.x !== delta.x || previous.y !== delta.y)) throw new ApiError(409, '하나의 책상을 공유하는 좌석은 함께 이동해 주세요.');
        movements.set(original.deskId, delta);
      }
      return { ...original, label: seat.label, x: seat.posXM, y: seat.posYM };
    }
    const generated = toRoom04({ ...layout, seats: [seat], name: workspace.serverRoom.name, widthM: raw.width, depthM: raw.depth, heightM: raw.height, deskHM: layout.deskHM ?? 0.75 });
    let deskId = `desk-${seat.seatId}`; let suffix = 1;
    while (usedIds.has(deskId)) deskId = `desk-${seat.seatId}-${suffix++}`;
    usedIds.add(deskId);
    additions.push({ ...generated.objects[0], id: deskId });
    return { ...generated.seats[0], deskId };
  });
  const retainedDesks = new Set(seats.map(seat => seat.deskId));
  const objects = raw.objects.filter(object => !oldDesks.has(object.id) || retainedDesks.has(object.id)).map(object => {
    const delta = movements.get(object.id);
    return delta && (delta.x || delta.y) ? { ...object, x: r3(object.x + delta.x), y: r3(object.y + delta.y) } : object;
  });
  // 배치 확인(02) 화면의 저장은 감독관이 배치를 확인했다는 뜻이라 confirmed:true. 영상 등록 저장(saveServerRoom)은 확인 전이라 false 그대로 (S15P31B104-112)
  return call<{ roomId: string; layoutVersion: number; confirmed: boolean }>('PUT', `/rooms/${encodeURIComponent(currentRoom)}/layout`, { expectedVersion: workspace.serverRoom.layoutVersion, confirmed: true,
    layout: { ...raw, seats, objects: [...objects, ...additions] } });
}

/**
 * 센서·구역 지정(03)에서 옮긴 구역을 서버 배치에 저장한다. 바뀐 게 없으면 요청하지 않고 null.
 * 03 화면은 구역을 옮기기만 하므로(추가·삭제 없음) 옮긴 구역만 사각형으로 바꾸고, 나머지 구역·좌석·책상은 서버 값 그대로 둔다.
 * room 은 화면을 열 때 읽은 고사실이라, 그사이 다른 곳에서 배치를 바꿨으면 서버가 버전 충돌(409)로 막는다.
 */
export async function saveRoomZones(room: RoomDetail, zones: Zone[]) {
  const raw = room.layout;
  const original = new Map(fromRoom04(raw, room.layoutVersion, []).zones.map((z) => [z.zoneId, z]));
  const moved = new Map(zones.filter((z) => {
    const o = original.get(z.zoneId);
    return o && (o.xM !== z.xM || o.yM !== z.yM);
  }).map((z) => [z.zoneId, z]));
  if (!moved.size) return null;
  const next = raw.zones.map((z) => {
    const m = moved.get(z.id);
    return m ? { ...z, ...toZone(m, raw.width, raw.depth) } : z;
  });
  return call<{ roomId: string; layoutVersion: number; confirmed: boolean }>('PUT', `/rooms/${encodeURIComponent(room.roomId)}/layout`,
    { expectedVersion: room.layoutVersion, confirmed: room.confirmed ?? false, layout: { ...raw, zones: next } });
}
