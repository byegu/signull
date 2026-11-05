import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { EmptyState, LevelBadge } from '../../components/ui';
import {
  HQ_ROOMS,
  RESULT_LABEL,
  canRecord,
  candidateLevel,
  isOpen,
  markDelivered,
  markRedelivered,
  recordResult,
  reviseResult,
  roomOf,
  signalName,
  STATUS_LABEL,
  type HqIncident,
  type IncidentResult,
} from './hqMock';
import { HqHeader, Plan } from './HqPages';
import { useHq } from './HqState';

/** 전달 후 이 시간이 지나도 응답이 없으면 다시 전달하라고 알린다 */
const REDELIVER_AFTER_SEC = 120;

const STATUS_FLOW: Record<HqIncident['status'], string> = {
  new: '신규 → 확인 중 → 전달 → 현장 확인 → 결과',
  waiting: `✓ 전달 · ${STATUS_LABEL.waiting}`,
  deferred: `${STATUS_LABEL.deferred} · 추가 확인 필요`,
  revising: `✓ 전달 · ${STATUS_LABEL.revising}`,
  closed: `✓ ${STATUS_LABEL.closed}`,
};

const dbm = (rssi: number) => `${rssi < 0 ? '−' : ''}${Math.abs(rssi)} dBm`;
const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;

/** C-02 실시간 탐지. 주소에 고사실이 없으면 미처리 사건이 있는 고사실을 연다 (D-01 "미처리 처리"에서 오는 경우) */
export function HqLivePage() {
  const [params] = useSearchParams();
  const { state } = useHq();
  const fallback = state.incidents.find(isOpen) ?? state.incidents[0];
  const room = roomOf(HQ_ROOMS.find((item) => item.roomId === params.get('room'))?.roomId ?? fallback?.roomId ?? HQ_ROOMS[0].roomId);
  const roomIncidents = state.incidents.filter((item) => item.roomId === room.roomId);
  const incident =
    roomIncidents.find((item) => item.incidentId === params.get('incident')) ?? roomIncidents.find(isOpen) ?? roomIncidents[0];

  return (
    <>
      <HqHeader title="실시간 탐지" room={room.label} />
      <main className="hq-content">
        {state.ended && <p className="hq-message hq-ended-note">교시 종료 · 전달은 끝났고, 남은 사건의 결과만 기록할 수 있어요</p>}
        <div className="hq-live">
          <PlanPanel incident={incident} />
          <div className="hq-stack">
            {incident ? (
              // 사건이 바뀌면 고르던 결과·메모를 버린다
              <IncidentCard key={incident.incidentId} incident={incident} ended={state.ended} />
            ) : (
              <section className="card">
                <EmptyState title="현재 확인할 사건이 없어요" description="이 화면은 예시 데이터로 표시됩니다." />
              </section>
            )}
            <section className="card hq-card">
              <h2>기록</h2>
              {incident && <StepList incident={incident} />}
            </section>
          </div>
        </div>
      </main>
    </>
  );
}

function PlanPanel({ incident }: { incident?: HqIncident }) {
  const [view, setView] = useState<'히트맵' | '3D' | '신호' | '기록'>('히트맵');
  return (
    <section className="card hq-card hq-plan">
      <div className="hq-card-head">
        <span className="hq-muted">평면도</span>
        <b>좌석 배치</b>
        <div className="hq-tabs">
          {(['히트맵', '3D', '신호', '기록'] as const).map((item) => (
            <button key={item} className={view === item ? 'active' : ''} onClick={() => setView(item)}>
              {item}
            </button>
          ))}
        </div>
      </div>
      {(view === '히트맵' || view === '3D') && (
        <>
          <Plan incidents={incident && isOpen(incident) ? [incident] : []} view3d={view === '3D'} />
          <p className="hq-caption">● 높음　 ● 의심　 ● 참고 · 좌석 및 센서 위치는 예시입니다</p>
        </>
      )}
      {view === '신호' && (
        <div className="hq-tab-content">
          <h2>감지된 신호</h2>
          {incident ? (
            <p>{signalName(incident)} · {dbm(incident.signal.rssi)} · {incident.seatLabel}번 좌석 주변 (예시)</p>
          ) : (
            <EmptyState title="감지된 신호가 없어요" />
          )}
        </div>
      )}
      {view === '기록' && (
        <div className="hq-tab-content">
          <h2>고사실 기록</h2>
          {incident ? <StepList incident={incident} plain /> : <EmptyState title="기록이 없어요" />}
        </div>
      )}
    </section>
  );
}

function StepList({ incident, plain = false }: { incident: HqIncident; plain?: boolean }) {
  const className = plain ? undefined : 'hq-caption';
  return (
    <>
      <p className={className}>{incident.detectedAt} · {incident.title}</p>
      {incident.steps.map((step, index) => (
        <p className={className} key={`${step.at}-${index}`}>
          {step.at} · {step.title}{step.detail && ` · ${step.detail}`}
        </p>
      ))}
    </>
  );
}

function IncidentCard({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const high = incident.kind === 'high' && isOpen(incident);
  return (
    <section className={`card hq-card hq-case${high ? ' hq-high-context' : ''}`}>
      <IncidentSummary incident={incident} />
      <DeliveryStep incident={incident} ended={ended} />
      <ResultStep incident={incident} ended={ended} />
    </section>
  );
}

function IncidentSummary({ incident }: { incident: HqIncident }) {
  return (
    <>
      <div className="hq-card-head">
        <LevelBadge level={!isOpen(incident) ? 'info' : incident.kind === 'high' ? 'high' : 'suspect'} />
        <small>사건 #{incident.kind === 'high' ? 'AI-경고' : incident.incidentId}</small>
        <small>{incident.detectedAt}</small>
      </div>
      <h1>{incident.title}</h1>
      <p className="hq-caption">{STATUS_FLOW[incident.status]}</p>
      <div className="hq-signal">
        <div><small>신호</small><b>{signalName(incident)}</b></div>
        <div><small>신호 세기</small><b>{dbm(incident.signal.rssi)}</b></div>
        <div><small>지속</small><b>{mmss(incident.signal.durationSec)}</b></div>
      </div>
      <p className="hq-caption">후보 좌석 · 추정 가능성</p>
      {incident.candidates.map((candidate) => (
        <div className="hq-candidate" key={candidate.seatLabel}>
          <b>{candidate.seatLabel}번</b>
          <span><i style={{ width: `${candidate.pct}%` }} /></span>
          <small>{candidateLevel(candidate.pct)}</small>
        </div>
      ))}
    </>
  );
}

function DeliveryStep({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const { update } = useHq();
  const [copied, setCopied] = useState(false);
  const [now, setNow] = useState(Date.now);
  const waiting = incident.status === 'waiting';
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [waiting]);
  const waitingSec = waiting && incident.deliveredAtMs ? Math.max(0, Math.floor((now - incident.deliveredAtMs) / 1000)) : 0;

  return (
    <div className="hq-case-step">
      <b>01　복도감독관에게 전달</b>
      <p>“{incident.message}”</p>
      {incident.status === 'new' ? (
        <div className="hq-buttons">
          <button
            className="btn btn-sm"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(incident.message);
                setCopied(true);
              } catch {
                setCopied(false);
              }
            }}
          >
            {copied ? '복사됨' : '문구 복사'}
          </button>
          <button className="btn btn-primary btn-sm" disabled={ended} onClick={() => update((previous) => markDelivered(previous, incident.incidentId))}>
            전달 완료
          </button>
        </div>
      ) : !incident.deliveredAt ? (
        // 교시가 끝난 뒤 전달 없이 결과만 기록한 사건
        <p className="hq-message">전달하지 않음 · 교시 종료 후 처리</p>
      ) : (
        <p className="hq-message">
          ✓ {incident.deliveredAt} 복도감독관에게 전달
          {waiting && ` · 응답 대기 ${Math.floor(waitingSec / 60)}:${String(waitingSec % 60).padStart(2, '0')}`}
          {waiting && waitingSec >= REDELIVER_AFTER_SEC && (
            <>
              {' '}<strong> · 다시 전달해 주세요</strong>{' '}
              <button className="btn btn-sm" disabled={ended} onClick={() => update((previous) => markRedelivered(previous, incident.incidentId))}>
                다시 전달
              </button>
            </>
          )}
        </p>
      )}
    </div>
  );
}

function ResultStep({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const { update } = useHq();
  const [result, setResult] = useState<IncidentResult | null>(null);
  const [memo, setMemo] = useState('');

  if (incident.status === 'closed') {
    return (
      <div className="hq-case-step">
        <b>02　감독관 확인 결과</b>
        <div className="hq-message hq-result-summary">
          <span>
            {incident.result && RESULT_LABEL[incident.result]}
            <br />
            {incident.memo || '메모 없음'}
            <br />
            {incident.closedAt} 종결
          </span>
          <button className="btn btn-sm" disabled={ended} onClick={() => update((previous) => reviseResult(previous, incident.incidentId))}>
            결과 바꾸기
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="hq-case-step">
      <b>02　감독관 확인 결과</b>
      <div className="hq-buttons">
        {(Object.keys(RESULT_LABEL) as IncidentResult[]).map((item) => (
          <button
            key={item}
            className={`btn btn-sm ${result === item ? 'btn-danger' : ''}`}
            disabled={!canRecord(incident, ended)}
            onClick={() => setResult(item)}
          >
            {RESULT_LABEL[item]}
          </button>
        ))}
      </div>
      {result && (
        <>
          <label className="hq-memo">
            확인 메모
            <textarea value={memo} onChange={(e) => setMemo(e.target.value)} placeholder="확인 결과를 기록해 주세요" />
          </label>
          <button
            className="btn btn-primary btn-sm"
            onClick={() => {
              update((previous) => recordResult(previous, incident.incidentId, result, memo));
              setResult(null);
              setMemo('');
            }}
          >
            {result === 'hold' ? '판단 보류 기록' : '결과 기록 · 종결'}
          </button>
        </>
      )}
      {incident.status === 'deferred' && (
        <p className="hq-message">
          판단 보류 · {incident.memo || '메모 없음'}
          <br />
          추가 확인 후 결과를 다시 기록해 주세요.
        </p>
      )}
      {incident.status === 'revising' && <p className="hq-message">결과 수정 중 · 감독관 확인 결과를 다시 기록해 주세요.</p>}
      {incident.status === 'new' && !ended && <p className="hq-caption">복도감독관에게 전달을 완료하면 결과를 기록할 수 있어요</p>}
      {incident.status === 'new' && ended && <p className="hq-caption">교시가 끝나 전달 없이 결과를 바로 기록해요</p>}
    </div>
  );
}
