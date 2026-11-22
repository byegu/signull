import { lazy, Suspense, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { FloorPlan, type FloorHit } from '../../components/FloorPlan';
import { EmptyState, ErrorState, LevelBadge, Modal, StatusDot } from '../../components/ui';
import { useAsync } from '../../lib/useAsync';
import { RESULT_LABEL, STATUS_LABEL, isOpen, locationText, signalSummary, type HqIncident, type RoomId } from './hqModel';
import { useHqView, type PlanRoom } from './hqView';
import { ResetExamStartButton } from '../../components/PreparationGate';
import { planMarks } from './planMarks';
import './hq.css';
import './dashboard.css';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../../components/Room3D').then((m) => ({ default: m.Room3D })));

/** 사건의 후보 좌석(번호)을 경고 표시한다. view3d 면 같은 표시를 3D 교실에 */
export function Plan({ roomId, incidents = [], compact = false, view3d = false }: { roomId: RoomId; incidents?: HqIncident[]; compact?: boolean; view3d?: boolean }) {
  const view = useHqView();
  const { data: room, error } = useAsync(() => view.loadPlan(roomId));
  if (error) return <div className="hq-plan-canvas center-msg">{error}</div>;
  if (!room) return <div className="hq-plan-canvas center-msg">고사실 불러오는 중…</div>;
  // 종결 사건도 감독관 확인 전이면 화면 제목이 "사건 발생 당시"라 그대로 빨갛게 둔다
  const { alerts, suspects, hits } = planMarks(incidents, room.layout.seats);
  if (view3d) return <Plan3D room={room} alerts={alerts} suspects={suspects} hits={hits} />;
  return (
    <div className="hq-plan-canvas">
      <FloorPlan
        widthM={room.widthM}
        depthM={room.depthM}
        seats={room.layout.seats}
        sensors={room.layout.sensors}
        walls={room.layout.walls}
        zones={room.layout.zones}
        compact={compact}
        alertSeatIds={alerts.size ? alerts : undefined}
        suspectSeatIds={suspects}
        hits={hits}
      />
    </div>
  );
}

/** 점군(약 1 MB)은 3D 를 열 때만 받는다 */
function Plan3D({ room, alerts, suspects, hits }: { room: PlanRoom; alerts: Set<string>; suspects: Set<string>; hits: FloorHit[] }) {
  const { data: cloud, loading } = useAsync(room.cloud);
  // 점군을 받기 전에 그리면 장면을 한 번 더 만들며 시점이 바뀌어 보여서, 받은 뒤(없거나 실패해도)에 그린다 (S15P31B104-206)
  if (loading) return <div className="room3d center-msg">3D 불러오는 중…</div>;
  return (
    <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
      <Room3D widthM={room.widthM} depthM={room.depthM} layout={room.layout} sensors={room.layout.sensors} alertSeatIds={alerts} suspectSeatIds={suspects} hits={hits} cloud={cloud} />
    </Suspense>
  );
}

/** 사건이 난 고사실의 실시간 탐지 화면 주소 */
export function liveLink(incident: HqIncident) {
  return `/hq/live?room=${encodeURIComponent(incident.roomId)}&incident=${encodeURIComponent(incident.incidentId)}`;
}

export function HqHeader({ title, room, dashboard = false, live = false }: { title: string; room?: string; dashboard?: boolean; live?: boolean }) {
  const view = useHqView();
  const [open, setOpen] = useState(false);
  const [ending, setEnding] = useState(false);
  const [endError, setEndError] = useState<string | null>(null);
  const [startOpen, setStartOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  const navigate = useNavigate();
  // 종료할 교시의 미처리만 센다. 앞 교시에 남은 사건은 그 교시 보고서에 이미 들어가 있다
  const pending = view.incidents.filter((incident) => isOpen(incident) && (!incident.sessionId || view.periodSessions.some((s) => s.sessionId === incident.sessionId)));
  const { activeLabel, activeTime } = view;
  // 시작하지 않은 교시는 예정 시작 전이면 끝낼 수 없다(서버도 PERIOD_NOT_STARTED로 막는다). 본부가 시작한 교시는 예정 시각과 상관없이 끝낼 수 있다
  const [now, setNow] = useState(Date.now);
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 15_000); return () => window.clearInterval(timer); }, []);
  const notStarted = !view.live && view.periodStartsAt !== null && now < view.periodStartsAt;

  const schedule = (
    <div className="hq-period">
      <b>{view.examLabel}</b>
      {view.pills.map((pill) =>
        pill.kind === 'break' ? (
          <span key={pill.key} className="hq-period-pill">{pill.label} {pill.startAt}</span>
        ) : pill.state === 'active' ? (
          <span key={pill.key} className="hq-period-pill active">● {pill.label} <small>{activeTime}</small></span>
        ) : (
          <span key={pill.key} className="hq-period-pill">{pill.state === 'done' ? `✓ ${pill.label}` : `${pill.label} ${pill.startAt}`}</span>
        ),
      )}
    </div>
  );

  const finish = async () => {
    setEnding(true);
    setEndError(null);
    try {
      await view.endPeriod();
      setOpen(false);
      navigate(view.summaryLink);
    } catch (error) {
      setEndError(error instanceof Error ? error.message : '교시를 종료하지 못했어요');
    } finally {
      setEnding(false);
    }
  };

  const begin = async () => {
    setStarting(true);
    setStartError(null);
    try {
      await view.startPeriod();
      setStartOpen(false);
    } catch (error) {
      setStartError(error instanceof Error ? error.message : '교시를 시작하지 못했어요');
    } finally {
      setStarting(false);
    }
  };

  return (
    <>
      <header className="hq-top">
        <div>
          {dashboard ? (
            <span className="hq-dashboard-crumb">본부 / 대시보드</span>
          ) : <><span className="hq-muted">본부 / {room ? `${title} / ` : ''}</span><b>{room ?? title}</b></>}
          <span className="hq-pill">{!dashboard && '● '}{view.ended ? '종료됨' : !activeLabel ? '교시 없음' : view.live ? '진행 중' : '시작 전'}</span>
        </div>
        <div className="hq-top-actions">
          {view.exams.length > 1 && (
            <label className="hq-exam-select">
              <span className="hq-live-sr-only">시험 선택</span>
              <select value={view.examId ?? ''} onChange={(event) => view.selectExam(event.target.value)}>
                {view.exams.map((exam) => <option key={exam.examId} value={exam.examId}>{exam.label}</option>)}
              </select>
            </label>
          )}
          <span>{dashboard || live ? `${activeLabel}${activeTime ? ` · ${activeTime}` : ''}` : activeTime}</span>
          {(dashboard || live) && view.pills.length > 0 && (
            <details className="hq-dashboard-schedule">
              <summary>교시 일정</summary>
              {schedule}
            </details>
          )}
          {view.startable && activeLabel && (
            <button className="btn btn-sm btn-primary" onClick={() => { setStartError(null); setStartOpen(true); }}>시험 시작</button>
          )}
          <button className="btn btn-sm" disabled={view.ended || !activeLabel || notStarted} title={notStarted ? '교시 예정 시작 전에는 종료할 수 없어요' : undefined} onClick={() => setOpen(true)}>시험 종료</button>
          {/* 개발 서버 시험용: 시험의 모든 고사실을 1교시 시작 전으로 되돌린다. 서버 연결 본부 화면은 개발 빌드에서만 켜진다 */}
          {view.resettable && view.examId && <ResetExamStartButton examId={view.examId} onDone={view.refresh} />}
        </div>
      </header>
      {!dashboard && !live && schedule}
      <Modal
        open={startOpen}
        title={`${activeLabel}을 시작할까요?`}
        onClose={() => setStartOpen(false)}
        actions={
          <>
            <button className="btn" onClick={() => setStartOpen(false)}>취소</button>
            <button className="btn btn-primary" disabled={starting} onClick={() => void begin()}>{starting ? '시작 요청 중…' : `${activeLabel} 시작`}</button>
          </>
        }
      >
        <p>모든 고사실이 진행 중으로 바뀌고 탐지를 시작해요. 지금 고사실 배치와 센서 위치로 시험 구성을 고정해요.</p>
        {startError && <p className="hq-warning" role="alert">{startError}</p>}
      </Modal>
      <Modal
        open={open}
        title={`${activeLabel}을 종료할까요?`}
        onClose={() => setOpen(false)}
        actions={
          <>
            <button className="btn" onClick={() => { setOpen(false); if (pending.length) navigate(liveLink(pending[0])); }}>미처리 건 처리</button>
            <button className="btn hq-end" disabled={ending} onClick={() => void finish()}>{ending ? '종료 요청 중…' : `${activeLabel} 종료`}</button>
          </>
        }
      >
        <p>모든 고사실의 탐지를 같은 시각으로 끝내도록 요청합니다. 종료하면 고사실마다 리포트가 바로 만들어져요. 처리하지 않은 사건은 미처리로 남고, 감독관이 나중에 현장 결과를 보내면 리포트에 반영돼요.</p>
        <div className="hq-warning">
          미처리 {pending.length}건
          {pending.map((incident) => <p key={incident.incidentId}>{incident.detectedAt} · {view.room(incident.roomId).label} · {incident.title}</p>)}
        </div>
        {endError && <p className="hq-warning" role="alert">{endError}</p>}
      </Modal>
    </>
  );
}

/** C-01: 현재 사건과 담당 고사실을 한눈에 확인한다. 목업에 없는 수신·응시 인원 값은 만들지 않는다. */
export function HqDashboardPage() {
  const view = useHqView();
  const { incidents, rooms, ended } = view;
  const pending = incidents.filter(isOpen);
  const high = ended ? undefined : pending.find((incident) => incident.kind === 'high');
  const featured = high ?? pending[0];
  const otherPending = pending.filter((incident) => incident.incidentId !== featured?.incidentId);
  const affectedRooms = new Set(pending.map((incident) => incident.roomId));

  return (
    <>
      <HqHeader title="대시보드" dashboard />
      {/* 높음 사건은 바로 아래 대표 사건 카드와 같아서 상단 배너는 따로 두지 않는다. 카드가 빨간 테두리로 경고한다 */}
      <main className="hq-dashboard-page">
        <header className="hq-dashboard-heading">
          {/* 확인할 사건·고사실 수는 바로 아래 요약 카드 한 곳에서만 말한다 */}
          <h1>고사실 현황</h1>
          {view.exams.length <= 1 && <p>{view.examLabel}</p>}
        </header>

        {view.error && <ErrorState message={view.error} onRetry={view.refresh} />}
        {view.loading && <p className="muted" role="status">본부 현황을 불러오는 중…</p>}

        <section className="card hq-dashboard-summary" aria-label="고사실 현황 요약">
          <div className="hq-dashboard-summary-copy">
            <span className={`hq-dashboard-summary-icon ${ended ? 'is-ended' : pending.length ? 'needs-attention' : ''}`} aria-hidden="true">{ended ? '—' : pending.length ? '!' : '✓'}</span>
            <div>
              <h2>{ended ? '교시가 종료됐어요' : pending.length ? `확인할 사건 ${pending.length}건 · 고사실 ${affectedRooms.size}곳` : '확인할 사건이 없어요'}</h2>
              {ended && pending.length > 0 && <p>남은 사건은 감독관이 현장 결과를 보내면 리포트에 반영돼요.</p>}
            </div>
          </div>
          <dl>
            <div><dt>전체 사건</dt><dd>{incidents.length}건</dd></div>
            <div><dt>미처리</dt><dd>{pending.length}건</dd></div>
            <div><dt>고사실</dt><dd>{rooms.length}곳</dd></div>
          </dl>
          {ended && <Link className="btn" to={view.summaryLink}>종료 요약 보기 →</Link>}
        </section>

        {featured && (
          <section className={`card hq-dashboard-featured${high ? ' is-high' : ''}`} aria-labelledby="hq-featured-title" role={high ? 'alert' : undefined}>
            <div className="hq-dashboard-featured-copy">
              <div className="hq-dashboard-featured-level">
                <LevelBadge level={featured.kind} />
                <span>{ended ? '현장 결과 대기' : STATUS_LABEL[featured.status]}</span>
              </div>
              <h2 id="hq-featured-title">{view.room(featured.roomId).label} · {locationText(featured)}</h2>
              {/* 제목이 이미 위치를 말하므로 "A1번 좌석 주변에서 …" 같은 앞부분은 빼고 무엇이 잡혔는지만 */}
              <p>{signalSummary(featured)}</p>
              <dl>
                <div><dt>담당 감독관</dt><dd>{view.room(featured.roomId).proctorName}</dd></div>
                <div><dt>감지 시각</dt><dd>{featured.detectedAt}</dd></div>
                {view.room(featured.roomId).extension && <div><dt>내선</dt><dd>{view.room(featured.roomId).extension}</dd></div>}
              </dl>
              <Link className="btn btn-primary" to={liveLink(featured)}>확인하기</Link>
            </div>
            <div className="hq-dashboard-featured-plan">
              <p>위치 미리보기</p>
              <Plan key={featured.roomId} compact roomId={featured.roomId} incidents={[featured]} />
            </div>
          </section>
        )}

        <section aria-labelledby="hq-dashboard-rooms-title">
          <h2 id="hq-dashboard-rooms-title" className="hq-dashboard-section-title">고사실별 현황</h2>
          {!rooms.length && !view.loading && <EmptyState title="표시할 고사실이 없어요" description="시험의 교시별 세션이나 감독관 배정을 확인해 주세요." />}
          <div className="hq-dashboard-rooms">
            {rooms.map((room) => {
              const roomPending = pending.filter((incident) => incident.roomId === room.roomId);
              // 종료 후에는 경고 대신 현장 결과가 남았는지만 보여준다 (대표 사건과 같은 기준)
              const roomHigh = !ended && roomPending.some((incident) => incident.kind === 'high');
              const roomStatus = roomHigh ? '경고' : !roomPending.length ? '알림 없음' : ended ? '현장 결과 대기' : '확인 필요';
              const weakSensorNo = roomPending.find((incident) => incident.weakSensorNo)?.weakSensorNo;
              return (
                <Link className={`card hq-dashboard-room ${roomHigh ? 'has-high-alert' : ''}`} key={room.roomId} to={`/hq/live?room=${encodeURIComponent(room.roomId)}`}>
                  <div className="hq-dashboard-room-head">
                    <h3><StatusDot tone={roomHigh ? 'danger' : roomPending.length ? 'warn' : 'ok'}>{room.label}</StatusDot></h3>
                    <span className={`hq-dashboard-room-badge ${roomPending.length ? 'needs-attention' : ''}`}>{roomStatus}</span>
                  </div>
                  <p>담당 {room.proctorName}{room.extension ? ` · 내선 ${room.extension}` : ''}</p>
                  <p>센서 {room.sensorCount}개{roomPending.length ? ` · 미처리 ${roomPending.length}건` : ''}</p>
                  {weakSensorNo && <p className="hq-dashboard-weak">센서 {weakSensorNo} 신호 약함 · 연결 상태 확인</p>}
                </Link>
              );
            })}
          </div>
        </section>

        {/* 고사실 현황을 먼저 보이고, 대표 사건 외 미처리는 그 아래에. 같은 문구가 겹쳐도 구분되게 시각·번호를 붙인다 */}
        {otherPending.length > 0 && (
          <section className="card hq-dashboard-other" aria-label="추가 확인할 사건">
            <h2>추가 확인할 사건 <span>{otherPending.length}건</span></h2>
            {otherPending.map((incident) => (
              <Link key={incident.incidentId} className="hq-incident-link" to={liveLink(incident)}>
                <LevelBadge level={incident.kind} />
                <span>{view.room(incident.roomId).label} · {incident.title}<small>{incident.detectedAt} 감지 · 사건 #{incident.incidentId} · {ended ? '현장 결과 대기' : STATUS_LABEL[incident.status]}</small></span>
                <span>확인 →</span>
              </Link>
            ))}
          </section>
        )}

        <details className="hq-dashboard-history">
          <summary>전체 사건 · {incidents.length}건</summary>
          {incidents.length ? incidents.map((incident) => (
            <Link className="hq-dashboard-log" key={incident.incidentId} to={liveLink(incident)}>
              <span>{incident.detectedAt} · {incident.status === 'closed' ? '현장 결과 받음' : incident.kind === 'high' ? '높음' : incident.kind === 'info' ? '참고' : '의심'}</span>
              <b>{view.room(incident.roomId).label} · {incident.title}</b>
              {incident.result && <span>{RESULT_LABEL[incident.result]}</span>}
            </Link>
          )) : <EmptyState title="아직 사건이 없어요" />}
        </details>
      </main>
    </>
  );
}
