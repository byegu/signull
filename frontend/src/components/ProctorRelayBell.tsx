import { useEffect, useState } from 'react';
import { FIELD_RESULTS, proctorAcknowledgeEvent, recordFieldResult, type FieldResult } from '../api/hq';
import { EVENT_RECEIVED } from '../app/proctorAlerts';
import { OPEN_RELAYS } from '../lib/relayNotices';
import { loadRelays } from '../lib/relays';
import { useToast } from '../app/toastContext';
import { usePolling } from '../lib/usePolling';
import { FieldResultForm } from './RoomEvents';
import { Modal } from './ui';

const hhmm = (value: string) => new Date(value).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit' });

function BellIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M5 8a5 5 0 0 1 10 0c0 4 1.5 5.5 1.5 5.5h-13S5 12 5 8z" />
      <path d="M8.3 16.5a1.8 1.8 0 0 0 3.4 0" />
    </svg>
  );
}

/**
 * 감독관 화면 오른쪽 위 알림 종. 본부가 현장 전달을 기록하면 숫자가 붙고, 누르면 전달 목록이 모달로 뜬다.
 * 전달을 골라 현장 확인 결과(기기 발견·없음·판단 불가)와 메모를 보내면 본부 화면·알림과 종료 보고서에 들어간다.
 */
export function ProctorRelayBell({ operatorId, roomIds }: { operatorId: string; roomIds: string[] }) {
  const rooms = roomIds.join(',');
  const query = usePolling(`relays:${rooms}`, (signal) => loadRelays(rooms ? rooms.split(',') : [], signal));
  const refresh = query.refresh;
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => {
    const show = () => { setOpen(true); refresh(); };
    window.addEventListener(EVENT_RECEIVED, refresh);
    window.addEventListener(OPEN_RELAYS, show);
    return () => { window.removeEventListener(EVENT_RECEIVED, refresh); window.removeEventListener(OPEN_RELAYS, show); };
  }, [refresh]);
  const relays = query.data ?? [];
  const pending = relays.filter((r) => !r.result).length;

  const send = async (eventId: string, result: FieldResult, note: string | null) => {
    setError(null);
    try {
      await recordFieldResult(eventId, operatorId, result, note);
      setSelected(null);
      toast.show({ title: '본부에 현장 결과를 보냈어요', description: FIELD_RESULTS[result], level: 'info' });
      refresh();
    } catch (e) { setError(e instanceof Error ? e.message : '현장 결과를 보내지 못했어요'); }
  };
  const ack = async (eventId: string) => {
    setBusy(true); setError(null);
    try { await proctorAcknowledgeEvent(eventId, operatorId); refresh(); }
    catch (e) { setError(e instanceof Error ? e.message : '확인을 보내지 못했어요'); }
    finally { setBusy(false); }
  };

  return (
    <>
      <button type="button" className="relay-bell" aria-label={`본부 전달 알림${pending ? ` ${pending}건 응답 대기` : ''}`} onClick={() => { setOpen(true); refresh(); }}>
        <BellIcon />
        {pending > 0 && <span className="relay-bell-count" aria-hidden>{pending > 9 ? '9+' : pending}</span>}
      </button>
      <Modal open={open} className="relay-modal" title="본부 전달 알림" onClose={() => { setOpen(false); setSelected(null); }}>
        {error && <p className="error-text" role="alert">{error}</p>}
        {query.error && !query.data ? <p className="error-text">{query.error}</p>
          : !relays.length ? <p className="muted">{query.data ? '본부에서 전달한 내용이 없어요.' : '불러오는 중이에요'}</p>
          : <ul className="relay-list">
            {relays.map((r) => (
              <li key={r.eventId} className={`relay-item ${r.result ? 'done' : 'pending'}`}>
                <button type="button" className="relay-item-head" aria-expanded={selected === r.eventId} onClick={() => setSelected(selected === r.eventId ? null : r.eventId)}>
                  <b>{r.text || '현장 확인을 요청했어요'}</b>
                  <small>
                    {hhmm(r.relayedAt)} 본부 전달 · 사건 #{r.eventId}
                    {r.result ? ` · ${hhmm(r.respondedAt!)} 응답 ${FIELD_RESULTS[r.result] ?? r.result}` : r.ackedAt ? ` · ${hhmm(r.ackedAt)} 확인함 · 결과 전송 전` : ' · 응답 전'}
                  </small>
                </button>
                {selected === r.eventId && (
                  <div className="relay-item-body">
                    {!r.result && !r.ackedAt && <button type="button" className="btn btn-sm" disabled={busy} onClick={() => void ack(r.eventId)}>확인했어요 (현장 확인 중)</button>}
                    <FieldResultForm eventId={r.eventId} submitLabel={r.result ? '결과 다시 보내기' : '본부에 결과 보내기'}
                      onSave={(result, note) => send(r.eventId, result, note)} onCancel={() => setSelected(null)} />
                  </div>
                )}
              </li>
            ))}
          </ul>}
      </Modal>
    </>
  );
}
