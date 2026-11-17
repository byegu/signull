import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { EmptyState, ErrorState, LevelBadge } from '../../components/ui';
import {
  RESULT_LABEL, STATUS_LABEL, candidateLevel, isOpen, locationText, signalName,
  type HqIncident, type HqRoom, type RoomId,
} from './hqModel';
import { HqHeader, Plan, liveLink } from './HqPages';
import { useHqView } from './hqView';
import './live.css';

/** 전달 후 이 시간이 지나도 응답이 없으면 다시 전달하라고 알린다. 기존 정책 유지 */
const REDELIVER_AFTER_SEC = 120;
const dbm = (rssi: number) => `${rssi < 0 ? '−' : ''}${Math.abs(rssi)} dBm`;
const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;

/** C-02: 선택한 고사실의 위치와 사건 처리 상태를 확인한다. */
export function HqLivePage() {
  const [params] = useSearchParams();
  const view = useHqView();
  const { incidents, rooms, ended } = view;
  // 알림을 눌러 다른 시험의 고사실로 들어오면 그 시험으로 바꾼다 (주소가 바뀔 때만. 이후 직접 고른 시험은 그대로)
  const exam = params.get('exam');
  const selectExam = view.selectExam;
  useEffect(() => { if (exam) selectExam(exam); }, [exam, selectExam]);
  const fallback = incidents.find(isOpen) ?? incidents[0];
  const roomId = rooms.find((item) => item.roomId === params.get('room'))?.roomId ?? fallback?.roomId ?? rooms[0]?.roomId;
  const room = roomId ? view.room(roomId) : null;
  const roomIncidents = room ? incidents.filter((item) => item.roomId === room.roomId) : [];
  const incident = roomIncidents.find((item) => item.incidentId === params.get('incident')) ?? roomIncidents.find(isOpen) ?? roomIncidents[0];

  return (
    <>
      <HqHeader title="실시간 탐지" room={room?.label} live />
      <main className="hq-live-page">
        <h1 className="hq-live-sr-only">{room?.label ?? '고사실'} 실시간 탐지</h1>
        {view.error && <ErrorState message={view.error} onRetry={view.refresh} />}
        {!room ? (
          view.loading ? <p className="muted" role="status">고사실을 불러오는 중…</p>
            : <EmptyState title="표시할 고사실이 없어요" description="시험의 교시별 세션이나 감독관 배정을 확인해 주세요." action={<Link className="btn" to="/hq">대시보드로</Link>} />
        ) : (
          <>
            <nav className="hq-live-rooms" aria-label="고사실 선택">
              {rooms.map((item) => (
                <Link key={item.roomId} to={`/hq/live?room=${encodeURIComponent(item.roomId)}`} aria-current={item.roomId === room.roomId ? 'page' : undefined}>
                  {item.label}<span>미처리 {incidents.filter((i) => i.roomId === item.roomId && isOpen(i)).length}</span>
                </Link>
              ))}
            </nav>
            {ended && <p className="hq-live-ended" role="status">교시 종료 · 남은 사건은 감독관이 현장 결과를 보내면 종료 보고서에 반영돼요.</p>}
            {roomIncidents.length > 1 && (
              <details className="card hq-live-incidents" open>
                <summary>사건 목록 · {roomIncidents.length}건</summary>
                <div>
                  {roomIncidents.map((item) => (
                    <Link key={item.incidentId} to={liveLink(item)} aria-current={item.incidentId === incident?.incidentId ? 'true' : undefined}>
                      <span><LevelBadge level={item.kind} /> {STATUS_LABEL[item.status]}</span>
                      <b>{locationText(item)}</b>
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
                  <IncidentCard key={incident.incidentId} incident={incident} ended={ended} />
                ) : <ObservationCard room={room} ended={ended} />}
                <details className="card hq-live-history" key={`history-${incident?.incidentId ?? room.roomId}`}>
                  <summary>최근 기록 보기</summary>
                  {incident ? <StepList incident={incident} /> : <p>아직 기록된 사건이 없어요.</p>}
                </details>
              </div>
            </div>
          </>
        )}
      </main>
    </>
  );
}

function ObservationCard({ room, ended }: { room: HqRoom; ended: boolean }) {
  return (
    <section className="card hq-live-observation" aria-label="고사실 상태">
      <h2>{ended ? '교시 종료' : '신호 확인'}</h2>
      <p className="hq-caption">담당 {room.proctorName}{room.extension ? ` · 내선 ${room.extension}` : ''}</p>
      <div className="hq-live-soft"><b>현재 확인할 사건이 없어요</b></div>
      <dl className="hq-live-facts">
        <div><dt>등록 센서</dt><dd>{room.sensorCount}개</dd></div>
        <div><dt>연결·수신 상태</dt><dd>수신 상태 연동 전</dd></div>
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
      <p className="hq-live-plan-caption">색상은 {incident?.status === 'closed' ? '사건 발생 당시의' : '신호가 감지된'} 추정 위치예요. 실제 위치는 현장에서 확인해 주세요.</p>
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
  const { signal } = incident;
  return (
    <>
      {signal ? (
        <dl className="hq-live-facts">
          <div><dt>신호</dt><dd>{signalName(incident)}</dd></div>
          <div><dt>신호 세기</dt><dd>{dbm(signal.rssi)}</dd></div>
          <div><dt>지속</dt><dd>{mmss(signal.durationSec)}</dd></div>
        </dl>
      ) : <p className="hq-caption">신호 세기·지속 시간은 아직 서버에 기록되지 않아요.</p>}
      <p className="hq-caption">후보 좌석 · 추정 가능성</p>
      {incident.candidates.length ? incident.candidates.map((candidate) => (
        <div className="hq-candidate" key={candidate.seatLabel}>
          <b>{candidate.seatLabel}번</b><span><i style={{ width: `${candidate.pct}%` }} /></span><small>{candidateLevel(candidate.pct)}</small>
        </div>
      )) : <p className="hq-caption">위치 후보가 아직 산출되지 않았어요.</p>}
    </>
  );
}

function IncidentCard({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const view = useHqView();
  const room = view.room(incident.roomId);
  const high = !ended && incident.kind === 'high' && isOpen(incident);

  return (
    <section className={`card hq-live-case${high ? ' hq-live-high' : ''}`} aria-label="사건 처리">
      <div className="hq-live-sr-only" role="status">{room.label} 사건 #{incident.incidentId} · {STATUS_LABEL[incident.status]}</div>
      {/* 머리 배경: 위험이면 연한 빨강, 위치를 추정하지 못했으면 연한 노랑 (S15P31B104-224) */}
      <div className={`hq-live-case-head${incident.kind === 'high' ? ' danger' : !incident.seatLabel ? ' unknown' : ''}`}>
      <div className="hq-live-case-meta"><LevelBadge level={incident.kind} /><span>사건 #{incident.incidentId}</span></div>
      {incident.status === 'new' ? (
        <>
          <h2 className="hq-live-location">{locationText(incident)}<br />{incident.alertLabel ?? '등록되지 않은 무선 신호'}</h2>
          <p className="hq-caption">{incident.detectedAt} 감지 · {room.label}</p>
          <p className="hq-caption">위치는 추정이며 현장 확인이 필요해요.</p>
        </>
      ) : (
        <>
          <h2 tabIndex={-1}>{incident.status === 'waiting' ? (incident.ackedAt ? '감독관이 확인했어요' : '현장 담당자에게 전달했어요') : incident.status === 'closed' ? `현장 결과${incident.result ? ` · ${RESULT_LABEL[incident.result]}` : ' · 종결'}` : STATUS_LABEL[incident.status]}</h2>
          <p className="hq-caption">{room.label} · {locationText(incident)}</p>
        </>
      )}
      </div>
      {incident.status !== 'closed' && <DeliveryStep incident={incident} ended={ended} />}
      {incident.status === 'closed' ? <ClosedResult incident={incident} /> : (
        // 본부는 결과를 직접 기록하지 않는다. 감독관이 알림에서 보낸 현장 결과가 여기와 보고서에 들어간다
        <p className="hq-live-soft hq-live-record-action" role="status">
          {ended ? '교시가 끝났어요. 감독관이 현장 결과를 보내면 이 사건과 종료 보고서에 반영돼요.' : '감독관이 현장 결과를 보내면 여기에 표시되고 알림이 와요.'}
          <br />담당 감독관 · {room.proctorName}
        </p>
      )}
      <details className="hq-live-evidence"><summary>신호와 위치 추정 근거 보기</summary><SignalEvidence incident={incident} /></details>
    </section>
  );
}

/** 버튼 동작의 서버 실패를 그 자리에서 보여 준다 */
function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try { await work(); return true; }
    catch (e) { setError(e instanceof Error ? e.message : '처리하지 못했어요'); return false; }
    finally { setBusy(false); }
  };
  return { busy, error, run };
}

/** 감독관이 보낸 현장 결과. 본부는 읽기만 하고, 결과를 바꾸려면 감독관이 다시 보낸다 */
function ClosedResult({ incident }: { incident: HqIncident }) {
  return (
    <>
      {incident.closedAt && <p className="hq-caption">{incident.closedAt} {incident.result ? '응답' : '종결'}{incident.respondedBy ? ` · ${incident.respondedBy}` : ''}</p>}
      <div className="hq-live-soft">감독관 확인 결과 · {incident.result ? RESULT_LABEL[incident.result] : '기록 없음'}</div>
      <div className="hq-live-soft">메모 · {incident.memo || '메모 없음'}</div>
      <p className="hq-caption">결과는 감독관이 다시 보내면 바뀌고, 처리 기록에 모두 남아요.</p>
    </>
  );
}

function DeliveryStep({ incident, ended }: { incident: HqIncident; ended: boolean }) {
  const view = useHqView();
  const action = useAction();
  const [copyStatus, setCopyStatus] = useState('');
  const [now, setNow] = useState(Date.now);
  // 감독관이 확인했으면 응답을 기다리는 것이 아니므로 시계와 재전달을 멈춘다
  const waiting = incident.status === 'waiting' && !ended && !incident.ackedAt;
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
        <p className="hq-caption">전달을 기록하면 담당 감독관 화면의 알림(종 모양)에 바로 떠요. 무전·전화로도 알려 주세요.</p>
        <blockquote>{incident.message}</blockquote>
        <div className="hq-live-actions">
          <button className="btn" onClick={async () => {
            try { await navigator.clipboard.writeText(incident.message); setCopyStatus('전달 문구를 복사했어요.'); }
            catch { setCopyStatus('복사하지 못했어요. 위 문구를 직접 선택해 복사해 주세요.'); }
          }}>전달 문구 복사</button>
          <button className="btn btn-primary" disabled={action.busy} onClick={() => void action.run(() => view.deliver(incident.incidentId))}>{action.busy ? '기록 중…' : '전달 기록하기'}</button>
        </div>
        <p className="hq-caption" role="status">{copyStatus}</p>
        {action.error && <p className="hq-warning" role="alert">{action.error}</p>}
      </div>
    );
  }
  return (
    <div className="hq-live-delivery-status">
      <p className="hq-caption">
        {incident.deliveredAt ? `${incident.deliveredAt} 전달` : '전달하지 않음 · 교시 종료 후 처리'}
        {incident.ackedAt ? ` · ${incident.ackedAt} 감독관 확인 · 현장 결과 대기` : waiting ? ` · 응답 대기 ${mmss(waitingSec)}` : ''}
      </p>
      <details className="hq-live-soft"><summary>전달 내용 다시 보기</summary><p>{incident.message}</p></details>
      {waiting && waitingSec >= REDELIVER_AFTER_SEC && <div className="hq-live-redeliver"><p>현장 응답이 없으면 다시 전달해 주세요.</p><button className="btn" disabled={action.busy} onClick={() => void action.run(() => view.redeliver(incident.incidentId))}>다시 전달</button></div>}
      {action.error && <p className="hq-warning" role="alert">{action.error}</p>}
    </div>
  );
}
