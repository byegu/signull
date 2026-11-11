import { serviceRequest, type Room04 } from './service';
import { ApiError, type RoomCloud } from './types';

export interface HqRoom { roomId: string; name: string; layoutVersion: number; confirmed: boolean }
export interface HqRoomDetail extends HqRoom { layout: Room04 }
export function roomLayoutLabel(room: HqRoom) { return room.layoutVersion === 0 ? '배치 미등록' : room.confirmed ? '배치 확정' : '배치 저장 · 미확정'; }
export interface HqExam { examId: string; name: string; examDate: string; status: string }
export interface HqSession { sessionId: string; roomId: string; state: string; dataKind: string }
export interface HqPeriod { periodId: string; periodNo: number; name: string; status: string; scheduledStart: string; scheduledEnd: string; sessions: HqSession[] }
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
export async function loadHqOverview(examId: string, periodId: string, signal?: AbortSignal): Promise<HqOverview> {
  const [exams, rooms, sensors] = await Promise.all([
    allPages<HqExam>('/exams', signal), allPages<HqRoom>('/rooms', signal), allPages<HqSensor>('/sensors', signal),
  ]);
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
  firstObservedAt: string; lastObservedAt: string; seatCandidates: { seatId?: string; seatLabel?: string; score?: number }[] | null; message: string | null;
}
export const roomEvents = (roomId: string, signal?: AbortSignal) => allPages<HqEvent>(`/rooms/${id(roomId)}/events`, signal);
export const roomCloud = (roomId: string, signal?: AbortSignal) => serviceRequest<RoomCloud | null>('GET', `/rooms/${id(roomId)}/cloud`, undefined, signal);
