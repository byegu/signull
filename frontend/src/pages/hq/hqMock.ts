/**
 * C 화면의 임시 데이터. 실제 탐지·시험 종료 API와 연결된 데이터가 아니다.
 * 필드 이름은 리포트 계약(api/report/types.ts의 ReportIncident)에 맞춰, 같은 사건을 리포트로 넘길 수 있게 둔다.
 */
import type { ExamPeriod } from '../../api';

/** revising: 종결된 결과를 고치는 중. 이미 감독관이 응답했으므로 재전달 대기와 구분한다 */
export type IncidentStatus = 'new' | 'waiting' | 'deferred' | 'revising' | 'closed';
/** 리포트의 처리 결과 중 C 화면에서 기록하는 값 */
export type IncidentResult = 'found' | 'false_positive' | 'hold';
/** 목업은 의심·높음만 만든다. 서버 사건은 참고(INFO) 등급도 있다 */
export type IncidentKind = 'info' | 'suspect' | 'high';
/** 목업은 'A'·'B', 서버 계정은 고사실 DB ID 문자열 */
export type RoomId = string;

export const RESULT_LABEL: Record<IncidentResult, string> = {
  found: '기기 발견',
  false_positive: '기기 없음 · 오탐',
  hold: '판단 보류',
};

/** 사건 처리 단계의 짧은 이름. 대시보드와 실시간 탐지 화면이 같은 문구를 쓴다 */
export const STATUS_LABEL: Record<IncidentStatus, string> = {
  new: '새 알림',
  waiting: '현장 확인 대기',
  deferred: '판단 보류',
  revising: '결과 수정 중',
  closed: '사건 종결',
};

export interface HqRoom {
  roomId: RoomId;
  label: string;
  /** 서버에는 내선 정보가 없어 null */
  extension: string | null;
  proctorName: string;
  sensorCount: number;
}

export const HQ_ROOMS: HqRoom[] = [
  { roomId: 'A', label: '교육장 A', extension: '201', proctorName: '홍길동', sensorCount: 6 },
  { roomId: 'B', label: '교육장 B', extension: '202', proctorName: '김감독', sensorCount: 6 },
];

export function roomOf(roomId: RoomId) {
  return HQ_ROOMS.find((room) => room.roomId === roomId) ?? HQ_ROOMS[0];
}

/** 본부 계정의 담당 교시. 계정·로그인 응답 형식은 본부 API를 정할 때 함께 정한다 */
export const HQ_ASSIGNMENT = { examLabel: '2026 수능', periodNo: 2 };
/** 교시 사이 쉬는 시간. 교시 일정 데이터에는 없어서 화면용으로만 둔다 */
export const HQ_BREAKS = [{ label: '점심', startAt: '12:10' }];

export interface CandidateSeat {
  seatLabel: string;
  /** 위치 추정 가능성 (0~100) */
  pct: number;
}

export interface IncidentStep {
  at: string; // HH:mm:ss
  title: string;
  detail: string;
}

export interface HqIncident {
  incidentId: string;
  roomId: RoomId;
  kind: IncidentKind;
  title: string;
  detectedAt: string; // HH:mm:ss
  status: IncidentStatus;
  // 탐지 상세. 화면 시연용 값이고 실제 탐지 API 형식이 정해지면 맞춘다
  /** 가장 유력한 후보 좌석. 서버가 위치를 아직 산출하지 않았으면 빈 문자열 */
  seatLabel: string;
  candidates: CandidateSeat[];
  /** 서버 사건에는 아직 신호 상세가 없어 null */
  signal: { type: 'BLE' | 'Wi-Fi'; vendor: string; rssi: number; durationSec: number } | null;
  /** 높은 등급 경고의 이름. 예) AI 글래스 추정 */
  alertLabel?: string;
  /** 높은 등급 배너에 덧붙이는 설명 */
  note?: string;
  /** 신호가 약해진 센서 번호 */
  weakSensorNo?: number;
  /** 복도감독관에게 전달할 문구 */
  message: string;
  deliveredAt?: string;
  deliveredAtMs?: number;
  result?: IncidentResult;
  memo?: string;
  closedAt?: string;
  steps: IncidentStep[];
}

export interface HqState {
  ended: boolean;
  incidents: HqIncident[];
}

const CANDIDATES: CandidateSeat[] = [
  { seatLabel: 'C3', pct: 70 },
  { seatLabel: 'C2', pct: 35 },
  { seatLabel: 'B3', pct: 18 },
];

export const INITIAL_HQ_STATE: HqState = {
  ended: false,
  incidents: [{
    incidentId: '001',
    roomId: 'B',
    kind: 'suspect',
    title: 'C3번 좌석 주변에서 미등록 무선 기기',
    detectedAt: currentTime(),
    status: 'new',
    seatLabel: 'C3',
    candidates: CANDIDATES,
    signal: { type: 'BLE', vendor: '미확인', rssi: -61, durationSec: 40 },
    message: '2층 복도, 교육장 B C3번 좌석 주변(C2·B3번 포함) 미등록 무선 기기 의심. 감독관과 함께 확인 바랍니다.',
    steps: [],
  }],
};

const KEY = 'signull.hq.demo.v2';

export function readHqState(): HqState {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved) {
      const parsed: unknown = JSON.parse(saved);
      if (parsed && typeof parsed === 'object' && 'incidents' in parsed && Array.isArray(parsed.incidents) && 'ended' in parsed && typeof parsed.ended === 'boolean') return parsed as HqState;
    }
  } catch { /* 저장소를 사용할 수 없으면 초기 목업으로 시작한다 */ }
  return structuredClone(INITIAL_HQ_STATE);
}

export function writeHqState(state: HqState) {
  try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* 화면은 메모리 상태로 계속 동작한다 */ }
}

export function resetHqState() {
  try { localStorage.removeItem(KEY); } catch { /* 저장소 접근이 불가능하면 초기화할 데이터가 없다 */ }
}

export function currentTime() {
  return new Date().toLocaleTimeString('ko-KR', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function isOpen(incident: HqIncident) {
  return incident.status !== 'closed';
}

/**
 * 결과를 기록할 수 있는지. 시험 중에는 전달 후 대기·판단 보류·결과 수정 중일 때만.
 * 교시가 끝나면 전달할 수 없으므로 남은 사건은 전달 없이 바로 기록한다 (리포트는 처리 대기 0건이어야 확정된다).
 */
export function canRecord(incident: HqIncident, ended = false) {
  if (ended) return isOpen(incident);
  return incident.status === 'waiting' || incident.status === 'deferred' || incident.status === 'revising';
}

/** 후보 좌석 막대 옆의 가능성 표시 */
export function candidateLevel(pct: number) {
  return pct >= 50 ? '높음' : pct >= 30 ? '중간' : '낮음';
}

/** 화면에 보일 신호 이름. 높은 등급은 경고 이름을 앞에 붙인다 */
export function signalName(incident: HqIncident) {
  const type = incident.signal?.type ?? '신호 정보 없음';
  return incident.alertLabel ? `${incident.alertLabel} · ${type}` : type;
}

/** "C3번 좌석 주변 추정". 위치가 아직 없으면 그렇게 말한다 */
export function locationText(incident: Pick<HqIncident, 'seatLabel'>) {
  return incident.seatLabel ? `${incident.seatLabel}번 좌석 주변 추정` : '위치 추정 전';
}

/** 개발 중 높은 등급의 알림 화면을 확인하는 예시 사건을 만든다. */
export function addHighAlert(state: HqState, now = Date.now()): HqState {
  if (state.ended || state.incidents.some((incident) => incident.kind === 'high' && isOpen(incident))) return state;
  const incident: HqIncident = {
    incidentId: `ai-${now}`,
    roomId: 'B',
    kind: 'high',
    title: 'C3번 좌석 주변에서 AI 글래스 추정 신호',
    detectedAt: currentTimeAt(now),
    status: 'new',
    seatLabel: 'C3',
    candidates: CANDIDATES,
    signal: { type: 'BLE', vendor: '미확인', rssi: -61, durationSec: 40 },
    alertLabel: 'AI 글래스 추정',
    note: '연결 기기 함께 감지',
    weakSensorNo: 4,
    message: '2층 복도, 교육장 B C3번 좌석 주변 AI 글래스 추정 신호 감지. 감독관과 함께 확인 바랍니다.',
    steps: [],
  };
  return { ...state, incidents: [incident, ...state.incidents] };
}

function step(now: number, title: string, detail = ''): IncidentStep {
  return { at: currentTimeAt(now), title, detail };
}

/** 화면의 목업 상태 전이를 한 곳에서 처리해 잘못된 순서를 막는다. */
export function markDelivered(state: HqState, id: string, now = Date.now()): HqState {
  if (state.ended) return state;
  return {
    ...state,
    incidents: state.incidents.map((incident) => incident.incidentId === id && incident.status === 'new'
      ? { ...incident, status: 'waiting', deliveredAt: currentTimeAt(now), deliveredAtMs: now, steps: [...incident.steps, step(now, '복도감독관 전달')] }
      : incident),
  };
}

export function markRedelivered(state: HqState, id: string, now = Date.now()): HqState {
  if (state.ended) return state;
  return {
    ...state,
    incidents: state.incidents.map((incident) => incident.incidentId === id && incident.status === 'waiting'
      ? { ...incident, deliveredAt: currentTimeAt(now), deliveredAtMs: now, steps: [...incident.steps, step(now, '복도감독관 재전달')] }
      : incident),
  };
}

/** 교시 종료 후에도 남은 사건의 결과는 기록할 수 있다. 종료 후 기록은 기록 제목으로 구분한다 */
export function recordResult(state: HqState, id: string, result: IncidentResult, memo: string, now = Date.now()): HqState {
  const trimmed = memo.trim();
  const title = state.ended ? '종료 후 결과 기록' : '결과 기록';
  return {
    ...state,
    incidents: state.incidents.map((incident) => incident.incidentId === id && canRecord(incident, state.ended)
      ? { ...incident, status: result === 'hold' ? 'deferred' : 'closed', result, memo: trimmed, closedAt: result === 'hold' ? undefined : currentTimeAt(now), steps: [...incident.steps, step(now, title, trimmed ? `${RESULT_LABEL[result]} · ${trimmed}` : RESULT_LABEL[result])] }
      : incident),
  };
}

/** 종결된 기록도 오기입을 바로잡을 수 있게 결과 입력 단계로 되돌린다. 전달 기록은 그대로 둔다. */
export function reviseResult(state: HqState, id: string, now = Date.now()): HqState {
  if (state.ended) return state;
  return {
    ...state,
    incidents: state.incidents.map((incident) => incident.incidentId === id && incident.status === 'closed'
      ? {
        ...incident,
        status: 'revising',
        result: undefined,
        memo: undefined,
        closedAt: undefined,
        steps: [...incident.steps, step(now, '결과 수정 시작')],
      }
      : incident),
  };
}

/** 교시를 끝내면 전달·재전달, 종결된 결과 수정, 새 경고 예시는 잠근다. 남은 사건의 결과 기록만 열어 둔다. */
export function endExam(state: HqState): HqState {
  return state.ended ? state : { ...state, ended: true };
}

/** 교시 종료 요약(D-01) 화면 주소 */
export function summaryLink(periodNo = HQ_ASSIGNMENT.periodNo) {
  return `/hq/summary/${periodNo}`;
}

export type PeriodPill =
  | { kind: 'period'; key: string; label: string; state: 'done' | 'active' | 'upcoming'; startAt: string; endAt: string | null }
  | { kind: 'break'; key: string; label: string; startAt: string };

/** 교시 일정에서 상단 교시 바를 만든다. 기준선(0교시)은 빼고, 쉬는 시간은 시작 시각 순서대로 끼운다 */
export function periodPills(periods: ExamPeriod[], activeNo: number, breaks = HQ_BREAKS): PeriodPill[] {
  const pills: PeriodPill[] = [
    ...periods.filter((period) => period.periodNo > 0).map((period): PeriodPill => ({
      kind: 'period',
      key: `p${period.periodNo}`,
      label: `${period.periodNo}교시 ${period.subject}`.trim(),
      state: period.periodNo < activeNo ? 'done' : period.periodNo === activeNo ? 'active' : 'upcoming',
      startAt: period.startAt,
      endAt: period.endAt,
    })),
    ...breaks.map((item): PeriodPill => ({ kind: 'break', key: `b${item.startAt}`, label: item.label, startAt: item.startAt })),
  ];
  return pills.sort((a, b) => a.startAt.localeCompare(b.startAt));
}

function currentTimeAt(epoch: number) {
  return new Date(epoch).toLocaleTimeString('ko-KR', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
}
