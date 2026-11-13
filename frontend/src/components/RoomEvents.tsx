import { useEffect, useState } from 'react';
import { eventActions, proctorAcknowledgeEvent, roomEvents, type HqEvent } from '../api/hq';
import type { Seat } from '../api/types';
import { EVENT_RECEIVED } from '../app/proctorAlerts';
import { usePolling } from '../lib/usePolling';
import type { FloorHit } from './FloorPlan';
import { ErrorState, LevelBadge } from './ui';
import '../pages/hq/server.css';

const LEVEL = { INFO: 'info', SUSPICIOUS: 'suspect', HIGH: 'high' } as const;
/** 감독관 목록의 상태 이름. 사건 status 는 본부 처리 상태라 감독관 확인으로는 바뀌지 않으므로, 확인 여부로 이름을 붙이고 본부 처리 중이면 덧붙인다 */
const STATE = { unconfirmed: '미확인', confirmed: '확인함', closed: '종료' } as const;
const HQ_STATUS: Record<string, string> = { REVIEWING: '본부 확인 중', RELAYED: '본부 전달됨' };
const time = (value: string) => new Date(value).toLocaleString('ko-KR');
const hhmm = (value: string) => new Date(value).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' });

/** 고사실 사건 + 감독관 확인(PROCTOR_ACK) 시각. 확인해도 사건 상태는 그대로라 화면이 따로 구분한다 */
export type RoomEvent = HqEvent & { proctorAckAt: string | null };

const open = (e: RoomEvent) => e.status !== 'CLOSED';
/** 화면이 경고로 그리는 사건: 끝나지 않았고 감독관이 아직 확인하지 않은 것 */
const unconfirmed = (e: RoomEvent) => open(e) && !e.proctorAckAt;
const newest = (a: HqEvent, b: HqEvent) => b.lastObservedAt.localeCompare(a.lastObservedAt);
/** 미확인 → 확인함 → 종료 순, 같은 묶음 안에서는 최근 관측 순. 확인한 사건도 목록에 남는다 */
const rank = (e: RoomEvent) => (unconfirmed(e) ? 0 : open(e) ? 1 : 2);
const ordered = (events: RoomEvent[]) => [...events].sort((a, b) => rank(a) - rank(b) || newest(a, b));

type EventsQuery = { data: RoomEvent[] | null; error: string | null; refresh: () => void };

/**
 * 끝나지 않은 사건마다 조치 이력을 읽어 감독관 확인 시각을 붙인다.
 * ponytail: 사건 수만큼 요청한다. 고사실 사건이 수십 건을 넘으면 사건 목록 API 가 확인 여부를 같이 주게 바꾼다
 */
async function withAcks(events: HqEvent[], signal: AbortSignal): Promise<RoomEvent[]> {
  return Promise.all(events.map(async (e) => {
    if (e.status === 'CLOSED') return { ...e, proctorAckAt: null };
    const acks = (await eventActions(e.eventId, signal)).filter((a) => a.actionType === 'PROCTOR_ACK');
    return { ...e, proctorAckAt: acks.at(-1)?.actedAt ?? null };
  }));
}

/** 고사실에 저장된 사건을 5초마다, 실시간 알림(SSE)이 오면 바로 다시 읽는다. 감독관 접속·시험 선택과 상관없이 DB에서 읽는다. roomId 가 없으면 읽지 않는다 */
export function useRoomEvents(roomId: string | null): EventsQuery {
  const query = usePolling(`events:${roomId}`, async s => roomId ? withAcks(await roomEvents(roomId, s), s) : []);
  const refresh = query.refresh;
  useEffect(() => { window.addEventListener(EVENT_RECEIVED, refresh); return () => window.removeEventListener(EVENT_RECEIVED, refresh); }, [refresh]);
  return query;
}

/** 좌석마다 신호 표시 하나. 원 안 숫자는 그 좌석에 잡힌 사건 수. 배치에 없는 좌석은 버린다 */
export function seatHits(seatOf: (Seat | undefined)[], quiet = false): FloorHit[] {
  const count = new Map<Seat, number>();
  for (const seat of seatOf) if (seat) count.set(seat, (count.get(seat) ?? 0) + 1);
  return [...count].map(([seat, n]) => ({ no: n, xM: seat.posXM, yM: seat.posYM, ...(quiet ? { quiet } : {}) }));
}

const firstSeat = (e: HqEvent, seats: Seat[]) => {
  const c = e.seatCandidates?.[0];
  return c ? seats.find(s => (c.seatLabel && s.label === c.seatLabel) || (c.seatId && s.seatId === c.seatId)) : undefined;
};

/**
 * 끝나지 않은 사건의 첫 좌석 후보에 신호 표시. 같은 좌석은 하나로 합쳐 건수를 쓴다.
 * 미확인 사건은 빨간 퍼짐 표시, 확인만 남은 좌석은 회색 정지 표시(quiet)
 */
export function eventHits(events: RoomEvent[] | null, seats: Seat[]): FloorHit[] {
  const list = ordered(events ?? []).filter(open);
  const alert = seatHits(list.filter(unconfirmed).map(e => firstSeat(e, seats)));
  const taken = new Set(alert.map(h => `${h.xM}:${h.yM}`));
  const quiet = seatHits(list.filter(e => !unconfirmed(e)).map(e => firstSeat(e, seats)), true).filter(h => !taken.has(`${h.xM}:${h.yM}`));
  return [...alert, ...quiet];
}

/** 미확인 사건의 후보 좌석 ID. 평면도·3D 가 빨간 책상으로 그린다 (본부 Plan 과 같은 규칙: 후보 전부). 확인한 사건의 좌석은 빨갛지 않다 */
export function eventSeatIds(events: RoomEvent[] | null, seats: Seat[]): Set<string> {
  const cands = (events ?? []).filter(unconfirmed).flatMap(e => e.seatCandidates ?? []);
  return new Set(seats.filter(s => cands.some(c => (c.seatLabel && c.seatLabel === s.label) || (c.seatId && c.seatId === s.seatId))).map(s => s.seatId));
}

/**
 * 사건 목록. ackAs(감독관 ID)를 주면 미확인 사건에 "확인했어요" 버튼을 둔다(PROCTOR_ACK, 사건 상태는 그대로).
 * 미확인은 빨간 테두리, 확인한 사건은 회색으로 "확인함 시각"을 보이고 목록에 남는다
 */
export function RoomEvents({ query, ackAs }: { query: EventsQuery; ackAs?: string | null }) {
  const events = ordered(query.data ?? []);
  const waiting = events.filter(unconfirmed).length;
  const [busy, setBusy] = useState<string | null>(null);
  const [ackError, setAckError] = useState<string | null>(null);
  const confirm = async (eventId: string) => {
    if (!ackAs) return;
    setBusy(eventId); setAckError(null);
    try { await proctorAcknowledgeEvent(eventId, ackAs); query.refresh(); }
    catch (e) { setAckError(e instanceof Error ? e.message : '확인을 저장하지 못했어요'); }
    finally { setBusy(null); }
  };
  return <div className="hq-server-sensors room-events"><h3>탐지 사건 {query.data ? `${events.length}건` : ''}{waiting > 0 && <span className="badge badge-red">미확인 {waiting}</span>}</h3>
    {ackError && <p className="error-text" role="alert">{ackError}</p>}
    {query.error ? <ErrorState message={query.error} onRetry={query.refresh} />
      : events.length ? <ul>{events.map(e => {
        const seat = e.seatCandidates?.[0]?.seatLabel;
        const state = unconfirmed(e) ? 'unconfirmed' : open(e) ? 'confirmed' : 'closed';
        return <li key={e.eventId} className={`room-event ${state}`}>
          <b><LevelBadge level={LEVEL[e.severity] ?? 'info'} /> {STATE[state]}{HQ_STATUS[e.status] ? ` · ${HQ_STATUS[e.status]}` : ''} · {seat ? `${seat} 좌석 주변 추정` : '위치 미산출'}</b>
          {e.message && <span>{e.message}</span>}
          <small>사건 #{e.eventId} · 세션 {e.sessionId} · 최근 관측 {time(e.lastObservedAt)}{e.revision > 1 ? ` · 갱신 ${e.revision - 1}회` : ''}</small>
          {e.proctorAckAt ? <span className="room-event-ack">✓ 감독관 확인함 {hhmm(e.proctorAckAt)}</span>
            : state === 'unconfirmed' && ackAs && <button type="button" className="btn btn-sm btn-primary room-event-confirm" disabled={busy !== null} onClick={() => void confirm(e.eventId)}>
              {busy === e.eventId ? '저장 중…' : '확인했어요'}
            </button>}
        </li>;
      })}</ul>
      : <p>{query.data ? '저장된 사건이 없습니다.' : '사건을 불러오는 중이에요'}</p>}
  </div>;
}
