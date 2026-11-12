import type { Api } from '../client';
import {
  ApiError,
  type BaselineEvent,
  type DetectionTestEvent,
  type EnvSignal,
  type NewSignal,
  type ProctorHome,
  type RoomLayout,
  type SensorNode,
  type SetupStep,
} from '../types';
import { scanLayout } from '../../lib/grid';
import { MIN_USED_SENSORS, usedSensors } from '../../lib/sensorUse';
import { db, emptyBaseline, loadCloud, save, saveCloud } from './db';
import { getToken } from '../token';

/** 네트워크처럼 보이게 약간 늦게 응답 */
const delay = <T,>(value: T, ms = 250) =>
  new Promise<T>((resolve) => setTimeout(() => resolve(structuredClone(value)), ms));

const normalizeCode = (code: string) => code.replace(/[^0-9a-z]/gi, '').toUpperCase();

function currentUser() {
  const d = db();
  const token = getToken();
  const userId = token ? d.sessions[token] : undefined;
  const user = d.users.find((u) => u.userId === userId);
  if (!user) throw new ApiError(401, '다시 로그인해 주세요');
  return user;
}

function requireRoom() {
  const d = db();
  if (!d.room || !d.layout) throw new ApiError(409, '고사실 정보를 먼저 입력해 주세요');
  return { room: d.room, layout: d.layout };
}

function sensorsStep(sensors: SensorNode[], online: number, offline: string[], layoutConfirmed: boolean): SetupStep {
  const excluded = sensors.filter((s) => s.status !== 'online' && s.excluded).map((s) => s.name);
  const missing = offline.filter((name) => !excluded.includes(name));
  if (missing.length === 0)
    return { key: 'sensors', state: 'done', summary: `${online} / ${sensors.length} 온라인${excluded.length ? ` · ${excluded.join('·')} 제외` : ''}` };
  return { key: 'sensors', state: layoutConfirmed ? 'warn' : 'todo', summary: `${missing.join('·')} 미연결 · ${online} / ${sensors.length} 온라인` };
}

function computeSteps(): SetupStep[] {
  const d = db();
  // 배치에 등록한 센서만 본다 (센서·구역 지정에서 뺀 센서는 끊겨 있어도 막지 않는다)
  const sensors = usedSensors(d.sensors, d.layout);
  const online = sensors.filter((s) => s.status === 'online').length;
  const offline = sensors.filter((s) => s.status !== 'online').map((s) => s.name);
  const seats = d.layout?.seats.length ?? 0;
  return [
    {
      key: 'room',
      state: d.room ? 'done' : 'todo',
      summary: d.room ? `${d.room.name} · 영상 등록 ${d.room.widthM.toFixed(1)} × ${d.room.depthM.toFixed(1)} m` : '교실 영상 등록하기',
    },
    {
      key: 'layout',
      state: d.layoutConfirmed ? 'done' : 'todo',
      summary: d.layoutConfirmed && d.layout ? `${seats}석 · ${new Set(d.layout.seats.map((x) => x.rowNo)).size}행` : '좌석 위치·번호 확인',
    },
    // 03 센서·구역 지정 → 04 센서 연결 (S15P31B104-199). 쓸 센서를 먼저 정해야 연결 확인 대상이 정해진다
    {
      key: 'placement',
      state: d.placementSaved ? 'done' : 'todo',
      summary: d.placementSaved ? `센서 ${d.layout?.sensors.length ?? 0} · 감독관 위치` : '평면도에 센서·감독관 위치 지정',
    },
    // B-07a 로 뺀 센서는 끊겨 있어도 이 단계를 막지 않는다
    // 연결 경고는 03 센서·구역 지정을 마친 뒤에 띄운다. 그 전에는 쓸 센서가 정해지지 않았다
    sensorsStep(sensors, online, offline, d.layoutConfirmed && d.placementSaved),
    {
      key: 'baseline',
      state: d.baseline.completed ? 'done' : 'todo',
      summary: d.baseline.completed ? '빈 교실 측정 · 입실 후 확인 완료' : '당일 08:00 빈 교실 측정 → 매 교시 시작 전 입실 후 확인',
    },
  ];
}

// ---------- 센서 heartbeat 시뮬레이터 ----------
type Listener = (nodes: SensorNode[]) => void;
const listeners = new Set<Listener>();
let ticker: ReturnType<typeof setInterval> | null = null;
const baseRssi: Record<number, number> = { 1: -48, 2: -52, 3: -55, 4: -61 };

function tick() {
  const d = db();
  const now = new Date().toISOString();
  for (const s of d.sensors) {
    if (s.status !== 'online') continue;
    // 1초마다 heartbeat. RSSI 는 ±2 dBm 정도 흔들린다
    if (Math.random() < 0.7) {
      s.lastSeenAt = now;
      s.lastRssi = baseRssi[s.sensorNodeId] + Math.round((Math.random() - 0.5) * 4);
    }
  }
  save();
  listeners.forEach((l) => l(structuredClone(usedSensors(d.sensors, d.layout))));
}

// ---------- 기준선 측정 시뮬레이터 ----------
const ENV_SIGNALS: EnvSignal[] = [
  ...Array.from({ length: 6 }, (_, i) => ({ shortIdentifier: `ap-school-${i + 1}`, signalType: 'wifi' as const, category: '학교 공유기', rssiAvg: -60 - i * 3 })),
  ...Array.from({ length: 9 }, (_, i) => ({ shortIdentifier: `ap-near-${i + 1}`, signalType: 'wifi' as const, category: '옆 교실·복도 Wi-Fi', rssiAvg: -72 - i * 2 })),
  ...Array.from({ length: 6 }, (_, i) => ({ shortIdentifier: `ble-env-${i + 1}`, signalType: 'ble' as const, category: 'BLE 비콘·기타', rssiAvg: -78 - i * 2 })),
];

function suspiciousSignals(layout: RoomLayout): NewSignal[] {
  // 실제로는 위치 추정 모델이 채운다(2차). 지금은 앞쪽·뒤쪽 좌석 하나씩 고른다
  const front = layout.seats.find((s) => s.rowNo === 1 && s.colNo === 2) ?? layout.seats[0];
  const back = layout.seats[layout.seats.length - 2] ?? layout.seats[layout.seats.length - 1];
  return [
    { shortIdentifier: 'ble-3f9a', signalType: 'ble', label: 'BLE 기기', rssi: -58, pattern: '계속 감지', firstSeenAt: '', areaHint: '교실 앞쪽', nearSeatLabel: front?.label ?? null },
    { shortIdentifier: 'wifi-hidden-77c1', signalType: 'wifi', label: 'Wi-Fi 기기 (SSID 숨김)', rssi: -66, pattern: '접속 시도', firstSeenAt: '', areaHint: '교실 뒤쪽', nearSeatLabel: back?.label ?? null },
  ];
}

const fmtTime = (d: Date) => d.toTimeString().slice(0, 5);

export const mockApi: Api = {
  async login(name, code) {
    const d = db();
    const user = d.users.find((u) => u.code === normalizeCode(code));
    if (!user || user.name !== name.trim()) {
      await delay(null, 400);
      throw new ApiError(401, '이름이나 접속 코드가 맞지 않아요');
    }
    const token = `mock-${crypto.randomUUID()}`;
    d.sessions[token] = user.userId;
    d.lastLoginAt = new Date().toISOString();
    save();
    const { code: _c, ...publicUser } = user;
    return delay({ token, user: publicUser });
  },

  async logout() {
    const token = getToken();
    if (token) delete db().sessions[token];
    save();
  },

  async me() {
    const { code: _c, ...user } = currentUser();
    return delay(user, 120);
  },

  async updateMe(input) {
    const user = currentUser();
    if (!input.name.trim()) throw new ApiError(400, '이름을 입력해 주세요');
    if (!/^\S+@\S+\.\S+$/.test(input.email)) throw new ApiError(400, '이메일 형식을 확인해 주세요');
    Object.assign(user, { name: input.name.trim(), email: input.email.trim(), organizationName: input.organizationName.trim() });
    save();
    const { code: _c, ...publicUser } = user;
    return delay(publicUser);
  },

  async accessCode() {
    const user = currentUser();
    return delay({
      maskedCode: `•••• – ••${user.code.slice(-2)}`,
      role: user.role,
      validFrom: '2026-10-01T00:00:00+09:00',
      validTo: '2026-11-19T23:59:59+09:00',
    });
  },

  async loginHistory() {
    const user = currentUser();
    return delay({
      lastLoginAt: db().lastLoginAt ?? new Date().toISOString(),
      location: 'SSAFY 대전캠퍼스',
      permissions: user.role === 'hq_admin' ? '대시보드 · 실시간 탐지 · 리포트' : '고사실 등록 · 시험 전 점검',
    });
  },

  async requestCodeReissue() {
    currentUser();
    await delay(null, 500);
  },

  async getHome() {
    const user = currentUser();
    const d = db();
    const home: ProctorHome = {
      exam: d.exam,
      room: d.room,
      proctorName: user.name,
      periods: d.periods,
      steps: computeSteps(),
      layout: d.layout,
      sensors: d.sensors,
    };
    return delay(home);
  },

  async importScanLayout(input) {
    currentUser();
    const d = db();
    if (!input.name.trim()) throw new ApiError(400, '고사실 이름을 입력해 주세요');
    if (!(input.widthM >= 3 && input.widthM <= 30 && input.depthM >= 3 && input.depthM <= 30))
      throw new ApiError(400, '스캔한 교실 크기가 3~30 m 범위를 벗어나요. 다시 스캔해 주세요');
    if (input.seats.length === 0) throw new ApiError(400, '좌석이 하나 이상 있어야 해요');
    d.room = { examRoomId: 1, name: input.name.trim(), building: d.room?.building ?? '내선 202', widthM: input.widthM, depthM: input.depthM };
    // 수거함·감독관은 다음 단계에서 옮긴다. 센서는 스캔 마커로 찾은 위치, 못 찾은 센서는 새 교실 모서리
    d.layout = scanLayout(input, d.sensors.map((s) => s.sensorNodeId), (d.layout?.versionNo ?? 0) + 1);
    d.layoutConfirmed = false;
    d.placementSaved = false;
    save();
    saveCloud(input.cloud ?? null);
    return delay(d.layout);
  },

  async getLayout() {
    currentUser();
    return delay(db().layout);
  },

  async getRoomCloud() {
    currentUser();
    // 1 MB 남짓이라 복사하지 않고 넘긴다 (화면은 읽기만 한다)
    return new Promise((resolve) => setTimeout(() => resolve(loadCloud()), 250));
  },

  async saveLayout(layout) {
    currentUser();
    const { layout: prev } = requireRoom();
    if (layout.seats.length === 0) throw new ApiError(400, '좌석이 하나 이상 있어야 해요');
    const d = db();
    d.layout = { ...layout, versionNo: prev.versionNo + 1 };
    d.layoutConfirmed = true;
    save();
    return delay(d.layout);
  },

  async listSensors() {
    currentUser();
    return delay(db().sensors);
  },

  async reconnectSensor(id) {
    currentUser();
    const d = db();
    const s = d.sensors.find((x) => x.sensorNodeId === id);
    if (!s) throw new ApiError(404, '센서를 찾을 수 없어요');
    s.status = 'connecting';
    save();
    tick();
    // 2.5초 뒤 연결 성공 (목업은 항상 성공)
    setTimeout(() => {
      s.status = 'online';
      s.lastRssi = baseRssi[id];
      s.lastSeenAt = new Date().toISOString();
      // B-07a 빼고 진행했던 센서도 다시 연결되면 자동으로 포함한다
      s.excluded = null;
      save();
      tick();
    }, 2500);
    await delay(null, 150);
  },

  async excludeSensor(id, reason) {
    currentUser();
    const d = db();
    const s = d.sensors.find((x) => x.sensorNodeId === id);
    if (!s) throw new ApiError(404, '센서를 찾을 수 없어요');
    if (s.status === 'online') throw new ApiError(409, '연결된 센서는 뺄 수 없어요');
    s.excluded = { reason, excludedAt: new Date().toISOString() };
    save();
    tick();
    await delay(null, 150);
  },

  subscribeSensors(onChange) {
    listeners.add(onChange);
    // 구독 시작 시점에 온라인 노드는 방금 heartbeat 를 보낸 것으로 본다
    const now = new Date().toISOString();
    for (const s of db().sensors) if (s.status === 'online') s.lastSeenAt = now;
    onChange(structuredClone(usedSensors(db().sensors, db().layout)));
    if (!ticker) ticker = setInterval(tick, 1000);
    return () => {
      listeners.delete(onChange);
      if (listeners.size === 0 && ticker) {
        clearInterval(ticker);
        ticker = null;
      }
    };
  },

  async savePlacement(sensors, zones) {
    currentUser();
    const { room, layout } = requireRoom();
    const outside = sensors.find((s) => s.posXM < 0 || s.posYM < 0 || s.posXM > room.widthM || s.posYM > room.depthM);
    if (outside) throw new ApiError(400, '센서는 교실 안에 있어야 해요');
    const d = db();
    if (sensors.length < MIN_USED_SENSORS) throw new ApiError(400, `센서는 ${MIN_USED_SENSORS}개 이상 있어야 해요`);
    if (sensors.some((s) => !d.sensors.some((n) => n.sensorNodeId === s.sensorNodeId))) throw new ApiError(400, '등록되지 않은 센서가 있어요');
    d.layout = { ...layout, sensors, zones, versionNo: layout.versionNo + 1 };
    d.placementSaved = true;
    save();
    return delay(d.layout);
  },

  async getBaseline() {
    currentUser();
    return delay(db().baseline);
  },

  startBaseline(type, onEvent) {
    const d = db();
    const { layout } = requireRoom();
    const b = d.baseline;
    const total = b.durationSec;
    let elapsed = 0;
    let pending: NewSignal[] = [];
    if (type === 'empty') {
      Object.assign(b, emptyBaseline());
      b.empty.status = 'measuring';
      d.afterEntryRuns = 0;
      d.allowed = [];
    } else {
      if (b.empty.status !== 'done') throw new ApiError(409, '빈 교실 측정을 먼저 해 주세요');
      b.afterEntry.status = 'measuring';
      b.newSignals = [];
      b.completed = false;
      // 첫 측정에서는 수상한 기기 2개가 잡히고, 수거 후 다시 재면 사라진다
      pending = d.afterEntryRuns === 0 ? suspiciousSignals(layout).filter((s) => !d.allowed.includes(s.shortIdentifier)) : [];
      d.afterEntryRuns += 1;
    }
    save();
    const emit = (e: BaselineEvent) => onEvent(structuredClone(e));
    const timer = setInterval(() => {
      elapsed += 1;
      emit({ type: 'progress', elapsedSec: elapsed, durationSec: total });
      if (type === 'after_entry') {
        // 측정 중간쯤에 하나씩 등장
        const at = [Math.round(total * 0.35), Math.round(total * 0.65)];
        pending.forEach((sig, i) => {
          if (elapsed === at[i]) {
            const s = { ...sig, firstSeenAt: new Date().toISOString() };
            b.newSignals.push(s);
            emit({ type: 'signal', signal: s });
          }
        });
      }
      if (elapsed >= total) {
        clearInterval(timer);
        const when = fmtTime(new Date());
        if (type === 'empty') {
          b.empty = { status: 'done', measuredAt: when, envCount: ENV_SIGNALS.length };
          b.envSignals = ENV_SIGNALS;
        } else {
          b.afterEntry = { status: 'done', measuredAt: when };
        }
        save();
        emit({ type: 'done', state: b });
      }
    }, 1000);
    return () => {
      clearInterval(timer);
      if (elapsed < total) {
        if (type === 'empty') b.empty.status = 'idle';
        else b.afterEntry.status = 'idle';
        save();
      }
    };
  },

  async allowDevice(shortIdentifier, reason) {
    currentUser();
    if (!reason.trim()) throw new ApiError(400, '예외 사유를 입력해 주세요');
    const d = db();
    d.allowed.push(shortIdentifier);
    d.baseline.newSignals = d.baseline.newSignals.filter((s) => s.shortIdentifier !== shortIdentifier);
    save();
    return delay(d.baseline);
  },

  async completeBaseline() {
    currentUser();
    const b = db().baseline;
    if (b.afterEntry.status !== 'done' || b.newSignals.length > 0) throw new ApiError(409, '새로 감지된 신호가 0이 되어야 완료할 수 있어요');
    b.completed = true;
    save();
    await delay(null);
  },

  startDetectionTest(onEvent) {
    const d = db();
    const { layout } = requireRoom();
    // 목업: 4초 뒤 아무 좌석 하나를 "찾았다"고 알린다. 실서버는 위치 추정 결과를 보낸다
    const seat = layout.seats[Math.floor(Math.random() * layout.seats.length)] ?? null;
    const sensorNames = usedSensors(d.sensors, layout).filter((s) => s.status === 'online').map((s) => s.name);
    let elapsed = 0;
    const emit = (e: DetectionTestEvent) => onEvent(structuredClone(e));
    const timer = setInterval(() => {
      elapsed += 1;
      if (elapsed < 4) return emit({ type: 'progress', elapsedSec: elapsed });
      clearInterval(timer);
      emit({ type: 'detected', seatLabel: seat?.label ?? null, likelihood: '높음', elapsedSec: elapsed, sensorNames });
    }, 1000);
    return () => clearInterval(timer);
  },
};
