import { DESK_FORWARD } from '../lib/grid';
import { setToken } from './token';
import { ApiError, type RoomLayout, type ScanLayoutInput, type SensorPlacement, type User, type Zone, type ZoneType } from './types';

/**
 * service-api(/api/v1) 직접 연결. 앱 전체 공통 adapter(S15P31B104-109) 전까지 로그인·고사실 배치·점군만 여기로 주고받는다.
 * 기관 계정은 본부 화면을 BE 데이터로 그리고, 감독관(개발 서버 테스트 로그인 S15P31B104-145)은 영상 등록 결과를 배정 고사실에 저장한다.
 * 기관·배정 범위는 BE 가 토큰으로 막는다 (다른 기관·미배정 고사실 403).
 */
export const SERVICE_API = import.meta.env.VITE_SERVICE_API === 'true';

const KEY = 'signull.serviceToken';
const storage = {
  get: () => {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  set: (token: string | null) => {
    try {
      if (token) localStorage.setItem(KEY, token);
      else localStorage.removeItem(KEY);
    } catch {
      // 저장이 막힌 환경에서는 새로고침 시 다시 로그인
    }
  },
};
export const hasServiceToken = () => storage.get() !== null;

export async function serviceRequest<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  signal?.throwIfAborted();
  const token = storage.get();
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
  name: string;
  role: string;
  organizationId: string;
  /** 서버의 현재 소속기관명. 배포 전 구버전 응답에서는 없을 수 있다. */
  organizationName?: string;
  /** 감독관의 배정 고사실. 기관 계정은 빈 배열 */
  roomIds: string[];
}
/** 감독관은 감독관 화면, 나머지(기관·본부)는 본부 화면 */
const toUser = (me: ServerMe): User => ({
  userId: Number(me.organizationId),
  name: me.name,
  email: '',
  organizationName: me.organizationName ?? '',
  role: me.role === 'PROCTOR' ? 'proctor' : 'hq_admin',
  createdAt: '',
});

export async function serviceLogin(loginId: string, password: string): Promise<User> {
  const { accessToken } = await call<{ accessToken: string }>('POST', '/auth/organization/login', { loginId, password });
  storage.set(accessToken);
  return serviceMe();
}
/** 개발 서버 감독관 로그인 (docs/dev-proctor-login.md). 코드는 16진 8자리라 목업 코드는 여기로 보내지 않는다 */
export const isServerProctorCode = (code: string) => /^[0-9a-f]{8}$/i.test(code.replace(/[^0-9a-z]/gi, ''));
export async function serviceProctorLogin(name: string, code: string): Promise<User> {
  const c = code.replace(/[^0-9a-z]/gi, '');
  const { accessToken } = await call<{ accessToken: string }>('POST', '/auth/dev/proctor/login', { name: name.trim(), accessCode: `${c.slice(0, 4)}-${c.slice(4)}` });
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
  layout: Room04;
}

const ZONE_TYPES: ZoneType[] = ['collection', 'proctor', 'lectern', 'door', 'window', 'fixed', 'obstacle'];
const ZONE_LABEL: Record<ZoneType, string> = { collection: '물품 보관', proctor: '감독관', lectern: '교탁', door: '문', window: '창문', fixed: '고정 구역', obstacle: '장애물' };
/** 문·창문은 벽 위 선분(두께 0)이라 서버 다각형이 되게 이만큼 두께를 준다 (m) */
const ZONE_MIN = 0.05;

const r3 = (v: number) => Math.round(v * 1000) / 1000;
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
const median = (v: number[], fallback: number) => (v.length ? [...v].sort((a, b) => a - b)[v.length >> 1] : fallback);

/** BE 배치 → 화면 배치. 좌석 회전은 연결된 책상 회전. 구역은 다각형을 감싸는 사각형 */
export function fromRoom04(l: Room04, versionNo: number, sensors: SensorPlacement[]): RoomLayout {
  const desks = new Map(l.objects.filter((o) => o.type === 'DESK').map((o) => [o.id, o]));
  return {
    roomLayoutId: 0,
    versionNo,
    source: 'scan',
    deskWM: median([...desks.values()].map((d) => d.width), 0.6),
    deskDM: median([...desks.values()].map((d) => d.depth), 0.45),
    heightM: l.height,
    walls: [],
    seats: l.seats.map((s) => ({ seatId: s.id, label: s.label, posXM: s.x, posYM: s.y, rowNo: null, colNo: null, rotDeg: desks.get(s.deskId ?? '')?.rotation ?? 0 })),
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
export function toRoom04(input: ScanLayoutInput): Room04 {
  const { widthM: W, depthM: D, deskWM: w, deskDM: d } = input;
  const objects: Room04['objects'] = [];
  const seats: Room04['seats'] = input.seats.map((s, i) => {
    const rad = (s.rotDeg * Math.PI) / 180;
    const hx = (Math.abs(Math.cos(rad)) * w + Math.abs(Math.sin(rad)) * d) / 2;
    const hy = (Math.abs(Math.sin(rad)) * w + Math.abs(Math.cos(rad)) * d) / 2;
    const cx = clamp(s.posXM + Math.sin(rad) * DESK_FORWARD, hx, W - hx);
    const cy = clamp(s.posYM - Math.cos(rad) * DESK_FORWARD, hy, D - hy);
    const rotation = ((((s.rotDeg + 180) % 360) + 360) % 360) - 180;
    const id = `desk-${String(i + 1).padStart(3, '0')}`;
    objects.push({ id, type: 'DESK', x: r3(cx - w / 2), y: r3(cy - d / 2), width: w, depth: d, rotation: rotation === -180 ? 180 : rotation });
    return { id: s.seatId, label: s.label, x: r3(clamp(s.posXM, 0, W)), y: r3(clamp(s.posYM, 0, D)), deskId: id };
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


/** 영상 작업을 시작/복원할 배정 고사실. 현재 화면 계약에 따라 첫 배정을 사용한다. */
export async function getServerVideoRoomId(signal?: AbortSignal): Promise<string> {
  const me = await call<ServerMe>('GET', '/me', undefined, signal);
  if (me.role !== 'PROCTOR' || !me.roomIds[0]) throw new ApiError(403, '영상 등록을 진행할 배정 고사실이 없어요');
  return me.roomIds[0];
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
  if (expectedRoomId !== undefined && await getServerVideoRoomId(signal) !== expectedRoomId) {
    throw new ApiError(409, '배정 고사실이 바뀌었어요. 영상 등록 화면을 다시 열어 주세요');
  }
  const room = expectedRoomId !== undefined ? await saveCall<RoomDetail>('GET', `/rooms/${expectedRoomId}`) : await myRoom();
  if (!room) throw new ApiError(404, '서버에 저장할 고사실이 없어요');
  await saveCall('DELETE', `/rooms/${room.roomId}/cloud`);
  await saveCall('PUT', `/rooms/${room.roomId}/layout`, { expectedVersion: room.layoutVersion, layout: toRoom04(input), confirmed: false });
  const c = input.cloud;
  if (c) await saveCall('PUT', `/rooms/${room.roomId}/cloud`, { count: c.count, positions: c.positions, colors: c.colors, board: c.board });
}
