import { FIELD_RESULTS, allPages, type FieldResult, type HqSensor } from '../hq';
import { fromRoom04, serviceRequest, type Room04 } from '../service';
import type { SensorPlacement } from '../types';
import { ApiError } from '../types';
import type { ReportApi } from './client';
import type { IncidentKind, IncidentResult, PeriodSummary, ReportDetail, ReportIncident, ReportRow } from './types';

/**
 * 서버 종료 보고서(REPORT-01·02, docs/report-api.md)를 화면 타입으로 옮긴다.
 * 서버가 아직 저장하지 않는 값(후보 좌석·신호·센서 가동률·감독관 이름)은 만들지 않고 비워 둔다.
 */

interface ServerSummary {
  incidentCount: number;
  bySeverity: Record<'INFO' | 'SUSPICIOUS' | 'HIGH', number>;
  deviceFoundCount: number;
  noDeviceCount: number;
  inconclusiveCount: number;
  pendingCount: number;
  otherResultCount: number;
  sensorFaultCount: number;
  unrecoveredSensorFaultCount: number;
}
export interface ServerReportRow {
  reportId: string;
  sessionId: string;
  revisionNo: number;
  status: string;
  generatedAt: string;
  closedAt: string;
  examId: string;
  examName: string;
  examDate: string;
  periodId: string;
  periodNo: number;
  periodName: string;
  roomId: string;
  roomName: string;
  summary: ServerSummary;
}
interface ServerEvent { eventId: string; severity: string; status: string; fieldResult: string | null; firstObservedAt: string | null }
interface ServerAction { actionId: string; eventId: string; actionType: string; resultValue: string | null; note: string | null; recorderRole: string | null; actedAt: string }
interface ServerFault { faultId: string; nodeId: string; faultType: string; startedAt: string; recoveredAt: string | null }
export interface ServerReportDetail extends Omit<ServerReportRow, 'summary'> {
  laterRecordsExist: boolean;
  summary: ServerSummary;
  conditions: { dataKind: string | null; startedAt: string | null; endedAt: string | null; layoutVersion: number | null; policyVersion: string | null };
  events: ServerEvent[];
  actions: ServerAction[];
  sensorFaults: ServerFault[];
}
interface RoomDetail { roomId: string; name: string; layoutVersion: number; layout: Room04 }

const KIND: Record<string, IncidentKind> = { HIGH: 'high', SUSPICIOUS: 'suspect', INFO: 'info' };
const KIND_TITLE: Record<IncidentKind, string> = { high: '높은 의심 신호', suspect: '의심 신호', info: '참고 신호', sensor: '센서 이상' };
const RESULT: Record<string, IncidentResult> = { DEVICE_FOUND: 'found', NO_DEVICE: 'false_positive', INCONCLUSIVE: 'hold' };
const ACTION: Record<string, string> = { HQ_ACK: '시험장 본부 확인', HALLWAY_ACK: '복도 감독관 확인', RELAY: '전달', FIELD_RESULT: '현장 결과 기록', CORRECTION: '정정' };
const ROLE: Record<string, string> = { ORG: '기관', HQ: '시험장 본부', HALLWAY: '복도 감독관', PROCTOR: '감독관' };
const DATA_KIND: Record<string, string> = { LIVE: '실측', REPLAY: '재생', SYNTHETIC: '합성 데이터' };
const FAULT: Record<string, string> = { HEARTBEAT_LOST: '응답 끊김' };

/** 서버 시각(UTC)을 한국 시각 HH:mm:ss 로. 값이 없으면 '—' */
const clock = (iso: string | null | undefined, seconds = true) => {
  if (!iso) return '—';
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', second: seconds ? '2-digit' : undefined, hour12: false }).format(new Date(iso));
  return parts.replace(/^24:/, '00:');
};
/** "1교시 국어" → "국어". 교시 번호는 화면이 따로 붙인다 */
const subjectOf = (periodName: string) => periodName.replace(/^\s*\d+\s*교시\s*/, '') || periodName;

const topKind = (s: ServerSummary): IncidentKind | null =>
  s.bySeverity.HIGH ? 'high' : s.bySeverity.SUSPICIOUS ? 'suspect' : s.bySeverity.INFO ? 'info' : s.sensorFaultCount ? 'sensor' : null;

export const toReportRow = (r: ServerReportRow): ReportRow => ({
  reportId: r.reportId,
  examName: r.examName,
  examDate: r.examDate,
  periodNo: r.periodNo,
  subject: subjectOf(r.periodName),
  roomName: r.roomName,
  incidentCount: r.summary.incidentCount,
  topKind: topKind(r.summary),
});

/** 목록 행에 더 싣는 값: 미처리·센서 이상 수 */
export const rowExtras = (r: ServerReportRow): Pick<ReportRow, 'pendingCount' | 'sensorFaultCount'> => ({
  pendingCount: r.summary.pendingCount,
  sensorFaultCount: r.summary.sensorFaultCount,
});

/** 서버 시각을 한국 시각 MM.DD HH:mm 으로 */
const dateClock = (iso: string) => {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Seoul', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
    .formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return `${p.month}.${p.day} ${p.hour === '24' ? '00' : p.hour}:${p.minute}`;
};

/** 상세에 더 싣는 값: 개정판·한계 문구·센서 이상 수·실측이 아닌 데이터 종류 */
export const detailExtras = (d: ServerReportDetail & { conditions: { limitations?: string[] } }): Pick<ReportDetail, 'revision' | 'limitations' | 'sensorFaults' | 'notRealData'> => ({
  revision: { sessionId: d.sessionId, revisionNo: d.revisionNo, generatedAt: dateClock(d.generatedAt) },
  limitations: d.conditions.limitations ?? [],
  sensorFaults: { total: d.summary.sensorFaultCount, unrecovered: d.summary.unrecoveredSensorFaultCount },
  notRealData: d.conditions.dataKind && d.conditions.dataKind !== 'LIVE' ? DATA_KIND[d.conditions.dataKind] ?? d.conditions.dataKind : undefined,
});

export function toIncidents(d: Pick<ServerReportDetail, 'events' | 'actions' | 'sensorFaults'>): ReportIncident[] {
  const events = d.events.map((e): Omit<ReportIncident, 'no'> => {
    const kind = KIND[e.severity] ?? 'info';
    const actions = d.actions.filter((a) => a.eventId === e.eventId);
    const noted = [...actions].reverse().find((a) => a.note);
    return {
      incidentId: `event-${e.eventId}`,
      kind,
      detectedAt: clock(e.firstObservedAt),
      title: KIND_TITLE[kind],
      result: e.fieldResult === null ? 'pending' : RESULT[e.fieldResult] ?? 'hold',
      candidates: [],
      signal: null,
      // 처리 흐름이 감지부터 보이도록 첫 관측 시각을 맨 앞에 둔다
      steps: [...(e.firstObservedAt ? [{ at: clock(e.firstObservedAt), title: '감지', detail: '' }] : []), ...actions.map((a) => ({
        at: clock(a.actedAt),
        title: ACTION[a.actionType] ?? a.actionType,
        detail: [a.recorderRole ? ROLE[a.recorderRole] ?? a.recorderRole : null, a.resultValue ? FIELD_RESULTS[a.resultValue as FieldResult] ?? a.resultValue : null].filter(Boolean).join(' · '),
      }))],
      memo: noted ? { at: clock(noted.actedAt), text: noted.note ?? '' } : null,
    };
  });
  const faults = d.sensorFaults.map((f): Omit<ReportIncident, 'no'> => ({
    incidentId: `fault-${f.faultId}`,
    kind: 'sensor',
    detectedAt: clock(f.startedAt),
    title: `${KIND_TITLE.sensor} · ${FAULT[f.faultType] ?? f.faultType}`,
    // 센서 장애는 사건 처리 대상이 아니라 미처리로 세지 않는다. 복구 여부만 나눈다
    result: f.recoveredAt ? 'no_issue' : 'unrecovered',
    candidates: [],
    signal: null,
    steps: [{ at: clock(f.startedAt), title: '장애 시작', detail: `센서 ${f.nodeId}` }, ...(f.recoveredAt ? [{ at: clock(f.recoveredAt), title: '복구', detail: `센서 ${f.nodeId}` }] : [])],
    memo: null,
  }));
  return [...events, ...faults].map((item, index) => ({ ...item, no: index + 1 }));
}

/** 고사실 센서 목록의 설치 위치를 평면도용으로. 표시 번호는 이 화면 안에서만 붙인다 */
export const toPlacements = (sensors: HqSensor[], roomId: string): SensorPlacement[] =>
  sensors.filter((s) => s.roomId === roomId && s.placement?.enabled !== false).flatMap((s, i) => typeof s.placement?.x === 'number' && typeof s.placement.y === 'number'
    ? [{ sensorNodeId: i + 1, anchorNo: i + 1, posXM: s.placement.x, posYM: s.placement.y, heightM: s.placement.z ?? 1.2 }] : []);

export function toReportDetail(d: ServerReportDetail, room: RoomDetail, placements: SensorPlacement[] = []): ReportDetail {
  const c = d.conditions;
  // 보고서는 배치를 저장하지 않아 현재 고사실 배치를 그린다. 버전이 다르면 당시와 다를 수 있다고 알린다
  const changed = c.layoutVersion !== null && c.layoutVersion !== room.layoutVersion;
  return {
    reportId: d.reportId,
    status: d.summary.pendingCount === 0 ? 'final' : 'draft',
    examName: d.examName,
    examDate: d.examDate,
    periodNo: d.periodNo,
    subject: subjectOf(d.periodName),
    startAt: clock(c.startedAt, false),
    endAt: clock(c.endedAt ?? d.closedAt, false),
    room: { examRoomId: d.roomId, name: d.roomName, building: '', widthM: room.layout.width, depthM: room.layout.depth },
    layout: fromRoom04(room.layout, room.layoutVersion, placements),
    layoutNote: changed ? `리포트를 만든 뒤 배치가 바뀌었어요(v${c.layoutVersion} → v${room.layoutVersion}) · 현재 고사실 배치` : '현재 고사실 배치',
    proctorName: '',
    authorName: '',
    incidents: toIncidents(d),
    conditions: {
      proctor: '',
      baseline: `배치 v${c.layoutVersion ?? '—'} · 정책 ${c.policyVersion ?? '—'}`,
      envSignals: c.dataKind ? DATA_KIND[c.dataKind] ?? c.dataKind : '—',
      collection: '',
    },
    sensorUptime: [],
    laterRecords: d.laterRecordsExist,
  };
}

async function allRows(): Promise<ServerReportRow[]> {
  const rows: ServerReportRow[] = [];
  let cursor: string | null = null;
  // 페이지 사이에 새 개정판이 생기면 빠질 수 있어 한 번에 끝까지 받는다(docs/report-api.md). 최대 1,000건
  for (let page = 0; page < 10; page++) {
    const query: string = cursor ? `?limit=100&cursor=${encodeURIComponent(cursor)}` : '?limit=100';
    const res: { items: ServerReportRow[]; nextCursor: string | null } = await serviceRequest('GET', `/reports${query}`);
    rows.push(...res.items);
    cursor = res.nextCursor;
    if (!cursor) break;
  }
  if (cursor) console.warn(`리포트가 ${rows.length}건을 넘어 나머지는 불러오지 않았어요. 시험·교시로 걸러 보세요.`);
  return rows;
}

export const serviceReportApi: ReportApi = {
  async listReports() {
    return (await allRows()).map((r) => ({ ...toReportRow(r), ...rowExtras(r) }));
  },
  async getReport(reportId) {
    const detail = await serviceRequest<ServerReportDetail>('GET', `/reports/${encodeURIComponent(reportId)}`);
    // 배치는 저장 당시가 아니라 현재 고사실 배치다. 보고서에 배치 스냅샷이 들어오면 바꾼다
    const [room, sensors] = await Promise.all([
      serviceRequest<RoomDetail>('GET', `/rooms/${encodeURIComponent(detail.roomId)}`),
      // 센서 설치 위치는 고사실 상세가 아니라 센서 목록에 있다
      allPages<HqSensor>('/sensors').catch(() => []),
    ]);
    return { ...toReportDetail(detail, room, toPlacements(sensors, detail.roomId)), ...detailExtras(detail) };
  },
  async regenerateReport(sessionId) {
    return serviceRequest<{ reportId: string; created: boolean }>('POST', `/sessions/${encodeURIComponent(sessionId)}/reports`);
  },
  async getPeriodSummary(periodNo) {
    const rows = (await allRows()).filter((r) => r.periodNo === periodNo);
    if (!rows.length) throw new ApiError(404, `${periodNo}교시 리포트가 아직 없어요. 교시가 끝나면 고사실마다 만들어져요.`);
    // 같은 교시 번호가 여러 시험에 있으면 가장 최근 시험 하나만 요약한다
    const latest = rows.reduce((a, b) => (b.examDate > a.examDate || (b.examDate === a.examDate && b.generatedAt > a.generatedAt) ? b : a));
    const same = rows.filter((r) => r.periodId === latest.periodId);
    const first = await serviceRequest<ServerReportDetail>('GET', `/reports/${encodeURIComponent(latest.reportId)}`);
    const kinds = (s: ServerSummary) => [
      s.bySeverity.HIGH && `높음 ${s.bySeverity.HIGH}`,
      s.bySeverity.SUSPICIOUS && `의심 ${s.bySeverity.SUSPICIOUS}`,
      s.bySeverity.INFO && `참고 ${s.bySeverity.INFO}`,
    ].filter(Boolean).join(', ') + (s.sensorFaultCount ? ` · 센서 이상 ${s.sensorFaultCount}` : '');
    const summary: PeriodSummary = {
      examName: latest.examName,
      periodNo,
      subject: subjectOf(latest.periodName),
      startAt: clock(first.conditions.startedAt, false),
      endAt: clock(first.conditions.endedAt ?? latest.closedAt, false),
      rooms: same.map((r) => ({
        reportId: r.reportId,
        roomName: r.roomName,
        incidents: r.summary.incidentCount,
        kinds: kinds(r.summary),
        found: r.summary.deviceFoundCount,
        falsePositive: r.summary.noDeviceCount,
        pending: r.summary.pendingCount,
      })),
    };
    return summary;
  },
};
