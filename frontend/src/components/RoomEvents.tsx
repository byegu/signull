import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { ACTION_LABEL, FIELD_RESULTS, eventActions, proctorAcknowledgeEvent, recordFieldResult, roomEvents, type FieldResult, type HqEvent, type HqEventAction } from '../api/hq';
import type { Seat } from '../api/types';
import { EVENT_RECEIVED } from '../app/proctorAlerts';
import { EVENTS_CLEARED, afterCleared, clearShortcut, readClearedAt, writeClearedAt } from '../lib/eventsCleared';
import { seatHits, seatLevels } from '../lib/seatMarks';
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
const hhmmss = (value: string) => new Date(value).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const isHigh = (e: HqEvent) => e.severity === 'HIGH';

/** 고사실 사건 + 감독관 확인(PROCTOR_ACK) 시각 + 마지막 현장 결과 메모 + 조치 기록(본부 처리 기록과 같은 내용). 확인해도 사건 상태는 그대로라 화면이 따로 구분한다 */
export type RoomEvent = HqEvent & { proctorAckAt: string | null; fieldNote: string | null; actions: HqEventAction[] };

const open = (e: RoomEvent) => e.status !== 'CLOSED';
/** 화면이 경고로 그리는 사건: 끝나지 않았고 감독관이 확인도, 현장 결과 기록도 하지 않은 것 */
const unconfirmed = (e: RoomEvent) => open(e) && !e.proctorAckAt && !e.fieldResult;
const newest = (a: HqEvent, b: HqEvent) => b.lastObservedAt.localeCompare(a.lastObservedAt);
/** 미확인 → 확인함 → 종료 순, 같은 묶음 안에서는 최근 관측 순. 확인한 사건도 목록에 남는다 */
const rank = (e: RoomEvent) => (unconfirmed(e) ? 0 : open(e) ? 1 : 2);
const ordered = (events: RoomEvent[]) => [...events].sort((a, b) => rank(a) - rank(b) || newest(a, b));

type EventsQuery = { data: RoomEvent[] | null; error: string | null; refresh: () => void };

/**
 * 사건마다 조치 이력을 읽어 감독관 확인 시각·마지막 현장 결과 메모·처리 기록을 붙인다.
 * ponytail: 사건 수만큼 요청한다. 고사실 사건이 수십 건을 넘으면 사건 목록 API 가 확인 여부를 같이 주게 바꾼다
 */
async function withAcks(events: HqEvent[], signal: AbortSignal): Promise<RoomEvent[]> {
  return Promise.all(events.map(async (e) => {
    const actions = await eventActions(e.eventId, signal);
    const last = (type: string) => actions.filter((a) => a.actionType === type).at(-1);
    return { ...e, proctorAckAt: last('PROCTOR_ACK')?.actedAt ?? null, fieldNote: last('FIELD_RESULT')?.note ?? null, actions };
  }));
}

/**
 * 고사실에 저장된 사건을 5초마다, 실시간 알림(SSE)이 오면 바로 다시 읽는다. 감독관 접속·시험 선택과 상관없이 DB에서 읽는다. roomId 가 없으면 읽지 않는다.
 * 숨김 단축키(Ctrl+Shift+X)를 누른 뒤에는 그 뒤에 처음 관측된 사건만 돌려준다. 목록·평면도 표시가 같은 기준을 쓴다 (S15P31B104-243)
 */
export function useRoomEvents(roomId: string | null): EventsQuery {
  const query = usePolling(`events:${roomId}`, async s => roomId ? withAcks(await roomEvents(roomId, s), s) : []);
  const refresh = query.refresh;
  useEffect(() => { window.addEventListener(EVENT_RECEIVED, refresh); return () => window.removeEventListener(EVENT_RECEIVED, refresh); }, [refresh]);
  const [cleared, setCleared] = useState(() => ({ roomId, at: readClearedAt(roomId) }));
  const clearedAt = cleared.roomId === roomId ? cleared.at : readClearedAt(roomId);
  useEffect(() => {
    if (!roomId) return;
    const onCleared = (ev: Event) => {
      const d = (ev as CustomEvent<{ roomId: string; at: string | null }>).detail;
      if (d?.roomId === roomId) setCleared({ roomId, at: d.at });
    };
    const onKey = (ev: KeyboardEvent) => {
      const action = clearShortcut(ev);
      if (!action) return;
      ev.preventDefault();
      // 같은 화면에 이 훅이 여럿이면 각자 저장하지만 같은 고사실·같은 동작이라 결과가 같다
      writeClearedAt(roomId, action === 'clear' ? new Date().toISOString() : null);
    };
    window.addEventListener(EVENTS_CLEARED, onCleared);
    window.addEventListener('keydown', onKey);
    return () => { window.removeEventListener(EVENTS_CLEARED, onCleared); window.removeEventListener('keydown', onKey); };
  }, [roomId]);
  const data = useMemo(() => query.data && afterCleared(query.data, clearedAt), [query.data, clearedAt]);
  return useMemo(() => ({ ...query, data }), [query, data]);
}

type Candidate = NonNullable<HqEvent['seatCandidates']>[number];
const matches = (c: Candidate, s: Seat) => (c.seatLabel && s.label === c.seatLabel) || (c.seatId && s.seatId === c.seatId);

const firstSeat = (e: HqEvent, seats: Seat[]) => {
  const c = e.seatCandidates?.[0];
  return c ? seats.find(s => matches(c, s)) : undefined;
};

/**
 * 감독관이 확인하지 않은 사건의 첫 좌석 후보에 신호 표시(위험 빨강·의심 주황). 같은 좌석은 하나로 합쳐 건수를 쓴다.
 * 감독관이 확인했거나 현장 결과를 기록한 사건은 표시하지 않는다 (본부 planMarks 와 같은 규칙, S15P31B104-220)
 */
export function eventHits(events: RoomEvent[] | null, seats: Seat[]): FloorHit[] {
  return seatHits(ordered(events ?? []).filter(unconfirmed).map(e => ({ seat: firstSeat(e, seats), high: isHigh(e) })));
}

/** 미확인 사건의 후보 좌석 ID. 평면도·3D 가 위험은 빨간, 의심은 주황 책상으로 그린다 (본부 Plan 과 같은 규칙: 후보 전부). 확인한 사건의 좌석은 칠하지 않는다 */
export function eventSeatIds(events: RoomEvent[] | null, seats: Seat[]): { alerts: Set<string>; suspects: Set<string> } {
  return seatLevels((events ?? []).filter(unconfirmed).map(e => ({ high: isHigh(e), seats: seats.filter(s => (e.seatCandidates ?? []).some(c => matches(c, s))) })));
}

/** 현장 결과 입력. 결과 하나는 꼭 고르고, 메모(예: AI 글래스 발견)는 선택이다. 저장하면 리포트에 들어간다 */
export function FieldResultForm({ eventId, onSave, onCancel, submitLabel = '결과 저장' }: { eventId: string; onSave(result: FieldResult, note: string | null): Promise<void>; onCancel(): void; submitLabel?: string }) {
  const [result, setResult] = useState<FieldResult | null>(null);
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!result) return;
    setSaving(true);
    try { await onSave(result, note.trim() || null); } finally { setSaving(false); }
  };
  return <form className="field-result-form" onSubmit={(ev) => void submit(ev)}>
    <fieldset>
      <legend>현장 확인 결과</legend>
      {(Object.keys(FIELD_RESULTS) as FieldResult[]).map((value) => <label key={value} className={`field-result-option ${result === value ? 'on' : ''}`}>
        <input type="radio" name={`field-result-${eventId}`} value={value} checked={result === value} onChange={() => setResult(value)} /> {FIELD_RESULTS[value]}
      </label>)}
    </fieldset>
    <label className="field-result-note">메모 <small>(선택 · 리포트에 들어가요)</small>
      <textarea rows={2} maxLength={4000} value={note} onChange={(ev) => setNote(ev.target.value)} placeholder="예: AI 글래스 발견. 응시자 가방 안에 있었음" />
    </label>
    <div className="field-result-buttons">
      <button type="submit" className="btn btn-sm btn-primary" disabled={!result || saving}>{saving ? '저장 중…' : submitLabel}</button>
      <button type="button" className="btn btn-sm" disabled={saving} onClick={onCancel}>취소</button>
    </div>
  </form>;
}

/**
 * 사건 목록. ackAs(감독관 ID)를 주면 미확인 사건에 "확인했어요" 버튼(PROCTOR_ACK)과, 모든 사건에 "현장 결과 기록" 버튼(FIELD_RESULT)을 둔다.
 * 둘 다 사건 상태는 그대로다. 미확인은 위험 빨강·의심 주황 테두리, 확인했거나 결과를 남긴 사건은 회색으로 목록에 남는다
 */
export function RoomEvents({ query, ackAs }: { query: EventsQuery; ackAs?: string | null }) {
  const events = ordered(query.data ?? []);
  const waiting = events.filter(unconfirmed).length;
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [ackError, setAckError] = useState<string | null>(null);
  const saveResult = async (eventId: string, result: FieldResult, note: string | null) => {
    if (!ackAs) return;
    setAckError(null);
    try { await recordFieldResult(eventId, ackAs, result, note); setEditing(null); query.refresh(); }
    catch (e) { setAckError(e instanceof Error ? e.message : '현장 결과를 저장하지 못했어요'); }
  };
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
        return <li key={e.eventId} className={`room-event ${state}${isHigh(e) ? '' : ' suspect'}`}>
          <b><LevelBadge level={LEVEL[e.severity] ?? 'info'} /> {STATE[state]}{HQ_STATUS[e.status] ? ` · ${HQ_STATUS[e.status]}` : ''} · {seat ? `${seat} 좌석 주변 추정` : '위치 미산출'}</b>
          {e.message && <span>{e.message}</span>}
          <small>사건 #{e.eventId} · 세션 {e.sessionId} · 최근 관측 {time(e.lastObservedAt)}{e.revision > 1 ? ` · 갱신 ${e.revision - 1}회` : ''}</small>
          {e.proctorAckAt && <span className="room-event-ack">✓ 감독관 확인함 {hhmm(e.proctorAckAt)}</span>}
          {e.fieldResult && <span className={`room-event-result ${e.fieldResult}`}>현장 결과 · {FIELD_RESULTS[e.fieldResult as FieldResult] ?? e.fieldResult}{e.fieldNote ? ` — ${e.fieldNote}` : ''}</span>}
          {/* 본부 실시간 화면의 처리 기록과 같은 내용 */}
          <details className="room-event-history">
            <summary>처리 기록 보기</summary>
            <ol>
              <li><time>{hhmmss(e.firstObservedAt)}</time>신호 감지</li>
              {e.actions.map(a => <li key={a.actionId}><time>{hhmmss(a.actedAt)}</time>{[ACTION_LABEL[a.actionType] ?? a.actionType, a.result && (FIELD_RESULTS[a.result as FieldResult] ?? a.result), a.note].filter(Boolean).join(' · ')}</li>)}
            </ol>
          </details>
          {ackAs && (editing === e.eventId
            ? <FieldResultForm eventId={e.eventId} onSave={(result, note) => saveResult(e.eventId, result, note)} onCancel={() => setEditing(null)} />
            : <div className="room-event-actions">
              {state === 'unconfirmed' && <button type="button" className="btn btn-sm btn-primary" disabled={busy !== null} onClick={() => void confirm(e.eventId)}>
                {busy === e.eventId ? '저장 중…' : '확인했어요'}
              </button>}
              <button type="button" className="btn btn-sm" onClick={() => setEditing(e.eventId)}>{e.fieldResult ? '현장 결과 고치기' : '현장 결과 기록'}</button>
            </div>)}
        </li>;
      })}</ul>
      : <p>{query.data ? '저장된 사건이 없습니다.' : '사건을 불러오는 중이에요'}</p>}
  </div>;
}
