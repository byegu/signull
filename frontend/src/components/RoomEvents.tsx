import { useEffect } from 'react';
import { roomEvents, type HqEvent } from '../api/hq';
import type { Seat } from '../api/types';
import { EVENT_RECEIVED } from '../app/proctorAlerts';
import { usePolling } from '../lib/usePolling';
import type { FloorHit } from './FloorPlan';
import { ErrorState, LevelBadge } from './ui';
import '../pages/hq/server.css';

const LEVEL = { INFO: 'info', SUSPICIOUS: 'suspect', HIGH: 'high' } as const;
const STATUS: Record<string, string> = { OPEN: '미처리', REVIEWING: '확인 중', RELAYED: '전달됨', CLOSED: '종료' };
const time = (value: string) => new Date(value).toLocaleString('ko-KR');
const newest = (a: HqEvent, b: HqEvent) => b.lastObservedAt.localeCompare(a.lastObservedAt);
/** 끝나지 않은 사건이 위, 최근 관측 순. 번호는 끝나지 않은 사건에만 붙고 평면도 번호와 같다 */
const ordered = (events: HqEvent[]) => [...events].sort((a, b) => Number(a.status === 'CLOSED') - Number(b.status === 'CLOSED') || newest(a, b));

type EventsQuery = { data: HqEvent[] | null; error: string | null; refresh: () => void };

/** 고사실에 저장된 사건을 5초마다, 실시간 알림(SSE)이 오면 바로 다시 읽는다. 감독관 접속·시험 선택과 상관없이 DB에서 읽는다. roomId 가 없으면 읽지 않는다 */
export function useRoomEvents(roomId: string | null): EventsQuery {
  const query = usePolling(`events:${roomId}`, s => roomId ? roomEvents(roomId, s) : Promise.resolve([]));
  const refresh = query.refresh;
  useEffect(() => { window.addEventListener(EVENT_RECEIVED, refresh); return () => window.removeEventListener(EVENT_RECEIVED, refresh); }, [refresh]);
  return query;
}

/** 끝나지 않은 사건의 첫 좌석 후보를 평면도 번호로 바꾼다. 좌석을 못 찾으면 그 사건은 평면도에 그리지 않는다 */
export function eventHits(events: HqEvent[] | null, seats: Seat[]): FloorHit[] {
  return ordered(events ?? []).filter(e => e.status !== 'CLOSED').flatMap((e, i) => {
    const c = e.seatCandidates?.[0];
    const seat = c && seats.find(s => (c.seatLabel && s.label === c.seatLabel) || (c.seatId && s.seatId === c.seatId));
    return seat ? [{ no: i + 1, xM: seat.posXM, yM: seat.posYM }] : [];
  });
}

/** 끝나지 않은 사건의 후보 좌석 ID. 평면도·3D 가 빨간 책상으로 그린다 (본부 Plan 과 같은 규칙: 후보 전부) */
export function eventSeatIds(events: HqEvent[] | null, seats: Seat[]): Set<string> {
  const open = (events ?? []).filter(e => e.status !== 'CLOSED').flatMap(e => e.seatCandidates ?? []);
  return new Set(seats.filter(s => open.some(c => (c.seatLabel && c.seatLabel === s.label) || (c.seatId && c.seatId === s.seatId))).map(s => s.seatId));
}

export function RoomEvents({ query }: { query: EventsQuery }) {
  const events = ordered(query.data ?? []);
  let no = 0;
  return <div className="hq-server-sensors"><h3>탐지 사건 {query.data ? `${events.length}건` : ''}</h3>
    {query.error ? <ErrorState message={query.error} onRetry={query.refresh} />
      : events.length ? <ul>{events.map(e => {
        const seat = e.seatCandidates?.[0]?.seatLabel;
        return <li key={e.eventId}><b>{e.status === 'CLOSED' ? '' : `${++no}. `}<LevelBadge level={LEVEL[e.severity] ?? 'info'} /> {STATUS[e.status] ?? e.status} · {seat ? `${seat} 좌석 주변 추정` : '위치 미산출'}</b>
          {e.message && <span>{e.message}</span>}
          <small>사건 #{e.eventId} · 세션 {e.sessionId} · 최근 관측 {time(e.lastObservedAt)}{e.revision > 1 ? ` · 갱신 ${e.revision - 1}회` : ''}</small></li>;
      })}</ul>
      : <p>{query.data ? '저장된 사건이 없습니다.' : '사건을 불러오는 중이에요'}</p>}
  </div>;
}
