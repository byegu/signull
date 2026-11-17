import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import type { ExamPeriod, RoomCloud, RoomLayout } from '../../api';
import {
  acknowledgeEvent, eventActions, isRelay, loadHqOverview, roomCloud, roomEvents, roomView, sessionEvents, startPeriod, stopPeriod,
  FIELD_RESULTS, RELAY_NOTE, type FieldResult, type HqEvent, type HqEventAction, type HqOverview, type HqPeriod,
} from '../../api/hq';
import { fromRoom04, hasServiceToken, sensorPlacements } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { EVENT_RECEIVED } from '../../app/proctorAlerts';
import { shortExamName } from '../../lib/reports';
import { usePolling } from '../../lib/usePolling';
import {
  locationText, periodPills, summaryLink,
  type HqIncident, type HqRoom, type IncidentResult, type IncidentStep, type PeriodPill,
} from './hqModel';

/** 고사실 평면도 자료. 점군(약 1 MB)은 3D를 열 때만 받는다 */
export type PlanRoom = { widthM: number; depthM: number; layout: RoomLayout; cloud: () => Promise<RoomCloud | null> };

/** 본부 화면(C-01 대시보드·C-02 실시간 탐지)이 읽는 자료. 서버의 시험·교시·고사실·사건을 화면 모양으로 넘긴다 */
export interface HqView {
  /** 첫 응답 전 */
  loading: boolean;
  error: string | null;
  refresh(): void;
  examLabel: string;
  /** 고를 수 있는 시험 */
  exams: { examId: string; label: string }[];
  examId: string | null;
  selectExam(examId: string): void;
  pills: PeriodPill[];
  activeLabel: string;
  activeTime: string;
  rooms: HqRoom[];
  incidents: HqIncident[];
  /** 지금 교시(종료할 교시)의 세션. 종료 확인 창의 미처리 수를 이 교시 사건으로만 센다 */
  periodSessionIds: string[];
  /** 지금 교시의 예정 시작 시각(ms). 시작 전 교시는 종료할 수 없다(서버 PERIOD_NOT_STARTED) */
  periodStartsAt: number | null;
  /** 지금 교시가 시작 전(준비 중·준비 완료)이라 시험 시작을 누를 수 있다 */
  startable: boolean;
  /** 지금 교시가 시작됐다(시작 중·진행 중·종료 중) */
  live: boolean;
  ended: boolean;
  /** 시험의 어느 교시라도 시작됐거나 끝났다. 개발 서버 시험용 "시험 시작 전으로 되돌리기" 버튼을 보인다 */
  resettable: boolean;
  summaryLink: string;
  room(roomId: string): HqRoom;
  loadPlan(roomId: string): Promise<PlanRoom>;
  deliver(incidentId: string): Promise<void>;
  redeliver(incidentId: string): Promise<void>;
  /** 교시 종료. 본부는 결과를 직접 기록하지 않고, 감독관이 보낸 현장 결과가 사건과 보고서에 들어간다 */
  startPeriod(): Promise<void>;
  endPeriod(): Promise<void>;
}

const HqViewContext = createContext<HqView | null>(null);

export function useHqView() {
  const value = useContext(HqViewContext);
  if (!value) throw new Error('HqViewProvider 밖에서 본부 화면 자료를 쓸 수 없습니다');
  return value;
}

/** 본부(기관) 계정이면 서버 자료를 넘긴다. 로그인한 뒤 화면 틀(Shell) 바깥에서 한 번 감싼다. 감독관은 본부 화면을 쓰지 않는다 */
export function HqViewProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const hq = Boolean(user && user.role === 'hq_admin' && hasServiceToken() && user.subjectId);
  return hq && user?.subjectId ? <ServerHqView organizationId={user.subjectId} userKey={String(user.userId)}>{children}</ServerHqView> : <>{children}</>;
}

const SEVERITY = { INFO: 'info', SUSPICIOUS: 'suspect', HIGH: 'high' } as const;
const ACTION: Record<string, string> = { HQ_ACK: '시험장 본부 확인', HALLWAY_ACK: '복도 감독관 확인', PROCTOR_ACK: '고사실 감독관 확인', RELAY: '전달', FIELD_RESULT: '현장 확인 결과', CORRECTION: '정정' };
const LIVE_PERIOD = new Set(['STARTING', 'RUNNING', 'STOPPING']);
const NOT_STARTED = new Set(['PREPARING', 'READY']);
const KST = 'Asia/Seoul';
const hhmm = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(iso)).replace(/^24:/, '00:');
const hhmmss = (iso: string) => new Intl.DateTimeFormat('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(iso)).replace(/^24:/, '00:');
/** "1교시 국어" → "국어". 교시 이름이 "1교시"뿐이면 빈 문자열 */
const subjectOf = (name: string) => name.replace(/^\s*\d+\s*교시\s*/, '').trim();
const periodLabel = (p: Pick<HqPeriod, 'periodNo' | 'name'>) => (subjectOf(p.name) ? `${p.periodNo}교시 ${subjectOf(p.name)}` : `${p.periodNo}교시`);
export { RELAY_NOTE };
/** 서버 현장 결과 → 화면 결과 */
const RESULT: Record<FieldResult, IncidentResult> = { DEVICE_FOUND: 'found', NO_DEVICE: 'false_positive', INCONCLUSIVE: 'hold' };
const FIELD_ROLES: Record<string, string> = { PROCTOR: '감독관', HALLWAY: '복도 감독관', HQ: '본부', ORG: '본부' };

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
  // 시험의 모든 교시 세션 사건을 읽는다. 교시가 끝난 뒤에도 남은(미처리) 사건을 보고, 지금 교시 사건과 함께 처리한다.
  // 세션이 아직 없는 시험은 고사실마다 서버가 고른 현재 세션으로 읽는다
  const sessions = (overview.exam?.periods ?? []).flatMap((p) => p.sessions);
  const events = (await Promise.all(sessions.length
    ? sessions.map((session) => sessionEvents(session.sessionId, signal))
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

/**
 * 서버 사건 → 화면 사건. 본부 전달이 있으면 현장 확인 대기, 감독관 현장 결과(FIELD_RESULT)가 오거나 서버가 CLOSED면 종결로 본다.
 * 결과는 본부가 기록하지 않고 감독관이 보낸 마지막 현장 결과를 그대로 쓴다. 신호 상세는 아직 없어 null
 */
export function toServerIncident(event: HqEvent, actions: HqEventAction[], room: HqRoom | undefined): HqIncident {
  const candidates = (event.seatCandidates ?? []).flatMap((c) => c.seatLabel
    ? [{ seatLabel: c.seatLabel, pct: Math.round(Math.max(0, Math.min(100, typeof c.score === 'number' ? (c.score <= 1 ? c.score * 100 : c.score) : 0))) }]
    : []);
  const seatLabel = candidates[0]?.seatLabel ?? '';
  // 본부 확인 중 현장 전달 메모로 남긴 것만 전달로 센다
  const delivered = actions.filter(isRelay).at(-1);
  const field = actions.filter((a) => a.actionType === 'FIELD_RESULT').at(-1);
  const fieldResult = (field?.result ?? event.fieldResult) as FieldResult | null;
  // 마지막 전달 뒤 감독관이 "확인했어요"를 누르면 응답한 것으로 보고 재전달을 묻지 않는다
  // 서버가 기록 순서(actionId 오름차순)로 주므로 배열 위치로 전달 뒤인지 본다(기기 시계 actedAt 은 어긋날 수 있다)
  const acked = actions.slice(delivered ? actions.lastIndexOf(delivered) : 0).filter((a) => a.actionType === 'PROCTOR_ACK').at(-1);
  const closed = event.status === 'CLOSED' || Boolean(fieldResult);
  const steps: IncidentStep[] = actions.map((a) => ({ at: hhmmss(a.actedAt), title: ACTION[a.actionType] ?? a.actionType, detail: [a.result && (FIELD_RESULTS[a.result as FieldResult] ?? a.result), a.note].filter(Boolean).join(' · ') }));
  const place = seatLabel ? `${seatLabel}번 좌석 주변` : '위치 추정 전';
  return {
    incidentId: event.eventId,
    sessionId: event.sessionId,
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
    closedAt: closed ? hhmmss(field?.actedAt ?? event.lastObservedAt) : undefined,
    result: fieldResult ? RESULT[fieldResult] : undefined,
    memo: field?.note ?? undefined,
    respondedBy: field ? [FIELD_ROLES[field.actor?.role ?? ''], field.actor?.name].filter(Boolean).join(' ') || undefined : undefined,
    ackedAt: acked ? hhmmss(acked.actedAt) : undefined,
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
  // 실시간 알림(SSE)을 받으면 5초 폴링을 기다리지 않고 바로 다시 읽어 평면도의 빨간 좌석을 갱신한다
  useEffect(() => { window.addEventListener(EVENT_RECEIVED, refresh); return () => window.removeEventListener(EVENT_RECEIVED, refresh); }, [refresh]);
  const act =useCallback(async (work: () => Promise<unknown>) => { await work(); refresh(); }, [refresh]);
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
      loading: !data && !query.error, error: query.error, refresh,
      examLabel: exam ? shortExamName(exam.name) : '시험 없음',
      exams: (data?.overview.exams ?? []).map((e) => ({ examId: e.examId, label: `${shortExamName(e.name)} · ${e.examDate}` })),
      examId: data?.examId ?? null,
      selectExam: setWanted,
      pills: toPills(exam?.periods ?? [], period),
      activeLabel: period ? periodLabel(period) : '',
      activeTime: period ? `${hhmm(period.scheduledStart)} – ${hhmm(period.scheduledEnd)}` : '',
      rooms, incidents,
      periodSessionIds: period?.sessions.map((s) => s.sessionId) ?? [],
      periodStartsAt: period ? Date.parse(period.scheduledStart) : null,
      startable: period?.status === 'PREPARING' || period?.status === 'READY',
      live: !!period && LIVE_PERIOD.has(period.status),
      ended: period?.status === 'ENDED',
      resettable: (exam?.periods ?? []).some((p) => p.inProgress || !NOT_STARTED.has(p.status)),
      summaryLink: period ? summaryLink(period.periodNo) : '/hq/reports',
      room: (roomId) => rooms.find((room) => room.roomId === roomId) ?? fallbackRoom,
      loadPlan: async (roomId) => {
        const detail = await roomView(roomId);
        // 표시용 센서 번호는 라벨의 설치 번호(S1~S6). DB ID를 숫자로 바꾸지 않는다
        const placements = sensorPlacements(sensors, roomId);
        if (detail.layoutVersion === 0) throw new Error('아직 배치가 저장되지 않았어요');
        return { widthM: detail.layout.width, depthM: detail.layout.depth, layout: fromRoom04(detail.layout, detail.layoutVersion, placements), cloud: () => roomCloud(roomId) };
      },
      deliver: (id) => act(() => acknowledgeEvent(id, organizationId, deliveryNote(id, false))),
      redeliver: (id) => act(() => acknowledgeEvent(id, organizationId, deliveryNote(id, true))),
      startPeriod: () => act(async () => { if (!period) throw new Error('시작할 교시가 없어요'); await startPeriod(period.periodId); }),
      endPeriod: () => act(async () => { if (!period) throw new Error('종료할 교시가 없어요'); await stopPeriod(period.periodId); }),
    };
  }, [data, query.error, refresh, act, organizationId]);
  return <HqViewContext.Provider value={value}>{children}</HqViewContext.Provider>;
}
