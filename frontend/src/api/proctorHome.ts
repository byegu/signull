import { USE_MOCK } from '.';
import { db, save } from './mock/db';
import { roomCloud, type HqExamDetail } from './hq';
import { fromRoom04, roomSensors, serviceRequest, type Room04 } from './service';
import { getToken } from './token';
import { ApiError, type ExamPeriod, type ExamRoom, type ProctorHome, type RoomCloud, type RoomLayout, type Seat, type SensorNode, type SensorPlacement, type SetupStep } from './types';
import { MIN_USED_SENSORS, usedSensors } from '../lib/sensorUse';

/**
 * 감독관 홈(B-01)·사이드바가 읽는 자료. 서버의 시험·교시·배정 고사실·배치를 홈 화면 모양으로 준다.
 * 센서·구역 지정·센서 연결(03~04) 진행도 서버 고사실 센서로 판정한다 (preparationSteps).
 */

interface Me { role: string; name: string; examId?: string | null; examName?: string | null; roomIds: string[] }
interface RoomDetail { roomId: string; name: string; layoutVersion: number; confirmed: boolean; layout: Room04 }

const KST = 'Asia/Seoul';
const hhmm = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso)).replace(/^24:/, '00:');
const subjectOf = (name: string) => name.replace(/^\s*\d+\s*교시\s*/, '').trim() || name;
const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: KST }).format(new Date());

const PREPARATION_TODO: SetupStep[] = [
  { key: 'placement', state: 'todo', summary: '평면도에 센서 위치 지정' },
  { key: 'sensors', state: 'todo', summary: '센서 연결' },
];

/**
 * 03·04 진행을 서버 고사실 센서로 판정한다. 어느 브라우저·기기로 들어와도 같은 결과다.
 * - 03 센서·구역 지정: 쓸 센서(사용 중이고 위치가 있는 센서)가 MIN_USED_SENSORS 개 이상 저장돼 있으면 완료
 * - 04 센서 연결: 03 을 마친 뒤 쓸 센서가 모두 온라인이면 완료, 하나라도 끊겨 있으면 배치 확인 뒤에는 경고
 */
export function preparationSteps(nodes: SensorNode[], placements: SensorPlacement[], layoutConfirmed: boolean): SetupStep[] {
  const placed = placements.length >= MIN_USED_SENSORS;
  if (!placed) return PREPARATION_TODO;
  const used = usedSensors(nodes, { sensors: placements });
  const online = used.filter((s) => s.status === 'online').length;
  const missing = used.filter((s) => s.status !== 'online').map((s) => s.name);
  return [
    { key: 'placement', state: 'done', summary: `센서 ${placements.length}개` },
    missing.length === 0
      ? { key: 'sensors', state: 'done', summary: `${online} / ${used.length} 온라인` }
      : { key: 'sensors', state: layoutConfirmed ? 'warn' : 'todo', summary: `${missing.join('·')} 미연결 · ${online} / ${used.length} 온라인` },
  ];
}

/** 서버 배치는 좌석 행 번호가 없어 앞뒤 위치(y)가 0.6 m 넘게 벌어지면 다른 행으로 센다 */
export function rowCount(seats: Pick<Seat, 'posYM'>[]) {
  const ys = seats.map((s) => s.posYM).sort((a, b) => a - b);
  return ys.reduce((rows, y, i) => (i === 0 || y - ys[i - 1] > 0.6 ? rows + 1 : rows), 0);
}

async function firstRoom(): Promise<{ me: Me; roomId: string }> {
  const me = await serviceRequest<Me>('GET', '/me');
  if (me.role !== 'PROCTOR' || !me.roomIds.length) throw new ApiError(403, '배정된 고사실이 없어요. 본부에 확인해 주세요.');
  return { me, roomId: me.roomIds[0] };
}

const KEPT_ZONES = new Set(['collection', 'proctor']);

/**
 * ponytail: 센서·구역 화면은 목업 DB의 고사실을 본다. 서버에 등록한 고사실·배치를 목업에 옮겨 둬야 이어서 진행할 수 있다.
 * - 같은 고사실에서 배치만 바뀌면 목업에서 지정한 센서·수거함·감독관 위치를 새 배치에 이어 붙인다
 * - 고사실이 바뀌거나 서버 배치가 없으면 구역 지정을 처음부터 다시 하게 비운다
 * 공통 adapter(109)가 오면 뺀다
 */
function mirrorToMock(room: ExamRoom, layout: RoomLayout | null, confirmed: boolean) {
  if (!USE_MOCK || !getToken()) return;
  const d = db();
  const sameRoom = Boolean(d.room) && String(d.room?.examRoomId) === String(room.examRoomId);
  if (sameRoom && layout && d.layout?.versionNo === layout.versionNo && d.layoutConfirmed === confirmed) return;
  if (!layout && !d.room && !d.layout) return;
  if (sameRoom && layout && d.layout) {
    const kept = d.layout.zones.filter((z) => KEPT_ZONES.has(z.zoneType));
    layout = {
      ...layout,
      sensors: d.layout.sensors.length ? d.layout.sensors : layout.sensors,
      zones: kept.length ? [...layout.zones.filter((z) => !KEPT_ZONES.has(z.zoneType)), ...kept] : layout.zones,
    };
  } else {
    d.placementSaved = false;
  }
  d.room = layout ? room : null;
  d.layout = layout;
  d.layoutConfirmed = Boolean(layout) && confirmed;
  save();
}

/** 서버 계정 감독관의 홈 자료. 단계 진행은 모두 서버 값으로 판정한다 */
export async function loadServerProctorHome(): Promise<ProctorHome> {
  const { me, roomId } = await firstRoom();
  const [room, exam, sensors] = await Promise.all([
    serviceRequest<RoomDetail>('GET', `/rooms/${encodeURIComponent(roomId)}`),
    me.examId ? serviceRequest<HqExamDetail>('GET', `/exams/${encodeURIComponent(me.examId)}`).catch(() => null) : Promise.resolve(null),
    roomSensors(roomId).catch(() => ({ nodes: [], placements: [] })),
  ]);
  const registered = room.layoutVersion > 0;
  const layout = registered ? fromRoom04(room.layout, room.layoutVersion, sensors.placements) : null;
  const roomInfo: ExamRoom = { examRoomId: roomId, name: room.name, building: '', widthM: room.layout.width, depthM: room.layout.depth };
  mirrorToMock(roomInfo, layout, room.confirmed);
  const rows = layout ? rowCount(layout.seats) : 0;
  const periods: ExamPeriod[] = (exam?.periods ?? []).slice().sort((a, b) => a.periodNo - b.periodNo)
    .map((p) => ({ periodId: Number(p.periodId), periodNo: p.periodNo, subject: subjectOf(p.name), startAt: hhmm(p.scheduledStart), endAt: hhmm(p.scheduledEnd), inProgress: p.inProgress }));
  const steps: SetupStep[] = [
    { key: 'room', state: registered ? 'done' : 'todo', summary: registered ? `${room.name} · 영상 등록 ${room.layout.width.toFixed(1)} × ${room.layout.depth.toFixed(1)} m` : '교실 영상 등록하기' },
    { key: 'layout', state: registered && room.confirmed ? 'done' : 'todo', summary: registered && room.confirmed && layout ? `${layout.seats.length}석 · ${rows}행` : '좌석 위치·번호 확인' },
    ...preparationSteps(sensors.nodes, sensors.placements, registered && room.confirmed),
  ];
  return {
    exam: { examId: me.examId ?? '', name: me.examName ?? exam?.name ?? '배정된 시험', examDate: exam?.examDate ?? today() },
    room: registered ? roomInfo : null,
    assignedRoomName: room.name,
    proctorName: me.name,
    periods,
    steps,
    layout,
    // 고사실에 등록된 서버 센서. 평면도 위치와 같은 화면 번호라 이름표·연결 상태가 서로 맞는다
    sensors: sensors.nodes,
  };
}

/** 03~04 목업 화면에 들어가기 전에 서버 배치를 목업에 맞춘다. 홈을 거치지 않고 바로 들어와도 최신 배치에서 지정하게 한다 */
export const syncServerRoomToMock = async () => { await loadServerProctorHome(); return true; };

/** 감독관 홈 자료. 로그인은 서버 계정뿐이라 서버에서 읽는다 */
export const proctorHome = (): Promise<ProctorHome> => loadServerProctorHome();

/** 서버 감독관이 시험 준비(배치·센서·구역·기준선)를 바꿀 수 없는 이유. 바꿀 수 있으면 null */
export interface PreparationClosed {
  examId: string;
  /** 시험이 끝났다 */
  ended: boolean;
  /** 진행 중인 교시 이름 (예: 5교시 제2외국어) */
  running: string[];
}

/**
 * 서버는 같은 시험에 진행 중인 교시나 고사실이 하나라도 있거나 시험이 끝나면 감독관의 준비 쓰기를 막고,
 * /me 의 permissions 에서 PREPARATION_WRITE 를 뺀다. 그때 어느 교시가 진행 중인지 함께 돌려준다
 */
export async function preparationClosed(): Promise<PreparationClosed | null> {
  const me = await serviceRequest<{ role: string; examId?: string | null; permissions?: string[] }>('GET', '/me');
  // permissions 가 없는 구버전 서버는 막지 않는다 (저장할 때 서버가 다시 검사한다)
  if (me.role !== 'PROCTOR' || !me.examId || !me.permissions || me.permissions.includes('PREPARATION_WRITE')) return null;
  const exam = await serviceRequest<HqExamDetail>('GET', `/exams/${encodeURIComponent(me.examId)}`);
  return {
    examId: me.examId,
    ended: exam.status === 'ENDED',
    running: exam.periods.filter((p) => p.inProgress).sort((a, b) => a.periodNo - b.periodNo).map((p) => p.name),
  };
}

/** 개발 서버 시험용: 시험의 모든 고사실을 교시 시작 전(준비 중)으로 되돌린다. 기준선·배치·사건 기록은 남는다 */
export const resetExamStart = (examId: string) =>
  serviceRequest<{ resetSessions: number }>('POST', `/dev/exams/${encodeURIComponent(examId)}/reset-start`);

/** 감독관 실시간 탐지 화면의 고사실 */
export interface ProctorLiveRoom {
  /** 배정 고사실 (ID·이름). 감독관은 이 고사실만 볼 수 있다 */
  rooms: { roomId: string; name: string }[];
  roomId: string;
  name: string;
  widthM: number;
  depthM: number;
  /** 배치를 저장하기 전이면 null */
  layout: RoomLayout | null;
  sensors: ProctorHome['sensors'];
}

/**
 * 감독관 실시간 탐지 화면 자료. /me 의 배정 고사실만 연다. 주소의 고사실이 배정이 아니면 첫 배정 고사실을 연다
 * (서버도 배정 밖 고사실 조회를 막는다)
 */
export async function proctorLiveRoom(wanted: string | null): Promise<ProctorLiveRoom> {
  const me = await serviceRequest<Me>('GET', '/me');
  if (me.role !== 'PROCTOR' || !me.roomIds.length) throw new ApiError(403, '배정된 고사실이 없어요. 본부에 확인해 주세요.');
  const roomId = wanted && me.roomIds.includes(wanted) ? wanted : me.roomIds[0];
  const details = await Promise.all(me.roomIds.map((id) => serviceRequest<RoomDetail>('GET', `/rooms/${encodeURIComponent(id)}`)));
  const room = details[me.roomIds.indexOf(roomId)];
  const sensors = await roomSensors(roomId).catch(() => ({ nodes: [], placements: [] }));
  return {
    rooms: details.map((d, i) => ({ roomId: me.roomIds[i], name: d.name })),
    roomId,
    name: room.name,
    widthM: room.layout.width,
    depthM: room.layout.depth,
    layout: room.layoutVersion > 0 ? fromRoom04(room.layout, room.layoutVersion, sensors.placements) : null,
    sensors: sensors.nodes,
  };
}

/** 배정 고사실의 저장 점군. 없으면 null */
export async function proctorCloud(): Promise<RoomCloud | null> {
  const { roomId } = await firstRoom();
  return roomCloud(roomId);
}
