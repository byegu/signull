import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import type { SetupStep, SetupStepKey } from '../api';
import { proctorCloud, proctorHome } from '../api/proctorHome';
import { useAuth } from '../app/authContext';
import { FloorPlan, layoutPlanProps } from '../components/FloorPlan';
import { RoomEvents, eventHits, eventSeatIds, useRoomEvents } from '../components/RoomEvents';
import { Page } from '../components/Shell';
import { PREPARATION_STEPS, REGISTRATION_STEPS, preparationCard, registrationCard, setupProgress, type HomeCard } from '../lib/setupProgress';
import { usedSensors } from '../lib/sensorUse';
import { useAsync } from '../lib/useAsync';
import { ErrorState } from '../components/ui';
import { ResetExamStartButton } from '../components/PreparationGate';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../components/Room3D').then((m) => ({ default: m.Room3D })));

/** doneLink·todoLink: 단계 줄 오른쪽 링크 문구 */
const STEP_META: Record<SetupStepKey, { no: string; title: string; path: string; doneLink: string; todoLink: string }> = {
  room: { no: '01', title: '영상 등록', path: '/setup/room', doneLink: '다시 등록', todoLink: '가져오기' },
  layout: { no: '02', title: '배치 확인', path: '/setup/layout', doneLink: '배치 편집', todoLink: '배치 확인' },
  placement: { no: '03', title: '센서 · 구역 지정', path: '/setup/placement', doneLink: '보기', todoLink: '지정하기' },
  sensors: { no: '04', title: '센서 연결', path: '/setup/sensors', doneLink: '보기', todoLink: '센서 연결' },
};

function daysUntil(date: string) {
  const target = new Date(`${date}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((target.getTime() - today.getTime()) / 86_400_000);
}

/**
 * 홈의 고사실 등록·시험 준비 카드. 머리에 단계 번호·시기, 그 아래 지금 할 일(제목 + 주요 버튼), 맨 아래 단계 목록.
 * phase: active 지금 할 묶음, done 마친 묶음(지금 할 일 줄 없이 단계 목록만), locked 등록 전 시험 준비(흐리게, 버튼 없음)
 */
function SetupCard({
  stage,
  name,
  when,
  count,
  card,
  phase,
  children,
}: {
  stage: number;
  name: string;
  when: string;
  count: string;
  card: HomeCard;
  phase: 'active' | 'done' | 'locked';
  children: ReactNode;
}) {
  // 마친 고사실 등록은 단계 줄의 링크로 들어가므로 지금 할 일 줄을 두지 않는다
  const showNext = phase === 'active' || (phase === 'done' && stage !== 1);
  return (
    <section className={`card steps-card home-card home-phase--${phase}${card.tone ? ` home-card--${card.tone}` : ''}`} aria-label={name}>
      <header className="home-steps-heading">
        <h2>
          <span className="home-stage" aria-hidden="true">{phase === 'done' ? '✓' : stage}</span>
          {name}
          <span className="home-when">{when}</span>
        </h2>
        <div className="home-card-progress">
          {card.tone === 'warn' && card.label && <span className="badge badge-orange">{card.label}</span>}
          <span className="home-count">{count}</span>
        </div>
      </header>
      {showNext && (
        <div className="home-next">
          <h3>{card.title}</h3>
          {(card.primary || card.secondary) && (
            <div className="home-next-actions">
              {card.secondary && (
                <Link className="link" to={card.secondary.path}>
                  {card.secondary.label}
                </Link>
              )}
              {card.primary && (
                <Link className="btn btn-primary" to={card.primary.path}>
                  {card.primary.label}
                </Link>
              )}
            </div>
          )}
        </div>
      )}
      {children}
    </section>
  );
}

function weekday(date: string) {
  return '일월화수목금토'[new Date(`${date}T00:00:00`).getDay()];
}

export function HomePage() {
  // 서버 계정은 서버의 배정 고사실·시험을, 목업 계정은 목업을 같은 화면으로 보여 준다
  const { data: home, error, reload } = useAsync(proctorHome);
  // 영상으로 등록한 교실은 실제 교실 점군을 3D 배경으로 쓴다
  const { data: cloud } = useAsync(proctorCloud);
  const [expanded, setExpanded] = useState(false);
  // 탐지 사건이 저장되면(실시간 알림을 받으면 바로) 후보 좌석을 빨간 책상으로 보인다
  const events = useRoomEvents(home?.room?.examRoomId != null ? String(home.room.examRoomId) : null);
  const { user } = useAuth();

  useEffect(() => {
    if (!expanded) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setExpanded(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [expanded]);

  if (error) return <Page crumbs={['감독관', '홈']}><ErrorState message={error} /></Page>;
  if (!home) return <Page crumbs={['감독관', '홈']}><p className="muted">불러오는 중…</p></Page>;

  const { exam, room, steps, layout: fullLayout, sensors, periods } = home;
  // 홈에서는 수거함을 보이지 않는다 (평면도·3D 모두). 지정은 센서·구역 지정 화면에서 한다
  const layout = fullLayout ? { ...fullLayout, zones: fullLayout.zones.filter((z) => z.zoneType !== 'collection') } : null;
  // 01·02 를 마치면 고사실 등록 완료. 03~05 시험 준비는 이어서 하거나 나중에 진행한다
  const progress = setupProgress(steps);
  const { registered } = progress;
  // 센서·구역 지정에서 등록한 센서만 센다
  const used = usedSensors(sensors, layout);
  const offline = used.filter((s) => s.status !== 'online');
  const firstVisit = !room;
  // 카드별 상태 안내·주요 버튼. 분기 우선순위는 lib/setupProgress 테스트로 확인한다
  const registration = registrationCard(steps);
  const preparation = preparationCard(steps, offline.filter((s) => !s.excluded).map((s) => s.name));
  const firstPeriod = periods.find((p) => p.periodNo === 1);
  const lastPeriod = periods[periods.length - 1];
  const dday = daysUntil(exam.examDate);
  // 후보 좌석은 위험 빨강·의심 주황 책상, 사건마다 첫 후보 좌석에 신호 표시(번호)
  const { alerts, suspects } = layout ? eventSeatIds(events.data, layout.seats) : { alerts: new Set<string>(), suspects: new Set<string>() };
  const hits = layout ? eventHits(events.data, layout.seats) : [];

  /**
   * link: 단계로 들어가는 링크. 카드의 주요 버튼(primaryPath)과 같은 곳이면 링크를 겹쳐 두지 않는다
   * status: 링크 없이 완료·진행 전만 표시 (등록 전 고사실 등록 단계. 카드 버튼으로 들어간다)
   * locked: 고사실 등록 전 시험 준비 단계. 제목만 흐리게 보인다
   * 요약은 마친 고사실 등록 단계와 확인이 필요한 단계에만 제목 옆 한 줄로 붙인다
   */
  const stepRow = (s: SetupStep, mode: 'link' | 'status' | 'locked', primaryPath?: string | null) => {
    const meta = STEP_META[s.key];
    const locked = mode === 'locked';
    const warn = s.state === 'warn' && !locked;
    const isPrimary = mode === 'link' && primaryPath === meta.path;
    const registrationDone = REGISTRATION_STEPS.includes(s.key) && s.state === 'done';
    const summary = !locked && !isPrimary && (registrationDone || warn) ? s.summary : null;
    return (
      <div className={`step-row ${locked ? 'locked' : s.state}`} key={s.key}>
        <div className="step-body">
          <b>
            <span className="home-step-number">{meta.no}</span> {meta.title}
            {warn && <span className="badge badge-red">확인 필요</span>}
            {summary && <span className="home-step-inline">{summary}</span>}
          </b>
        </div>
        {locked || isPrimary ? null : mode === 'status' ? (
          <span className={`step-status ${s.state === 'done' ? 'done' : ''}`}>{s.state === 'done' ? '완료' : '진행 전'}</span>
        ) : (
          <Link to={meta.path} className="link">
            {s.state === 'done' ? meta.doneLink : meta.todoLink}
          </Link>
        )}
      </div>
    );
  };

  const room3d =
    room && layout ? (
      <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
        <Room3D widthM={room.widthM} depthM={room.depthM} layout={layout} sensors={layout.sensors} sensorNodes={sensors} cloud={cloud} alertSeatIds={alerts} suspectSeatIds={suspects} hits={hits} />
      </Suspense>
    ) : null;

  return (
    <Page crumbs={['감독관', '감독관 홈']} className={`proctor-home ${firstVisit ? 'home-first' : ''}`}>
      <div className="home-head">
        <div>
          {/* 시험 이름은 제목 위 작은 줄로 전체 이름을, 제목은 배정 고사실(영상 등록 전에도 서버 배정 이름) */}
          <p className="home-exam-name">{exam.name}</p>
          <h1>{room?.name ?? home.assignedRoomName ?? '담당 고사실'}</h1>
          <p className="home-exam-detail">
            {/* D-day 는 시험 날짜를 다르게 말한 것이라 날짜 바로 옆 배지로 둔다. 시험 당일은 강조색 */}
            <span>
              {exam.examDate.slice(5).replace('-', '.')} ({weekday(exam.examDate)}){' '}
              <b className={`home-dday ${dday === 0 ? 'is-today' : dday < 0 ? 'is-past' : ''}`}>{dday > 0 ? `D-${dday}` : dday === 0 ? 'D-DAY' : `D+${-dday}`}</b>
              {' '}· {firstPeriod?.periodNo}~{lastPeriod?.periodNo}교시
            </span>
            <span>감독관 {home.proctorName}{room?.building?.trim() ? ` · ${room.building}` : ''}</span>
          </p>
        </div>
      </div>
      <div className="home-grid">
        <div className="home-primary">
          <SetupCard
            stage={1}
            name="고사실 등록"
            when={registered ? '완료' : '먼저 진행'}
            count={`${progress.registrationDone} / ${progress.registrationTotal}`}
            card={registration}
            phase={registered ? 'done' : 'active'}
          >
            {steps.filter((s) => REGISTRATION_STEPS.includes(s.key)).map((s) => stepRow(s, registered ? 'link' : 'status'))}
          </SetupCard>
          <SetupCard
            stage={2}
            name="시험 준비"
            when={registered ? '시험 시작 전까지' : '고사실 등록 후'}
            count={`${progress.preparationDone} / ${progress.preparationTotal}`}
            card={preparation}
            phase={!registered ? 'locked' : progress.nextPreparation ? 'active' : 'done'}
          >
            {steps.filter((s) => PREPARATION_STEPS.includes(s.key)).map((s) => stepRow(s, registered ? 'link' : 'locked', preparation.primary?.path))}
          </SetupCard>
        </div>
        <div className="home-secondary">
          {/* 등록 전에는 고사실 정보 카드를 두지 않는다. 등록 상태는 고사실 등록 카드에, 배정 정보는 머리에 있다 */}
          {!firstVisit && (
            <section className="card room-card">
              <div className="room-card-head">
                <p className="card-label" style={{ margin: 0 }}>
                  고사실 정보
                </p>
              </div>
              {room && layout ? (
                <>
                  {/* 2D 평면도 썸네일. 누르면 3D 크게 보기가 열린다 */}
                  <button type="button" className="room-view home-room-thumb" onClick={() => setExpanded(true)} aria-label={`${room.name} 3D로 크게 보기`}>
                    <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} sensorNodes={sensors} alertSeatIds={alerts.size ? alerts : undefined} suspectSeatIds={suspects} hits={hits} />
                    <span className="home-room-thumb-hint">⤢ 3D로 보기</span>
                  </button>
                  <p className="room-facts">
                    <span>
                      {room.widthM.toFixed(1)} × {room.depthM.toFixed(1)} m{layout.heightM ? ` · 높이 ${layout.heightM.toFixed(1)} m` : ''}
                    </span>
                    <span>좌석 {layout.seats.length}석</span>
                    {/* B-07a 로 뺀 센서는 미연결 경고 대신 "제외"로 보여 준다 */}
                    <span style={{ color: offline.some((s) => !s.excluded) ? 'var(--red)' : undefined }}>
                      센서 {used.length - offline.length} / {used.length}
                      {offline.some((s) => !s.excluded) ? ` (${offline.filter((s) => !s.excluded).map((s) => s.name).join('·')} 미연결)` : ''}
                      {offline.some((s) => s.excluded) ? ` (${offline.filter((s) => s.excluded).map((s) => s.name).join('·')} 제외)` : ''}
                    </span>
                  </p>
                </>
              ) : (
                <div className="room-view room-empty">
                  <b>아직 고사실이 없어요</b>
                  <span className="muted">교실 영상을 등록하면 평면도와 3D를 확인할 수 있어요.</span>
                  <Link to="/setup/room" className="btn btn-primary">
                    영상 등록하기
                  </Link>
                </div>
              )}
            </section>
          )}
          {/* 알림을 놓쳐도 다시 볼 수 있게 배정 고사실의 사건 목록을 둔다 */}
          {room && (
            <section className="card home-events">
              <RoomEvents query={events} ackAs={user?.subjectId} />
            </section>
          )}
          <section className="card home-schedule" id="home-schedule">
            <table className="home-schedule-table">
              <caption>교시 일정</caption>
              <thead>
                <tr><th scope="col">구분</th><th scope="col">과목·준비</th><th scope="col">시간</th></tr>
              </thead>
              <tbody>
                {periods.map((p) => (
                  <tr key={p.periodId}>
                    <th scope="row">{p.periodNo}교시</th>
                    <td>
                      {p.subject}
                      {p.inProgress && <> <span className="badge badge-red">진행 중</span></>}
                    </td>
                    <td>{p.endAt ? `${p.startAt} – ${p.endAt}` : p.startAt}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {/* 진행 중인 교시가 있으면 같은 시험의 준비 저장이 막힌다. 개발 서버에서 다시 준비해 볼 수 있게 되돌리기 버튼을 둔다 */}
            {periods.some((p) => p.inProgress) && <ResetExamStartButton examId={String(exam.examId)} onDone={() => void reload()} />}
          </section>
        </div>
      </div>

      {expanded && room && layout && (
        <div className="room-modal" role="dialog" aria-modal="true" aria-label={`${room.name} 크게 보기`} onClick={() => setExpanded(false)}>
          <div className="card room-modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="room-card-head">
              <p className="card-label" style={{ margin: 0 }}>
                {room.name}{' '}
                <span>
                  {room.widthM.toFixed(1)} × {room.depthM.toFixed(1)} m · 좌석 {layout.seats.length}석
                </span>
              </p>
              <div className="room-tools">
                <button type="button" className="btn btn-sm" onClick={() => setExpanded(false)} autoFocus>
                  닫기 (Esc)
                </button>
              </div>
            </div>
            {/* 크게 보기는 3D 전용. 2D 는 카드 크기로 충분하다 */}
            <div className="room-view">{room3d}</div>
          </div>
        </div>
      )}

    </Page>
  );
}
