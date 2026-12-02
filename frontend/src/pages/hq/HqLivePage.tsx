import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ClearSessionEventsButton } from '../../components/PreparationGate';
import { EmptyState, ErrorState, LevelBadge } from '../../components/ui';
import {
  RESULT_LABEL, STATUS_LABEL, candidateLevel, isOpen, locationText, nextToCheck, signalName,
  type HqIncident, type HqRoom, type RoomId,
} from './hqModel';
import { HqHeader, Plan, liveLink } from './HqPages';
import { useHqView } from './hqView';
import './live.css';

/** 전달 후 이 시간이 지나도 응답이 없으면 다시 전달하라고 알린다. 기존 정책 유지 */
const REDELIVER_AFTER_SEC = 120;
const dbm = (rssi: number) => `${rssi < 0 ? '−' : ''}${Math.abs(rssi)} dBm`;
// 한 시간이 넘으면 "257:26" 대신 "4시간 17분"으로 읽히게 한다
const mmss = (sec: number) => sec >= 3600
  ? `${Math.floor(sec / 3600)}시간 ${Math.floor((sec % 3600) / 60)}분`
  : `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
/** 위험(높음) 미처리 → 미처리 → 아무 사건 순. 대시보드 대표 사건과 같은 기준 */
const firstToCheck = (list: HqIncident[]) => list.find((item) => isOpen(item) && item.kind === 'high') ?? list.find(isOpen) ?? list[0];

/** C-02: 선택한 고사실의 위치와 사건 처리 상태를 확인한다. */
export function HqLivePage() {
  const [params] = useSearchParams();
  const view = useHqView();
  const { incidents, rooms, ended } = view;
  // 알림을 눌러 다른 시험의 고사실로 들어오면 그 시험으로 바꾼다 (주소가 바뀔 때만. 이후 직접 고른 시험은 그대로)
  const exam = params.get('exam');
  const selectExam = view.selectExam;
  useEffect(() => { if (exam) selectExam(exam); }, [exam, selectExam]);
  const fallback = firstToCheck(incidents);
  // 메뉴로 들어왔는데(고사실 지정 없음) 남은 사건도 없으면 아무 고사실이나 열지 않고 안내만 한다
  const nothingToCheck = !params.get('room') && !params.get('incident') && !incidents.some(isOpen);
  const roomId = nothingToCheck ? undefined : rooms.find((item) => item.roomId === params.get('room'))?.roomId ?? fallback?.roomId ?? rooms[0]?.roomId;
  const room = roomId ? view.room(roomId) : null;
  const roomIncidents = room ? incidents.filter((item) => item.roomId === room.roomId) : [];
  const incident = roomIncidents.find((item) => item.incidentId === params.get('incident')) ?? firstToCheck(roomIncidents);
  const next = room ? nextToCheck(incidents, incident ?? { incidentId: '', roomId: room.roomId }) : undefined;
  const openList = roomIncidents.filter(isOpen);
  const doneList = roomIncidents.filter((item) => !isOpen(item));
  // 개발 서버 시험용 "신호 다 지우기"가 지울 세션. 이 화면은 끝난 교시의 사건도 함께 보여 주므로
  // 지금 교시가 아니라 보이는 사건의 세션을 지운다(지금 교시 세션만 지우면 화면이 그대로 남는다)
  const sessionIds = [...new Set(roomIncidents.flatMap((item) => item.sessionId ?? []))];
  const incidentRow = (item: HqIncident) => (
    <Link key={item.incidentId} to={liveLink(item)} aria-current={item.incidentId === incident?.incidentId ? 'true' : undefined}>
      <LevelBadge level={item.kind} />
      <span>{STATUS_LABEL[item.status]}</span>
      <small>{item.detectedAt} · #{item.incidentId}</small>
    </Link>
  );

  return (
    <>
      <HqHeader title="실시간 탐지" room={room?.label} live />
      <main className="hq-live-page">
        <h1 className="hq-live-sr-only">{room?.label ?? '고사실'} 실시간 탐지</h1>
        {view.error && <ErrorState message={view.error} onRetry={view.refresh} />}
        {nothingToCheck && !view.loading && rooms.length > 0 ? (
          <EmptyState
            title={ended ? '교시가 끝났어요' : '지금 확인할 사건이 없어요'}
            description="새 사건이 생기면 알림이 오고 왼쪽 고사실 목록 맨 위에 표시돼요. 고사실을 고르면 배치와 지난 사건을 볼 수 있어요."
            action={<Link className="btn" to="/hq">대시보드로</Link>}
          />
        ) : !room ? (
          view.loading ? <p className="muted" role="status">고사실을 불러오는 중…</p>
            : <EmptyState title="표시할 고사실이 없어요" description="시험의 교시별 세션이나 감독관 배정을 확인해 주세요." action={<Link className="btn" to="/hq">대시보드로</Link>} />
        ) : (
          <>
            {/* 넓은 화면은 사이드바 고사실 목록을 쓰고, 사이드바 목록이 숨는 좁은 화면에서만 보인다 (live.css) */}
            <nav className="hq-live-rooms" aria-label="고사실 선택">
              {rooms.map((item) => (
                <Link key={item.roomId} to={`/hq/live?room=${encodeURIComponent(item.roomId)}`} aria-current={item.roomId === room.roomId ? 'page' : undefined}>
                  {item.label}<span>미처리 {incidents.filter((i) => i.roomId === item.roomId && isOpen(i)).length}</span>
                </Link>
              ))}
            </nav>
            {ended && <p className="hq-live-ended" role="status">교시가 끝났어요. 남은 사건은 감독관이 현장 결과를 보내면 리포트에 반영돼요.</p>}
            <div className="hq-live-grid">
              <PlanPanel key={room.roomId} roomId={room.roomId} incident={incident} />
              <div className="hq-live-stack">
                {/* 하나를 처리한 뒤 다른 고사실까지 바로 넘어간다 (새 알림·위험 먼저). 스크롤 없이 보이게 오른쪽 맨 위에 한 줄 */}
                {next && (
                  <Link className="btn hq-live-next" to={liveLink(next)}>
                    <small>{next.roomId === room.roomId ? '이 고사실' : view.room(next.roomId).label} · {STATUS_LABEL[next.status]} · #{next.incidentId}</small>
                    <span>다음 미처리 사건 →</span>
                  </Link>
                )}
                {/* 사건이 여럿이면 평면도를 밀어내지 않게 처리 카드 위에 한 줄씩. 남은 사건을 위에, 끝난 사건은 접어 둔다 */}
                {roomIncidents.length > 1 && (
                  <nav className="card hq-live-incidents" aria-label="이 고사실의 사건">
                    <h2>미처리 {openList.length}건 <span>전체 {roomIncidents.length}건</span></h2>
                    {openList.map(incidentRow)}
                    {doneList.length > 0 && (
                      <details className="hq-live-incidents-done" open={incident ? !isOpen(incident) : false}>
                        <summary>처리 끝난 사건 {doneList.length}건</summary>
                        {doneList.map(incidentRow)}
                      </details>
                    )}
                  </nav>
                )}
                {incident ? (
                  <IncidentCard key={incident.incidentId} incident={incident} ended={ended} />
                ) : <ObservationCard room={room} ended={ended} />}
                {incident && (
                  <details className="card hq-live-history" key={`history-${incident.incidentId}`}>
                    <summary>처리 기록 보기</summary>
                    <StepList incident={incident} />
                  </details>
                )}
              </div>
            </div>
            {/* 개발 서버 시험용: 이 고사실 화면에 보이는 사건을 지운다. 원본 신호와 보고서는 남는다. 화면 맨 아래 */}
            <ClearSessionEventsButton sessionIds={sessionIds} roomName={room.label} onDone={view.refresh} />
          </>
        )}
      </main>
    </>
  );
}

function ObservationCard({ room, ended }: { room: HqRoom; ended: boolean }) {
  return (
    <section className="card hq-live-observation" aria-label="고사실 상태">
      <h2>{ended ? '교시가 끝났어요' : '확인할 사건이 없어요'}</h2>
      <p className="hq-caption">담당 {room.proctorName}{room.extension ? ` · 내선 ${room.extension}` : ''}</p>
      <dl className="hq-live-facts">
        <div><dt>등록 센서</dt><dd>{room.sensorCount}개</dd></div>
      </dl>
    </section>
  );
}

function PlanPanel({ roomId, incident }: { roomId: RoomId; incident?: HqIncident }) {
  // 신호·기록은 오른쪽 사건 카드의 "추정 근거 보기"·"처리 기록 보기"에 있어 평면도는 보는 방식만 고른다
  const [view, setView] = useState<'히트맵' | '3D'>('히트맵');
  return (
    <section className="card hq-live-plan" aria-label="고사실 평면도">
      <div className="hq-live-plan-head">
        <h2>{incident?.status === 'closed' ? '사건 당시 추정 위치' : incident ? '추정 위치' : '좌석 배치'}</h2>
        <div className="hq-tabs" role="group" aria-label="평면도 보기">
          {(['히트맵', '3D'] as const).map((item) => (
            <button key={item} aria-pressed={view === item} className={view === item ? 'active' : ''} onClick={() => setView(item)}>{item}</button>
          ))}
        </div>
      </div>
      <div className="hq-live-plan-body"><Plan roomId={roomId} incidents={incident ? [incident] : []} view3d={view === '3D'} /></div>
      {incident && <p className="hq-live-plan-caption">표시는 추정 위치예요. 실제 위치는 현장에서 확인해 주세요.</p>}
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
      ) : null}
      <p className="hq-caption">후보 좌석</p>
      {incident.candidates.length ? incident.candidates.map((candidate) => (
        <div className="hq-candidate" key={candidate.seatLabel}>
          <b>{candidate.seatLabel}번</b><span><i style={{ width: `${candidate.pct}%` }} /></span><small>{candidateLevel(candidate.pct)}</small>
        </div>
      )) : <p className="hq-caption">위치를 아직 추정하지 못했어요.</p>}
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
          <p className="hq-caption">{incident.detectedAt} 감지</p>
        </>
      ) : (
        <>
          <h2 tabIndex={-1}>{incident.status === 'waiting' ? (incident.ackedAt ? '감독관이 확인했어요' : '감독관에게 전달했어요') : incident.status === 'closed' ? `현장 결과${incident.result ? ` · ${RESULT_LABEL[incident.result]}` : ' 없이 종결'}` : STATUS_LABEL[incident.status]}</h2>
          <p className="hq-caption">{locationText(incident)} · {incident.detectedAt} 감지</p>
        </>
      )}
      </div>
      {incident.status !== 'closed' && <DeliveryStep incident={incident} ended={ended} />}
      {incident.status === 'closed' ? <ClosedResult incident={incident} /> : (
        // 본부는 결과를 직접 기록하지 않는다. 감독관이 알림에서 보낸 현장 결과가 여기와 보고서에 들어간다
        <p className="hq-live-soft hq-live-record-action" role="status">
          {/* 전달 전에는 결과를 기다릴 단계가 아니라 담당자만 알린다 */}
          {(incident.status !== 'new' || ended) && <>현장 결과가 오면 여기에 표시돼요.<br /></>}
          담당 감독관 · {room.proctorName}
        </p>
      )}
      <details className="hq-live-evidence"><summary>추정 근거 보기</summary><SignalEvidence incident={incident} /></details>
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
      {/* 결과는 제목에 있으니 누가 언제 보냈는지와 메모만. 결과가 바뀌면 처리 기록에 남는다 */}
      {incident.closedAt && <p className="hq-caption">{incident.closedAt} {incident.result ? '응답' : '종결'}{incident.respondedBy ? ` · ${incident.respondedBy}` : ''}</p>}
      {incident.memo && <div className="hq-live-soft">메모 · {incident.memo}</div>}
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
        <h3>감독관에게 전달할 내용</h3>
        <p className="hq-caption">전달하면 담당 감독관 화면에 알림이 떠요. 급하면 무전·전화로도 알려 주세요.</p>
        <blockquote>{incident.message}</blockquote>
        <div className="hq-live-actions">
          <button className="btn" onClick={async () => {
            try { await navigator.clipboard.writeText(incident.message); setCopyStatus('전달 문구를 복사했어요.'); }
            catch { setCopyStatus('복사하지 못했어요. 위 문구를 직접 선택해 복사해 주세요.'); }
          }}>문구 복사</button>
          <button className="btn btn-primary" disabled={action.busy} onClick={() => void action.run(() => view.deliver(incident.incidentId))}>{action.busy ? '전달 중…' : '감독관에게 전달'}</button>
        </div>
        <p className="hq-caption" role="status">{copyStatus}</p>
        {action.error && <p className="hq-warning" role="alert">{action.error}</p>}
      </div>
    );
  }
  return (
    <div className="hq-live-delivery-status">
      <p className="hq-caption">
        {incident.deliveredAt ? `${incident.deliveredAt} 전달` : '전달하지 않고 교시가 끝났어요'}
        {incident.ackedAt ? ` · ${incident.ackedAt} 감독관 확인` : waiting ? ` · 응답 대기 ${mmss(waitingSec)}` : ''}
      </p>
      <details className="hq-live-soft"><summary>전달한 문구 보기</summary><p>{incident.message}</p></details>
      {waiting && waitingSec >= REDELIVER_AFTER_SEC && <div className="hq-live-redeliver"><p>{REDELIVER_AFTER_SEC / 60}분 넘게 응답이 없어요.</p><button className="btn" disabled={action.busy} onClick={() => void action.run(() => view.redeliver(incident.incidentId))}>다시 전달</button></div>}
      {action.error && <p className="hq-warning" role="alert">{action.error}</p>}
    </div>
  );
}
