import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { api, type ExamPeriod, type RoomCloud, type RoomLayout } from '../../api';
import { db } from '../../api/mock/db';
import { room103, room103Cloud } from '../../api/mock/room103';
import {
  acknowledgeEvent, eventActions, loadHqOverview, roomCloud, roomEvents, roomView, sessionEvents, stopPeriod,
  type HqEvent, type HqEventAction, type HqOverview, type HqPeriod,
} from '../../api/hq';
import { SERVICE_API, fromRoom04, hasServiceToken } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { shortExamName } from '../../lib/reports';
import { usePolling } from '../../lib/usePolling';
import {
  HQ_ASSIGNMENT, HQ_ROOMS, addHighAlert, endExam, locationText, markDelivered, markRedelivered, periodPills, recordResult, reviseResult, summaryLink,
  type HqIncident, type HqRoom, type IncidentResult, type IncidentStep, type PeriodPill,
} from './hqMock';
import { useHq } from './HqState';

/** 고사실 평면도 자료. 점군(약 1 MB)은 3D를 열 때만 받는다 */
export type PlanRoom = { widthM: number; depthM: number; layout: RoomLayout; cloud: () => Promise<RoomCloud | null> };

/**
 * 본부 화면(C-01 대시보드·C-02 실시간 탐지)이 읽는 한 가지 모양.
 * 목업 계정은 예시 상태를, 서버 계정은 서버의 시험·고사실·사건을 같은 모양으로 넘겨 화면을 하나로 쓴다.
 */
export interface HqView {
  mode: 'mock' | 'server';
  /** 첫 응답 전 */
  loading: boolean;
  error: string | null;
  refresh(): void;
  examLabel: string;
  /** 서버 계정: 고를 수 있는 시험. 목업은 빈 배열 */
  exams: { examId: string; label: string }[];
  examId: string | null;
  selectExam(examId: string): void;
  pills: PeriodPill[];
  activeLabel: string;
  activeTime: string;
  rooms: HqRoom[];
  incidents: HqIncident[];
  ended: boolean;
  /** 결과 기록을 서버에 남길 수 있는지. 서버는 현장 결과 정책 미정(409)이라 false */
  canSaveResults: boolean;
  summaryLink: string;
  room(roomId: string): HqRoom;
  loadPlan(roomId: string): Promise<PlanRoom>;
  deliver(incidentId: string): Promise<void>;
  redeliver(incidentId: string): Promise<void>;
  record(incidentId: string, result: IncidentResult, memo: string): Promise<void>;
  revise(incidentId: string): Promise<void>;
  endPeriod(): Promise<void>;
  /** 목업에서만 높은 등급 예시를 띄운다 */
  addHighAlert?(): void;
}

const HqViewContext = createContext<HqView | null>(null);

export function useHqView() {
  const value = useContext(HqViewContext);
  if (!value) throw new Error('HqViewProvider 밖에서 본부 화면 자료를 쓸 수 없습니다');
  return value;
}

/** 서버 계정 본부(기관)는 서버 자료를, 그 밖에는 목업을 넘긴다. 로그인한 뒤 화면 틀(Shell) 바깥에서 한 번 감싼다 */
export function HqViewProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const server = Boolean(user && user.role === 'hq_admin' && SERVICE_API && hasServiceToken());
  return server && user?.subjectId ? <ServerHqView organizationId={user.subjectId} userKey={String(user.userId)}>{children}</ServerHqView> : <MockHqView>{children}</MockHqView>;
}

// ---------- 목업 ----------

async function mockPlan(): Promise<PlanRoom> {
  const home = await api.getHome().catch(() => null);
  if (home?.room && home.layout) return { widthM: home.room.widthM, depthM: home.room.depthM, layout: home.layout, cloud: () => api.getRoomCloud() };
  return { ...room103(), cloud: room103Cloud };
}

function MockHqView({ children }: { children: ReactNode }) {
  const { state, update } = useHq();
  const value = useMemo((): HqView => {
    const pills = periodPills(db().periods, HQ_ASSIGNMENT.periodNo);
    const active = pills.find((pill) => pill.kind === 'period' && pill.state === 'active');
    return {
      mode: 'mock', loading: false, error: null, refresh: () => undefined,
      examLabel: HQ_ASSIGNMENT.examLabel, exams: [], examId: null, selectExam: () => undefined,
      pills, activeLabel: active?.label ?? '', activeTime: active?.kind === 'period' ? `${active.startAt} – ${active.endAt ?? ''}` : '',
      rooms: HQ_ROOMS, incidents: state.incidents, ended: state.ended, canSaveResults: true, summaryLink: summaryLink(),
      room: (roomId) => HQ_ROOMS.find((room) => room.roomId === roomId) ?? HQ_ROOMS[0],
      loadPlan: mockPlan,
      deliver: async (id) => update((previous) => markDelivered(previous, id)),
      redeliver: async (id) => update((previous) => markRedelivered(previous, id)),
      record: async (id, result, memo) => update((previous) => recordResult(previous, id, result, memo)),
      revise: async (id) => update((previous) => reviseResult(previous, id)),
      endPeriod: async () => update(endExam),
      addHighAlert: () => update((previous) => addHighAlert(previous)),
    };
  }, [state, update]);
  return <HqViewContext.Provider value={value}>{children}</HqViewContext.Provider>;
}

// ---------- 서버 ----------

const SEVERITY = { INFO: 'info', SUSPICIOUS: 'suspect', HIGH: 'high' } as const;
const ACTION: Record<string, string> = { HQ_ACK: '시험장 본부 확인', HALLWAY_ACK: '복도 감독관 확인', RELAY: '전달', FIELD_RESULT: '결과 기록', CORRECTION: '정정' };
const LIVE_PERIOD = new Set(['STARTING', 'RUNNING', 'STOPPING']);
const KST = 'Asia/Seoul';
const hhmm = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso)).replace(/^24:/, '00:');
const hhmmss = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(iso)).replace(/^24:/, '00:');
/** "1교시 국어" → "국어". 교시 이름이 "1교시"뿐이면 빈 문자열 */
const subjectOf = (name: string) => name.replace(/^\s*\d+\s*교시\s*/, '').trim();
const periodLabel = (p: Pick<HqPeriod, 'periodNo' | 'name'>) => (subjectOf(p.name) ? `${p.periodNo}교시 ${subjectOf(p.name)}` : `${p.periodNo}교시`);
/** 본부가 현장 전달을 기록한 확인 메모의 머리말. 같은 사건의 다음 확인부터는 재전달로 센다 */
export const RELAY_NOTE = '현장 전달';

interface ServerHqData {
  overview: HqOverview;
  examId: string | null;
  period: HqPeriod | null;
  events: HqEvent[];
  actions: Record<string, HqEventAction[]>;
}

/** 진행 중 → 끝나지 않은 다음 교시 → 마지막 교시 순으로 지금 볼 교시를 고른다 */
export function activePeriod(periods: HqPeriod[]): HqPeriod | null {
  const sorted = [...periods].sort((a, b) => a.periodNo - b.periodNo);
  return sorted.find((p) => LIVE_PERIOD.has(p.status)) ?? sorted.find((p) => p.status !== 'ENDED') ?? sorted.at(-1) ?? null;
}

/** 시험을 고르지 않았으면 진행 중 → 오늘 이후 가장 가까운 → 가장 최근 시험 순 */
export function pickExam(exams: HqOverview['exams'], wanted: string | null, today = new Date().toISOString().slice(0, 10)) {
  if (wanted && exams.some((e) => e.examId === wanted)) return wanted;
  const running = exams.find((e) => e.status === 'RUNNING');
  const upcoming = exams.filter((e) => e.examDate >= today).sort((a, b) => a.examDate.localeCompare(b.examDate))[0];
  const latest = [...exams].sort((a, b) => b.examDate.localeCompare(a.examDate))[0];
  return (running ?? upcoming ?? latest)?.examId ?? null;
}

async function loadServerHq(wanted: string | null, signal: AbortSignal): Promise<ServerHqData> {
  const overview = await loadHqOverview((exams) => pickExam(exams, wanted), '', signal);
  const examId = overview.exam?.examId ?? null;
  const period = activePeriod(overview.exam?.periods ?? []);
  // 지금 교시의 세션 사건만 보여 준다. 교시가 없으면 고사실마다 서버가 고른 현재 세션의 사건
  const events = (await Promise.all(period
    ? period.sessions.map((session) => sessionEvents(session.sessionId, signal))
    : overview.rooms.map((room) => roomEvents(room.roomId, signal)))).flat();
  const actions = Object.fromEntries(await Promise.all(events.map(async (event) => [event.eventId, await eventActions(event.eventId, signal)] as const)));
  return { overview, examId, period, events, actions };
}

export function toServerRooms(overview: HqOverview): HqRoom[] {
  return overview.rooms.map((room) => ({
    roomId: room.roomId,
    label: room.name,
    extension: null,
    proctorName: overview.operators.filter((o) => o.role === 'PROCTOR' && o.roomIds.includes(room.roomId)).map((o) => o.name).join(', ') || '배정된 감독관 없음',
    sensorCount: overview.sensors.filter((sensor) => sensor.roomId === room.roomId).length,
  }));
}

/** 서버 사건 → 화면 사건. 확인 기록이 있으면 현장 전달 대기, 서버가 CLOSED면 종결로 본다. 신호 상세는 아직 없어 null */
export function toServerIncident(event: HqEvent, actions: HqEventAction[], room: HqRoom | undefined): HqIncident {
  const candidates = (event.seatCandidates ?? []).flatMap((c) => c.seatLabel
    ? [{ seatLabel: c.seatLabel, pct: Math.round(Math.max(0, Math.min(100, typeof c.score === 'number' ? (c.score <= 1 ? c.score * 100 : c.score) : 0))) }]
    : []);
  const seatLabel = candidates[0]?.seatLabel ?? '';
  // 본부 확인 중 현장 전달 메모로 남긴 것만 전달로 센다
  const delivered = actions.filter((a) => a.actionType === 'HQ_ACK' && a.note?.startsWith(RELAY_NOTE)).at(-1);
  const closed = event.status === 'CLOSED';
  const steps: IncidentStep[] = actions.map((a) => ({ at: hhmmss(a.actedAt), title: ACTION[a.actionType] ?? a.actionType, detail: a.note ?? '' }));
  const place = seatLabel ? `${seatLabel}번 좌석 주변` : '위치 추정 전';
  return {
    incidentId: event.eventId,
    roomId: event.roomId,
    kind: SEVERITY[event.severity] ?? 'suspect',
    title: event.message ?? (seatLabel ? `${seatLabel}번 좌석 주변에서 미등록 무선 신호` : '미등록 무선 신호'),
    detectedAt: hhmmss(event.firstObservedAt),
    status: closed ? 'closed' : delivered ? 'waiting' : 'new',
    seatLabel,
    candidates,
    signal: null,
    message: `${room?.label ?? '고사실'} ${place} 미등록 무선 기기 의심. 감독관과 함께 확인 바랍니다.`,
    deliveredAt: delivered ? hhmmss(delivered.actedAt) : undefined,
    deliveredAtMs: delivered ? Date.parse(delivered.actedAt) : undefined,
    closedAt: closed ? hhmmss(event.lastObservedAt) : undefined,
    steps,
  };
}

function toPills(periods: HqPeriod[], active: HqPeriod | null): PeriodPill[] {
  const list: ExamPeriod[] = periods.map((p) => ({ periodId: Number(p.periodId), periodNo: p.periodNo, subject: subjectOf(p.name), startAt: hhmm(p.scheduledStart), endAt: hhmm(p.scheduledEnd) }));
  return periodPills(list, active?.periodNo ?? 0, []);
}

function ServerHqView({ organizationId, userKey, children }: { organizationId: string; userKey: string; children: ReactNode }) {
  const [wanted, setWanted] = useState<string | null>(null);
  const query = usePolling(`hq:${userKey}:${wanted ?? ''}`, (signal) => loadServerHq(wanted, signal));
  const data = query.data;
  const refresh = query.refresh;
  const act = useCallback(async (work: () => Promise<unknown>) => { await work(); refresh(); }, [refresh]);
  const value = useMemo((): HqView => {
    const rooms = data ? toServerRooms(data.overview) : [];
    const incidents = data ? data.events.map((event) => toServerIncident(event, data.actions[event.eventId] ?? [], rooms.find((r) => r.roomId === event.roomId)))
      .sort((a, b) => b.detectedAt.localeCompare(a.detectedAt)) : [];
    const period = data?.period ?? null;
    const exam = data?.overview.exam ?? null;
    const sensors = data?.overview.sensors ?? [];
    const fallbackRoom: HqRoom = { roomId: '', label: '고사실', extension: null, proctorName: '배정된 감독관 없음', sensorCount: 0 };
    const deliveryNote = (id: string, again: boolean) => {
      const incident = incidents.find((item) => item.incidentId === id);
      return `${RELAY_NOTE}${again ? '(재전달)' : ''}: ${incident ? `${locationText(incident)} · ${incident.message}` : ''}`.slice(0, 4000);
    };
    return {
      mode: 'server', loading: !data && !query.error, error: query.error, refresh,
      examLabel: exam ? shortExamName(exam.name) : '시험 없음',
      exams: (data?.overview.exams ?? []).map((e) => ({ examId: e.examId, label: `${shortExamName(e.name)} · ${e.examDate}` })),
      examId: data?.examId ?? null,
      selectExam: setWanted,
      pills: toPills(exam?.periods ?? [], period),
      activeLabel: period ? periodLabel(period) : '',
      activeTime: period ? `${hhmm(period.scheduledStart)} – ${hhmm(period.scheduledEnd)}` : '',
      rooms, incidents,
      ended: period?.status === 'ENDED',
      canSaveResults: false,
      summaryLink: period ? summaryLink(period.periodNo) : '/hq/reports',
      room: (roomId) => rooms.find((room) => room.roomId === roomId) ?? fallbackRoom,
      loadPlan: async (roomId) => {
        const detail = await roomView(roomId);
        // 표시용 센서 번호는 이 화면 안에서만 붙인다. DB ID를 숫자로 바꾸지 않는다
        const placements = sensors.filter((s) => s.roomId === roomId).flatMap((s, i) => typeof s.placement?.x === 'number' && typeof s.placement.y === 'number'
          ? [{ sensorNodeId: i + 1, anchorNo: i + 1, posXM: s.placement.x, posYM: s.placement.y, heightM: s.placement.z ?? 1.2 }] : []);
        if (detail.layoutVersion === 0) throw new Error('아직 배치가 저장되지 않았어요');
        return { widthM: detail.layout.width, depthM: detail.layout.depth, layout: fromRoom04(detail.layout, detail.layoutVersion, placements), cloud: () => roomCloud(roomId) };
      },
      deliver: (id) => act(() => acknowledgeEvent(id, organizationId, deliveryNote(id, false))),
      redeliver: (id) => act(() => acknowledgeEvent(id, organizationId, deliveryNote(id, true))),
      record: async () => { throw new Error('현장 결과 기록은 서버 정책이 정해지기 전이라 저장할 수 없어요.'); },
      revise: async () => { throw new Error('결과 정정은 서버 정책이 정해지기 전이라 저장할 수 없어요.'); },
      endPeriod: () => act(async () => { if (!period) throw new Error('종료할 교시가 없어요'); await stopPeriod(period.periodId); }),
    };
  }, [data, query.error, refresh, act, organizationId]);
  return <HqViewContext.Provider value={value}>{children}</HqViewContext.Provider>;
}
