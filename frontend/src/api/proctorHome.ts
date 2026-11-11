import { api, USE_MOCK } from '.';
import { db, emptyBaseline, save } from './mock/db';
import { roomCloud, type HqExamDetail, type HqSensor } from './hq';
import { fromRoom04, hasServiceToken, serviceRequest, type Room04 } from './service';
import { getToken } from './token';
import { ApiError, type ExamPeriod, type ExamRoom, type ProctorHome, type RoomCloud, type RoomLayout, type Seat, type SetupStep, type SensorPlacement } from './types';

/**
 * 감독관 홈(B-01)·사이드바가 읽는 자료. 서버 계정이면 서버의 시험·교시·배정 고사실·배치를, 목업 계정이면 목업을 같은 모양으로 준다.
 * 센서 연결·구역 지정·기준선(03~05)은 아직 서버와 연동되지 않아 목업 세션의 진행 상태를 그대로 쓴다(서버 계정도 목업 세션을 함께 연다).
 */
/** 배치·영상 화면의 isServerProctor(user)와 같은 기준(서버 토큰). 감독관 화면에서만 부른다 */
export const serverProctor = () => hasServiceToken();

interface Me { role: string; name: string; examId?: string | null; examName?: string | null; roomIds: string[] }
interface RoomDetail { roomId: string; name: string; layoutVersion: number; confirmed: boolean; layout: Room04 }

const KST = 'Asia/Seoul';
const hhmm = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso)).replace(/^24:/, '00:');
const subjectOf = (name: string) => name.replace(/^\s*\d+\s*교시\s*/, '').trim() || name;
const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: KST }).format(new Date());

const PREPARATION_TODO: SetupStep[] = [
  { key: 'sensors', state: 'todo', summary: '센서 연결' },
  { key: 'placement', state: 'todo', summary: '평면도에 센서·수거함·감독관 위치 지정' },
  { key: 'baseline', state: 'todo', summary: '당일 빈 교실 측정 → 매 교시 시작 전 입실 후 확인' },
];

/** 서버 배치는 좌석 행 번호가 없어 앞뒤 위치(y)가 0.6 m 넘게 벌어지면 다른 행으로 센다 */
export function rowCount(seats: Pick<Seat, 'posYM'>[]) {
  const ys = seats.map((s) => s.posYM).sort((a, b) => a - b);
  return ys.reduce((rows, y, i) => (i === 0 || y - ys[i - 1] > 0.6 ? rows + 1 : rows), 0);
}

/** 고사실 센서 목록의 설치 위치. 표시 번호는 이 화면 안에서만 붙인다 */
function placements(sensors: HqSensor[], roomId: string): SensorPlacement[] {
  return sensors.filter((s) => s.roomId === roomId && s.placement?.enabled !== false).flatMap((s, i) => typeof s.placement?.x === 'number' && typeof s.placement.y === 'number'
    ? [{ sensorNodeId: i + 1, anchorNo: i + 1, posXM: s.placement.x, posYM: s.placement.y, heightM: s.placement.z ?? 1.2 }] : []);
}

async function firstRoom(): Promise<{ me: Me; roomId: string }> {
  const me = await serviceRequest<Me>('GET', '/me');
  if (me.role !== 'PROCTOR' || !me.roomIds.length) throw new ApiError(403, '배정된 고사실이 없어요. 본부에 확인해 주세요.');
  return { me, roomId: me.roomIds[0] };
}

const KEPT_ZONES = new Set(['collection', 'proctor']);

/**
 * ponytail: 센서·구역·기준선 화면은 목업 DB의 고사실을 본다. 서버에 등록한 고사실·배치를 목업에 옮겨 둬야 이어서 진행할 수 있다.
 * - 같은 고사실에서 배치만 바뀌면 목업에서 지정한 센서·수거함·감독관 위치를 새 배치에 이어 붙인다
 * - 고사실이 바뀌거나 서버 배치가 없으면 구역 지정·기준선 진행을 처음부터 다시 하게 비운다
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
    d.baseline = emptyBaseline();
    d.afterEntryRuns = 0;
  }
  d.room = layout ? room : null;
  d.layout = layout;
  d.layoutConfirmed = Boolean(layout) && confirmed;
  save();
}

/** 서버 계정 감독관의 홈 자료. 서버에 없는 03~05 진행은 목업 세션에서, 없으면 해야 할 일로 둔다 */
export async function loadServerProctorHome(): Promise<ProctorHome> {
  const { me, roomId } = await firstRoom();
  const [room, exam, sensors] = await Promise.all([
    serviceRequest<RoomDetail>('GET', `/rooms/${encodeURIComponent(roomId)}`),
    me.examId ? serviceRequest<HqExamDetail>('GET', `/exams/${encodeURIComponent(me.examId)}`).catch(() => null) : Promise.resolve(null),
    serviceRequest<{ items: HqSensor[] }>('GET', '/sensors?limit=100').then((page) => page.items).catch(() => []),
  ]);
  const registered = room.layoutVersion > 0;
  const layout = registered ? fromRoom04(room.layout, room.layoutVersion, placements(sensors, roomId)) : null;
  const roomInfo: ExamRoom = { examRoomId: roomId, name: room.name, building: '', widthM: room.layout.width, depthM: room.layout.depth };
  mirrorToMock(roomInfo, layout, room.confirmed);
  const mock = getToken() ? await api.getHome().catch(() => null) : null;
  const rows = layout ? rowCount(layout.seats) : 0;
  const periods: ExamPeriod[] = (exam?.periods ?? []).slice().sort((a, b) => a.periodNo - b.periodNo)
    .map((p) => ({ periodId: Number(p.periodId), periodNo: p.periodNo, subject: subjectOf(p.name), startAt: hhmm(p.scheduledStart), endAt: hhmm(p.scheduledEnd) }));
  const steps: SetupStep[] = [
    { key: 'room', state: registered ? 'done' : 'todo', summary: registered ? `${room.name} · 영상 등록 ${room.layout.width.toFixed(1)} × ${room.layout.depth.toFixed(1)} m` : '교실 영상 등록하기' },
    { key: 'layout', state: registered && room.confirmed ? 'done' : 'todo', summary: registered && room.confirmed && layout ? `${layout.seats.length}석 · ${rows}행` : '좌석 위치·번호 확인' },
    ...PREPARATION_TODO.map((todo) => mock?.steps.find((s) => s.key === todo.key) ?? todo),
  ];
  return {
    exam: { examId: me.examId ?? '', name: me.examName ?? exam?.name ?? '배정된 시험', examDate: exam?.examDate ?? today() },
    room: registered ? roomInfo : null,
    proctorName: me.name,
    periods,
    steps,
    layout,
    // 센서 연결·구역 지정이 목업이라 홈의 센서 상태도 같은 목업을 본다
    sensors: mock?.sensors ?? [],
  };
}

/** 03~05 목업 화면에 들어가기 전에 서버 배치를 목업에 맞춘다. 홈을 거치지 않고 바로 들어와도 최신 배치에서 지정하게 한다 */
export const syncServerRoomToMock = async () => { await loadServerProctorHome(); return true; };

/** 감독관 홈 자료. 서버 계정이면 서버, 아니면 목업 */
export const proctorHome = (): Promise<ProctorHome> => (serverProctor() ? loadServerProctorHome() : api.getHome());

/** 배정 고사실의 저장 점군. 없으면 null */
export async function proctorCloud(): Promise<RoomCloud | null> {
  if (!serverProctor()) return api.getRoomCloud();
  const { roomId } = await firstRoom();
  return roomCloud(roomId);
}
