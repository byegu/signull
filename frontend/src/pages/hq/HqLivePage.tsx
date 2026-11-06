import { useEffect, useId, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { EmptyState, LevelBadge } from '../../components/ui';
import {
  HQ_ROOMS, RESULT_LABEL, STATUS_LABEL, canRecord, candidateLevel, isOpen,
  markDelivered, markRedelivered, recordResult, reviseResult, roomOf, signalName,
  type HqIncident, type HqRoom, type IncidentResult, type RoomId,
} from './hqMock';
import { HqHeader, Plan, liveLink } from './HqPages';
import { useHq } from './HqState';
import './live.css';

/** 전달 후 이 시간이 지나도 응답이 없으면 다시 전달하라고 알린다. 기존 정책 유지 */
const REDELIVER_AFTER_SEC = 120;
const dbm = (rssi: number) => `${rssi < 0 ? '−' : ''}${Math.abs(rssi)} dBm`;
const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
const RESULT_TEXT: Record<IncidentResult, string> = {
  found: '기기를 발견했어요', false_positive: '기기가 없었어요 (오탐)', hold: '현장에서 확인하지 못했어요',
};

/** C-02: 선택한 고사실의 위치와 사건 처리 상태를 확인한다. */
export function HqLivePage() {
  const [params] = useSearchParams();
  const { state } = useHq();
  const fallback = state.incidents.find(isOpen) ?? state.incidents[0];
  const room = roomOf(HQ_ROOMS.find((item) => item.roomId === params.get('room'))?.roomId ?? fallback?.roomId ?? HQ_ROOMS[0].roomId);
  const roomIncidents = state.incidents.filter((item) => item.roomId === room.roomId);
  const incident = roomIncidents.find((item) => item.incidentId === params.get('incident')) ?? roomIncidents.find(isOpen) ?? roomIncidents[0];

  return (
    <>
      <HqHeader title="실시간 탐지" room={room.label} live />
      <main className="hq-live-page">
        <h1 className="hq-live-sr-only">{room.label} 실시간 탐지</h1>
        <nav className="hq-live-rooms" aria-label="고사실 선택">
          {HQ_ROOMS.map((item) => (
            <Link key={item.roomId} to={`/hq/live?room=${item.roomId}`} aria-current={item.roomId === room.roomId ? 'page' : undefined}>
              {item.label}<span>미처리 {state.incidents.filter((i) => i.roomId === item.roomId && isOpen(i)).length}</span>
            </Link>
          ))}
        </nav>
        {state.ended && <p className="hq-live-ended" role="status">교시 종료 · 전달은 끝났고, 남은 사건의 결과만 기록할 수 있어요.</p>}
        {roomIncidents.length > 1 && (
          <details className="card hq-live-incidents" open>
            <summary>사건 목록 · {roomIncidents.length}건</summary>
            <div>
              {roomIncidents.map((item) => (
                <Link key={item.incidentId} to={liveLink(item)} aria-current={item.incidentId === incident?.incidentId ? 'true' : undefined}>
                  <span><LevelBadge level={item.kind === 'high' ? 'high' : 'suspect'} /> {STATUS_LABEL[item.status]}</span>
                  <b>{item.seatLabel}번 좌석 주변 추정</b>
                  <small>{item.detectedAt} · 사건 #{item.incidentId}</small>
                </Link>
              ))}
            </div>
          </details>
        )}
        <div className="hq-live-grid">
          <PlanPanel key={room.roomId} roomId={room.roomId} incident={incident} />
          <div className="hq-live-stack">
            {incident ? (
              // 사건을 바꾸면 입력 중인 결과·메모도 새로 시작한다.
              <IncidentCard key={incident.incidentId} incident={incident} ended={state.ended} />
            ) : <ObservationCard room={room} ended={state.ended} />}
            <details className="card hq-live-history" key={`history-${incident?.incidentId ?? room.roomId}`}>
              <summary>최근 기록 보기</summary>
              {incident ? <StepList incident={incident} /> : <p>아직 기록된 사건이 없어요.</p>}
            </details>
          </div>
        </div>
        <p className="hq-live-demo">예시 데이터 · 실제 센서 연결·수신 상태 및 탐지 결과와 연동되지 않은 화면이에요.</p>
      </main>
    </>
  );
}

function ObservationCard({ room, ended }: { room: HqRoom; ended: boolean }) {
  return (
    <section className="card hq-live-observation" aria-label="고사실 상태">
      <h2>{room.label} · {ended ? '교시 종료' : '신호 확인'}</h2>
      <p className="hq-caption">담당 {room.proctorName} · 내선 {room.extension}</p>
      <div className="hq-live-soft"><b>현재 확인할 사건이 없어요</b></div>
      <dl className="hq-live-facts">
        <div><dt>등록 센서</dt><dd>{room.sensorCount}개</dd></div>
        <div><dt>연결·수신 상태</dt><dd>실제 연동 전</dd></div>
      </dl>
    </section>
  );
}

function PlanPanel({ roomId, incident }: { roomId: RoomId; incident?: HqIncident }) {
  const [view, setView] = useState<'히트맵' | '3D' | '신호' | '기록'>('히트맵');
  return (
    <section className="card hq-live-plan" aria-label="고사실 평면도">
      <div className="hq-live-plan-head">
        <h2>좌석 배치 · {incident?.status === 'closed' ? '사건 발생 당시' : '신호 위치'}</h2>
        <div className="hq-tabs" role="group" aria-label="평면도 보기">
          {(['히트맵', '3D', '신호', '기록'] as const).map((item) => (
            <button key={item} aria-pressed={view === item} className={view === item ? 'active' : ''} onClick={() => setView(item)}>{item}</button>
          ))}
        </div>
      </div>
      {(view === '히트맵' || view === '3D') && (
        <div className="hq-live-plan-body"><Plan roomId={roomId} incidents={incident ? [incident] : []} view3d={view === '3D'} /></div>
      )}
      {view === '신호' && (
        <div className="hq-live-tab-content">
          <h3>감지된 신호</h3>
          {incident ? <SignalEvidence incident={incident} /> : <EmptyState title="감지된 신호가 없어요" />}
        </div>
      )}
      {view === '기록' && (
        <div className="hq-live-tab-content">
          <h3>선택한 사건의 기록</h3>
          {incident ? <StepList incident={incident} /> : <EmptyState title="기록이 없어요" />}
        </div>
      )}
      <p className="hq-live-plan-caption">색상은 {incident?.status === 'closed' ? '사건 발생 당시의' : '신호가 감지된'} 추정 위치예요. 실제 위치는 현장에서 확인해 주세요. 좌석·센서 위치는 예시입니다.</p>
    </section>
  );
}

function StepList({ incident }: { incident: HqIncident }) {
  return (
    <ol className="hq-live-timeline">
      <li><time>{incident.detectedAt}</time><span>{incident.title}</span></li>
      {incident.steps.map((step, index) => (
        <li key={`${step.at}-${index}`}><time>{step.at}</time><span>{step.title}{step.detail && ` · ${step.detail}`}</span></li>
      ))}
    </ol>
  );
}

function SignalEvidence({ incident }: { incident: HqIncident }) {
  return (
    <>
      <dl className="hq-live-facts">
        <div><dt>신호</dt><dd>{signalName(incident)}</dd></div>
        <div><dt>신호 세기</dt><dd>{dbm(incident.signal.rssi)}</dd></div>
        <div><dt>지속</dt><dd>{mmss(incident.signal.durationSec)}</dd></div>
      </dl>
      <p className="hq-caption">후보 좌석 · 추정 가능성 (예시)</p>
      {incident.candidates.map((candidate) => (
        <div className="hq-candidate" key={candidate.seatLabel}>
          <b>{candidate.seatLabel}번</b><span><i style={{ width: `${candidate.pct}%` }} /></span><small>{candidateLevel(candidate.pct)}</small>
        </div>
      ))}
    </>
  );
}

function IncidentCard({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const [recording, setRecording] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const recordButton = useRef<HTMLButtonElement>(null);
  const wasRecording = useRef(false);
  const room = roomOf(incident.roomId);
  const showForm = recording && canRecord(incident, ended);
  // 입력을 시작하면 제목, 취소하면 원래 버튼, 결과를 확정하면 상태 제목으로 포커스를 옮긴다.
  useEffect(() => {
    if (showForm) heading.current?.focus();
    else if (wasRecording.current) (recordButton.current ?? heading.current)?.focus();
    wasRecording.current = showForm;
  }, [showForm]);
  const high = !ended && incident.kind === 'high' && isOpen(incident);

  return (
    <section className={`card hq-live-case${high ? ' hq-live-high' : ''}`} aria-label="사건 처리">
      <div className="hq-live-sr-only" role="status">{room.label} 사건 #{incident.incidentId} · {STATUS_LABEL[incident.status]}</div>
      {showForm ? (
        <>
          <h2 ref={heading} tabIndex={-1}>{incident.status === 'revising' ? '확인 결과 수정' : '현장 확인 결과'}</h2>
          <p className="hq-caption">{room.label} · {incident.seatLabel}번 좌석 주변 추정</p>
          <ResultForm incident={incident} ended={ended} onClose={() => { setRecording(false); }} />
        </>
      ) : (
        <>
          <div className="hq-live-case-meta"><LevelBadge level={incident.kind === 'high' ? 'high' : 'suspect'} /><span>사건 #{incident.incidentId}</span></div>
          {incident.status === 'new' ? (
            <>
              <h2 className="hq-live-location">{incident.seatLabel}번 좌석 주변 추정<br />{incident.alertLabel ?? '등록되지 않은 무선 신호'}</h2>
              <p className="hq-caption">{incident.detectedAt} 감지 · {room.label}</p>
              <p className="hq-caption">위치는 추정이며 현장 확인이 필요해요.</p>
            </>
          ) : (
            <>
              <h2 ref={heading} tabIndex={-1}>{incident.status === 'waiting' ? '현장 담당자에게 전달했어요' : incident.status === 'closed' ? `사건 종결 · ${incident.result ? RESULT_LABEL[incident.result] : ''}` : STATUS_LABEL[incident.status]}</h2>
              <p className="hq-caption">{room.label} · {incident.seatLabel}번 좌석 주변 추정</p>
            </>
          )}
          {incident.status !== 'closed' && <DeliveryStep incident={incident} ended={ended} />}
          {incident.status === 'closed' ? <ClosedResult incident={incident} ended={ended} /> : (
            <>
              {incident.status === 'deferred' && <p className="hq-live-soft">판단 보류 · {incident.memo || '메모 없음'}<br />추가 확인 후 결과를 다시 기록해 주세요.</p>}
              {canRecord(incident, ended) && (
                <div className="hq-live-record-action">
                  <p className="hq-caption">{ended ? '교시가 끝나 전달 없이 결과를 바로 기록해요.' : '현장 확인 결과를 받으면 기록해 주세요.'}</p>
                  <button ref={recordButton} className="btn btn-primary" onClick={() => setRecording(true)}>{incident.status === 'revising' ? '확인 결과 수정' : '확인 결과 기록'}</button>
                </div>
              )}
            </>
          )}
          <details className="hq-live-evidence"><summary>신호와 위치 추정 근거 보기</summary><SignalEvidence incident={incident} /></details>
        </>
      )}
    </section>
  );
}

function ClosedResult({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const { update } = useHq();
  return (
    <>
      <p className="hq-caption">{incident.closedAt} 종결</p>
      <div className="hq-live-soft">감독관 확인 결과 · {incident.result && RESULT_LABEL[incident.result]}</div>
      <div className="hq-live-soft">메모 · {incident.memo || '메모 없음'}</div>
      <p className="hq-caption">결과 정정 시 처리 기록도 함께 남아요.</p>
      <button className="btn btn-primary hq-live-bottom-action" disabled={ended} onClick={() => update((previous) => reviseResult(previous, incident.incidentId))}>결과 바꾸기</button>
    </>
  );
}

function DeliveryStep({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const { update } = useHq();
  const [copyStatus, setCopyStatus] = useState('');
  const [now, setNow] = useState(Date.now);
  const waiting = incident.status === 'waiting' && !ended;
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [waiting]);
  const waitingSec = waiting && incident.deliveredAtMs ? Math.max(0, Math.floor((now - incident.deliveredAtMs) / 1000)) : 0;
  if (incident.status === 'new' && !ended) {
    return (
      <div className="hq-live-delivery">
        <p className="hq-caption">현재 단계</p><h3>현장에 전달할 내용</h3>
        <p className="hq-caption">무전이나 전화로 직접 전달해 주세요.</p>
        <blockquote>{incident.message}</blockquote>
        <div className="hq-live-actions">
          <button className="btn" onClick={async () => {
            try { await navigator.clipboard.writeText(incident.message); setCopyStatus('전달 문구를 복사했어요.'); }
            catch { setCopyStatus('복사하지 못했어요. 위 문구를 직접 선택해 복사해 주세요.'); }
          }}>전달 문구 복사</button>
          <button className="btn btn-primary" onClick={() => update((previous) => markDelivered(previous, incident.incidentId))}>전달 기록하기</button>
        </div>
        <p className="hq-caption">전달을 기록하면 현장 확인 결과를 입력할 수 있어요.</p>
        <p className="hq-caption" role="status">{copyStatus}</p>
      </div>
    );
  }
  return (
    <div className="hq-live-delivery-status">
      <p className="hq-caption">{incident.deliveredAt ? `${incident.deliveredAt} 전달${waiting ? ` · 응답 대기 ${mmss(waitingSec)}` : ''}` : '전달하지 않음 · 교시 종료 후 처리'}</p>
      <details className="hq-live-soft"><summary>전달 내용 다시 보기</summary><p>{incident.message}</p></details>
      {waiting && waitingSec >= REDELIVER_AFTER_SEC && <div className="hq-live-redeliver"><p>현장 응답이 없으면 다시 전달해 주세요.</p><button className="btn" onClick={() => update((previous) => markRedelivered(previous, incident.incidentId))}>다시 전달</button></div>}
    </div>
  );
}

function ResultForm({ incident, ended, onClose }: { incident: HqIncident; ended: boolean; onClose: () => void }) {
  const { update } = useHq();
  const [result, setResult] = useState<IncidentResult | null>(null);
  const [memo, setMemo] = useState('');
  const name = useId();
  const allowed = canRecord(incident, ended);
  return (
    <form className="hq-live-result-form" onSubmit={(event) => {
      event.preventDefault();
      if (!result || !allowed) return;
      update((previous) => recordResult(previous, incident.incidentId, result, memo));
      onClose();
    }}>
      <fieldset disabled={!allowed}>
        <legend>{incident.status === 'revising' ? '새 결과를 선택해 주세요' : '확인 결과를 선택해 주세요'}</legend>
        {(Object.keys(RESULT_TEXT) as IncidentResult[]).map((item) => (
          <label key={item} className={result === item ? 'selected' : ''}><input type="radio" name={name} checked={result === item} onChange={() => setResult(item)} />{RESULT_TEXT[item]}</label>
        ))}
      </fieldset>
      <label className="hq-live-memo">{incident.status === 'revising' ? '수정 메모 · 선택' : '메모 · 선택'}<textarea value={memo} onChange={(event) => setMemo(event.target.value)} placeholder="확인한 내용을 간단히 적어 주세요" /></label>
      <p className="hq-caption">담당 감독관 · {roomOf(incident.roomId).proctorName}</p>
      {incident.status === 'revising' && <p className="hq-caption">이전 처리 내역은 최근 기록에서 확인할 수 있어요.</p>}
      <div className="hq-live-actions hq-live-form-actions"><button type="button" className="btn" onClick={onClose}>취소</button><button type="submit" className="btn btn-primary" disabled={!result || !allowed}>{result === 'hold' ? '판단 보류 기록' : '결과 기록 · 종결'}</button></div>
    </form>
  );
}
