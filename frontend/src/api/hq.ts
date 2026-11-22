import { serviceRequest, type Room04 } from './service';
import { ApiError, type RoomCloud } from './types';
import type { ExamRequest } from '../lib/examForm';

export interface HqRoom { roomId: string; name: string; layoutVersion: number; confirmed: boolean }
export interface HqRoomDetail extends HqRoom { layout: Room04 }
export function roomLayoutLabel(room: HqRoom) { return room.layoutVersion === 0 ? '배치 미등록' : room.confirmed ? '배치 확정' : '배치 저장 · 미확정'; }
export interface HqExam { examId: string; name: string; examDate: string; status: string }
export interface HqSession { sessionId: string; roomId: string; state: string; dataKind: string }
export interface HqPeriod {
  periodId: string; periodNo: number; name: string; status: string; scheduledStart: string; scheduledEnd: string; sessions: HqSession[];
  /** 교시나 그 교시의 어느 고사실이라도 시작·진행·종료 중. 일부 고사실만 시작되면 status 는 PREPARING 으로 남아 이 값으로 본다. 구버전 서버는 없음 */
  inProgress?: boolean;
}
export interface HqExamDetail extends HqExam { periods: HqPeriod[] }
export interface HqOperator { operatorId: string; name: string; role: string; roomIds: string[]; contact: string | null }
export interface HqSensor {
  nodeId: string; label: string; roomId: string | null; status: string;
  heartbeatAt: string | null; observedAt: string | null;
  placement: { x?: number; y?: number; z?: number; enabled?: boolean } | null;
}
export interface HqOverview {
  exams: HqExam[]; exam: HqExamDetail | null; rooms: HqRoom[];
  operators: HqOperator[]; sensors: HqSensor[];
}

/** CursorPage를 끝까지 조회하며 BIGINT ID는 문자열로 유지한다. */
export async function allPages<T>(path: string, signal?: AbortSignal): Promise<T[]> {
  const result: T[] = []; const seen = new Set<string>(); let cursor: string | null = null;
  do {
    const suffix: string = cursor ? `&cursor=${encodeURIComponent(cursor)}` : '';
    const page = await serviceRequest<{ items: T[]; nextCursor: string | null }>('GET', `${path}?limit=100${suffix}`, undefined, signal);
    result.push(...page.items); cursor = page.nextCursor;
    if (cursor && seen.has(cursor)) throw new Error('목록 페이지가 반복돼 조회를 중단했어요');
    if (cursor) seen.add(cursor);
  } while (cursor);
  return result;
}

/** 기관 전체 또는 선택 시험/교시 범위. 화면의 A/B 순번과 DB ID를 매칭하지 않는다. */
export async function loadHqOverview(examId: string | ((exams: HqExam[]) => string | null), periodId: string, signal?: AbortSignal): Promise<HqOverview> {
  const [exams, rooms, sensors] = await Promise.all([
    allPages<HqExam>('/exams', signal), allPages<HqRoom>('/rooms', signal), allPages<HqSensor>('/sensors', signal),
  ]);
  // 시험을 목록을 본 뒤 고르는 화면(본부 대시보드)은 함수를 넘겨 목록을 한 번만 읽는다
  if (typeof examId === 'function') examId = examId(exams) ?? '';
  if (!examId) return { exams, rooms, sensors, exam: null, operators: [] };
  if (!exams.some(e => e.examId === examId)) throw new Error('선택한 시험에 접근할 수 없어요. 시험 선택을 초기화해 주세요');
  const [exam, operators] = await Promise.all([
    serviceRequest<HqExamDetail>('GET', `/exams/${examId}`, undefined, signal),
    allPages<HqOperator>(`/exams/${examId}/operators`, signal),
  ]);
  const period = periodId ? exam.periods.find(p => p.periodId === periodId) : null;
  if (periodId && !period) throw new Error('선택한 교시가 없어요. 교시 선택을 초기화해 주세요');
  const roomIds = new Set(period ? period.sessions.map(s => s.roomId)
    : [...exam.periods.flatMap(p => p.sessions.map(s => s.roomId)), ...operators.flatMap(o => o.roomIds)]);
  return { exams, exam, operators, rooms: rooms.filter(r => roomIds.has(r.roomId)), sensors: sensors.filter(s => s.roomId !== null && roomIds.has(s.roomId)) };
}

function id(value: string) {
  if (!/^[1-9]\d*$/.test(value)) throw new ApiError(400, '고사실 ID가 올바르지 않아요');
  return value;
}
export const roomView = (roomId: string, signal?: AbortSignal) => serviceRequest<HqRoomDetail>('GET', `/rooms/${id(roomId)}`, undefined, signal);
/** 고사실 사건 목록. 서버는 사건 ID 오름차순으로 준다. seatCandidates 가 null 이면 위치 미산출 */
export interface HqEvent {
  eventId: string; sessionId: string; roomId: string; eventVersion: string; revision: number; severity: 'INFO' | 'SUSPICIOUS' | 'HIGH'; status: string;
  /** 마지막 현장 확인 결과(FIELD_RESULT). 아직 없으면 null */
  fieldResult: string | null;
  firstObservedAt: string; lastObservedAt: string; seatCandidates: { seatId?: string; seatLabel?: string; score?: number }[] | null; message: string | null;
}
export const roomEvents = (roomId: string, signal?: AbortSignal) => allPages<HqEvent>(`/rooms/${id(roomId)}/events`, signal);
export const roomCloud = (roomId: string, signal?: AbortSignal) => serviceRequest<RoomCloud | null>('GET', `/rooms/${id(roomId)}/cloud`, undefined, signal);

/** 사건 조치 이력(ACTION). 서버는 actionId 오름차순으로 준다 */
export interface HqEventAction {
  actionId: string; eventId: string; actionType: string; result: string | null; note: string | null; actedAt: string; recordedAt: string;
  /** 기록한 사람의 당시 이름·역할. 알 수 없는 과거 형식이면 null */
  actor?: { name: string | null; role: string | null } | null;
}
/** 조치 이름. 본부 처리 기록과 감독관 사건 목록이 같이 쓴다 */
export const ACTION_LABEL: Record<string, string> = { HQ_ACK: '시험장 본부 확인', HALLWAY_ACK: '복도 감독관 확인', PROCTOR_ACK: '고사실 감독관 확인', RELAY: '전달', FIELD_RESULT: '현장 확인 결과', CORRECTION: '정정' };
/** 본부가 현장 전달을 기록한 확인 메모의 머리말. 감독관 알림 목록은 이 메모가 붙은 본부 확인을 전달로 읽는다 */
export const RELAY_NOTE = '현장 전달';
/** 본부 확인 중 현장 전달인지 */
export const isRelay = (a: Pick<HqEventAction, 'actionType' | 'note'>) => a.actionType === 'HQ_ACK' && Boolean(a.note?.startsWith(RELAY_NOTE));
/** 전달 메모에서 머리말을 뗀 본문 */
export const relayText = (note: string | null) => (note ?? '').replace(/^현장 전달(\(재전달\))?:\s*/, '');
export const eventActions = (eventId: string, signal?: AbortSignal) => allPages<HqEventAction>(`/events/${id(eventId)}/actions`, signal);
/**
 * 본부 확인(HQ_ACK) 기록. 서버가 전달(RELAY)은 아직 받지 않아(정책 미정 409) 현장 전달도 확인 메모로 남긴다.
 * docs/event-action-api.md
 */
export const acknowledgeEvent = (eventId: string, organizationId: string, note: string) =>
  serviceRequest<{ actionId: string; recordedAt: string; eventStatus: string }>('POST', `/events/${id(eventId)}/actions`, {
    requestId: crypto.randomUUID(), actionType: 'HQ_ACK', actedAt: new Date().toISOString(), actor: { organizationId: id(organizationId) }, note,
  });
/** 배정 고사실 감독관의 사건 확인(PROCTOR_ACK). 이력만 남고 사건 상태는 바뀌지 않는다. docs/event-action-api.md */
export const proctorAcknowledgeEvent = (eventId: string, operatorId: string) =>
  serviceRequest<{ actionId: string; recordedAt: string; eventStatus: string }>('POST', `/events/${id(eventId)}/actions`, {
    requestId: crypto.randomUUID(), actionType: 'PROCTOR_ACK', actedAt: new Date().toISOString(), actor: { operatorId: id(operatorId) },
  });
/** 현장 확인 결과 값. 서버 FIELD_RESULT 와 종료 보고서 집계가 같은 값을 쓴다 */
export const FIELD_RESULTS = { DEVICE_FOUND: '기기 발견', NO_DEVICE: '기기 없음', INCONCLUSIVE: '판단 불가' } as const;
export type FieldResult = keyof typeof FIELD_RESULTS;
/** 현장 확인 결과(FIELD_RESULT)와 메모. 마지막 기록이 사건 결과가 되어 리포트에 들어가고, 사건 상태는 그대로다. docs/event-action-api.md */
export const recordFieldResult = (eventId: string, operatorId: string, result: FieldResult, note: string | null) =>
  serviceRequest<{ actionId: string; recordedAt: string; eventStatus: string }>('POST', `/events/${id(eventId)}/actions`, {
    requestId: crypto.randomUUID(), actionType: 'FIELD_RESULT', actedAt: new Date().toISOString(), actor: { operatorId: id(operatorId) }, result, note,
  });
/** 교시 종료. 분석 서버가 없는 환경은 바로 끝나고 고사실별 종료 보고서가 만들어진다(있으면 분석 서버 확인 뒤). docs/period-control-api.md */
/** 교시 시작. 분석 서버가 없는 환경은 바로 진행 중이 되고 그 시점 배치·센서를 구성으로 고정한다(S15P31B104-222). docs/period-control-api.md */
export const startPeriod = (periodId: string) => serviceRequest<unknown>('POST', `/periods/${id(periodId)}/start`, { commandId: crypto.randomUUID() });
export const stopPeriod = (periodId: string) => serviceRequest<unknown>('POST', `/periods/${id(periodId)}/stop`, { commandId: crypto.randomUUID() });
/** 세션(교시×고사실) 사건 목록. 고사실 목록(roomEvents)은 서버가 고른 "현재 세션"만 주므로, 교시를 고른 화면은 이걸 쓴다 */
export const sessionEvents = (sessionId: string, signal?: AbortSignal) => allPages<HqEvent>(`/sessions/${id(sessionId)}/events`, signal);
/**
 * 개발 서버 시험용: 세션(교시×고사실)의 탐지 사건과 거기 달린 조치 기록을 모두 지운다(BE DevSessionEventsController).
 * 게이트웨이가 올린 원본 신호와 종료 보고서, 세션 상태는 그대로 남는다. 되살릴 수 없다
 */
export const clearSessionEvents = (sessionId: string) =>
  serviceRequest<{ deletedEvents: number; deletedActions: number }>('DELETE', `/dev/sessions/${id(sessionId)}/events`);
/** 시험과 교시를 한 번에 만든다. 기관 계정만 쓸 수 있다(EXAM-02, docs/exam-room-api.md) (S15P31B104-234) */
export const createExam = (request: ExamRequest) => serviceRequest<{ examId: string; periods: HqPeriod[] }>('POST', '/exams', request);
/** 교시에 고사실 세션을 만든다. 실제 고사장에서 쓰므로 데이터 구분은 LIVE (docs/session-api.md) */
export const createSessions = (periodId: string, roomIds: string[]) =>
  serviceRequest<unknown>('POST', `/periods/${id(periodId)}/sessions`, { roomIds, dataKind: 'LIVE' });
