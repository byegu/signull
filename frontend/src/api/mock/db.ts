import type { BaselineState, Exam, ExamPeriod, ExamRoom, RoomCloud, RoomLayout, SensorNode, User } from '../types';

/** 목업 서버의 상태. localStorage 에 저장해서 새로고침해도 흐름이 이어진다 */
export interface MockDb {
  users: (User & { code: string })[];
  sessions: Record<string, number | string>; // token → userId
  exam: Exam;
  periods: ExamPeriod[];
  room: ExamRoom | null;
  layout: RoomLayout | null;
  layoutConfirmed: boolean;
  placementSaved: boolean;
  sensors: SensorNode[];
  baseline: BaselineState;
  afterEntryRuns: number;
  allowed: string[];
  lastLoginAt: string | null;
}

/** v2: 배치가 스캔 전용(책상 크기·벽 윤곽)으로 바뀜 */
const KEY = 'signull.mock.v2';
const SESSION_KEY = 'signull.mock.sessions';

/** 데모용 접속 코드. 로그인 화면 안내에도 같은 값을 쓴다 */
export const DEMO_LOGINS = {
  proctor: { name: '홍길동', code: '7KQ2M9XD' },
  hq_admin: { name: '이본부', code: 'HQ2M4TH0' },
} as const;

export function emptyBaseline(): BaselineState {
  return {
    periodNo: 0,
    empty: { status: 'idle', measuredAt: null, envCount: 0 },
    afterEntry: { status: 'idle', measuredAt: null },
    durationSec: 12,
    envSignals: [],
    newSignals: [],
    completed: false,
  };
}

function seedUsers(): MockDb['users'] {
  return [
    {
      userId: 1,
      name: DEMO_LOGINS.proctor.name,
      email: 'proctor@example.com',
      organizationName: 'SSAFY',
      role: 'proctor',
      createdAt: '2026-09-01T09:00:00+09:00',
      code: DEMO_LOGINS.proctor.code,
    },
    {
      userId: 2,
      name: DEMO_LOGINS.hq_admin.name,
      email: 'hq@example.com',
      organizationName: '시험장 본부',
      role: 'hq_admin',
      createdAt: '2026-09-01T09:00:00+09:00',
      code: DEMO_LOGINS.hq_admin.code,
    },
  ];
}

function seed(): MockDb {
  return {
    users: seedUsers(),
    sessions: {},
    exam: { examId: 1, name: '2026 대학수학능력시험', examDate: '2026-11-19' },
    periods: [
      { periodId: 10, periodNo: 0, subject: '기준선', startAt: '08:00', endAt: null },
      { periodId: 11, periodNo: 1, subject: '국어', startAt: '08:40', endAt: '10:00' },
      { periodId: 12, periodNo: 2, subject: '수학', startAt: '10:30', endAt: '12:10' },
      { periodId: 13, periodNo: 3, subject: '영어', startAt: '13:10', endAt: '14:20' },
      { periodId: 14, periodNo: 4, subject: '한국사·탐구', startAt: '14:50', endAt: '16:37' },
      { periodId: 15, periodNo: 5, subject: '제2외국어', startAt: '17:05', endAt: '17:45' },
    ],
    room: null,
    layout: null,
    layoutConfirmed: false,
    placementSaved: false,
    sensors: [
      { sensorNodeId: 1, name: 'S1', positionHint: '좌측 앞', macSuffix: '3A:1F', status: 'online', lastRssi: -48, lastSeenAt: null },
      { sensorNodeId: 2, name: 'S2', positionHint: '우측 앞', macSuffix: '7C:02', status: 'offline', lastRssi: null, lastSeenAt: null },
      { sensorNodeId: 3, name: 'S3', positionHint: '좌측 뒤', macSuffix: '91:E4', status: 'online', lastRssi: -55, lastSeenAt: null },
      { sensorNodeId: 4, name: 'S4', positionHint: '우측 뒤', macSuffix: '5B:A8', status: 'online', lastRssi: -61, lastSeenAt: null },
      { sensorNodeId: 5, name: 'S5', positionHint: '좌측 가운데', macSuffix: 'C4:6D', status: 'online', lastRssi: -52, lastSeenAt: null },
      { sensorNodeId: 6, name: 'S6', positionHint: '우측 가운데', macSuffix: 'E2:19', status: 'online', lastRssi: -58, lastSeenAt: null },
    ],
    baseline: emptyBaseline(),
    afterEntryRuns: 0,
    allowed: [],
    lastLoginAt: null,
  };
}

let cache: MockDb | null = null;

export function db(): MockDb {
  if (cache) return cache;
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) cache = JSON.parse(raw) as MockDb;
  } catch {
    cache = null;
  }
  if (!cache) cache = seed();
  // 공유 목업 데이터와 인증은 별개다. 다른 탭이 목업을 저장해도 이 탭의 로그인을 유지한다.
  cache.sessions = {};
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    if (raw) cache.sessions = JSON.parse(raw) as MockDb['sessions'];
  } catch {
    // 복원할 세션이 없으면 다시 로그인한다.
  }
  // 본부 계정이 생기기 전에 저장된 목업 데이터에도 데모 계정을 채운다
  for (const u of seedUsers()) {
    if (!cache.users.some((x) => x.userId === u.userId)) cache.users.push(u);
  }
  // 센서 4개일 때 저장된 목업 데이터에도 늘어난 센서(S5·S6)를 채운다 (기준 6개)
  for (const s of seed().sensors) {
    if (!cache.sensors.some((x) => x.sensorNodeId === s.sensorNodeId)) cache.sensors.push(s);
  }
  // 오프라인 센서의 last seen 은 "4분 전"처럼 보이게 시작 시각을 맞춘다
  const now = Date.now();
  for (const s of cache.sensors) {
    if (!s.lastSeenAt) s.lastSeenAt = new Date(now - (s.status === 'offline' ? 240_000 : 2_000)).toISOString();
    // 재연결 중에 새로고침하면 완료 타이머가 사라져 connecting 에 멈춘다. 새 페이지에서는 재연결이 끝난 것으로 본다
    if (s.status === 'connecting') {
      s.status = 'online';
      s.lastRssi = s.lastRssi ?? -52;
      s.lastSeenAt = new Date(now).toISOString();
    }
  }
  return cache;
}

export function save() {
  if (!cache) return;
  try {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(cache.sessions));
  } catch {
    // 현재 탭 메모리의 세션은 유지한다.
  }
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...cache, sessions: {} }));
  } catch {
    // 시크릿 창 등에서 저장이 막혀도 메모리 상태로 계속 동작
  }
}

export function resetMockDb() {
  cache = seed();
  save();
  saveCloud(null);
}

/** 실제 교실 점군은 1 MB 남짓이라 배치와 따로 둔다 (배치를 저장할 때마다 다시 쓰지 않게) */
const CLOUD_KEY = 'signull.mock.cloud';
let cloudCache: RoomCloud | null | undefined;

export function loadCloud(): RoomCloud | null {
  if (cloudCache !== undefined) return cloudCache;
  try {
    const raw = localStorage.getItem(CLOUD_KEY);
    cloudCache = raw ? (JSON.parse(raw) as RoomCloud) : null;
  } catch {
    cloudCache = null;
  }
  return cloudCache;
}

export function saveCloud(cloud: RoomCloud | null) {
  cloudCache = cloud;
  try {
    if (cloud) localStorage.setItem(CLOUD_KEY, JSON.stringify(cloud));
    else localStorage.removeItem(CLOUD_KEY);
  } catch {
    // 저장 공간이 모자라도 이번 탭에서는 메모리로 보인다
  }
}
