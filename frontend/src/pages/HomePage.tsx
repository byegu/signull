import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { api, type SetupStep, type SetupStepKey } from '../api';
import { FloorPlan, layoutPlanProps } from '../components/FloorPlan';
import { Page } from '../components/Shell';
import { shortExamName } from '../lib/reports';
import { PREPARATION_STEPS, REGISTRATION_STEPS, preparationCard, registrationCard, setupProgress, type HomeCard } from '../lib/setupProgress';
import { usedSensors } from '../lib/sensorUse';
import { useAsync } from '../lib/useAsync';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../components/Room3D').then((m) => ({ default: m.Room3D })));

/** intro: 첫 진입 때 단계 설명 */
const STEP_META: Record<SetupStepKey, { no: string; title: string; path: string; doneLink: string; todoLink: string; intro: string }> = {
  room: { no: '01', title: '영상 등록', path: '/setup/room', doneLink: '다시 보기', todoLink: '가져오기', intro: '교실 영상을 등록해 구조를 불러와요' },
  layout: { no: '02', title: '배치 확인', path: '/setup/layout', doneLink: '배치 편집', todoLink: '배치 확인', intro: '좌석과 출입문을 확인해요' },
  sensors: { no: '03', title: '센서 연결', path: '/setup/sensors', doneLink: '보기', todoLink: '센서 연결', intro: '센서가 응답하는지 확인해요' },
  placement: { no: '04', title: '센서 · 구역 지정', path: '/setup/placement', doneLink: '보기', todoLink: '지정하기', intro: '센서와 수거함 위치를 지정해요' },
  baseline: { no: '05', title: '기준선 측정', path: '/setup/baseline', doneLink: '결과 보기', todoLink: '시험 당일 진행', intro: '시험 전 신호를 확인해요' },
};

function daysUntil(date: string) {
  const target = new Date(`${date}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((target.getTime() - today.getTime()) / 86_400_000);
}

/** 홈의 고사실 등록·시험 준비 카드. 머리에 지금 상태와 그 카드의 주요 버튼, 아래에 단계 목록 */
function SetupCard({ name, count, card, note, children }: { name: string; count: string; card: HomeCard; note?: string | null; children: ReactNode }) {
  return (
    <section className={`card steps-card home-card${card.tone ? ` home-card--${card.tone}` : ''}`} aria-label={name}>
      <header className="home-steps-heading">
        <h2>{name}</h2>
        <div className="home-card-progress">
          {card.tone === 'done' && card.label && <span className="badge badge-green">{card.label}</span>}
          {card.tone === 'warn' && card.label && <span className="badge badge-orange">{card.label}</span>}
          <span className="home-count">{count}</span>
        </div>
      </header>
      <div className="home-next">
        <div>
          <h3>{card.title}</h3>
          <p>{card.description}</p>
        </div>
        {(card.primary || card.secondary) && (
          <div className="home-next-actions">
            {card.primary && (
              <Link className="btn btn-primary" to={card.primary.path}>
                {card.primary.label}
              </Link>
            )}
            {card.secondary && (
              <Link className="link" to={card.secondary.path}>
                {card.secondary.label}
              </Link>
            )}
          </div>
        )}
      </div>
      {children}
      {note && <p className="home-step-note">{note}</p>}
    </section>
  );
}

function weekday(date: string) {
  return '일월화수목금토'[new Date(`${date}T00:00:00`).getDay()];
}

export function HomePage() {
  const { data: home, error } = useAsync(() => api.getHome());
  // 영상으로 등록한 교실은 실제 교실 점군을 3D 배경으로 쓴다
  const { data: cloud } = useAsync(() => api.getRoomCloud());
  const [roomView, setRoomView] = useState<'2d' | '3d'>('2d');
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    if (!expanded) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setExpanded(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [expanded]);

  if (error) return <Page crumbs={['감독관', '홈']}><p className="error-text">{error}</p></Page>;
  if (!home) return <Page crumbs={['감독관', '홈']}><p className="muted">불러오는 중…</p></Page>;

  const { exam, room, steps, layout, sensors, periods } = home;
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
  const preparationLater = registered && progress.nextPreparation !== null;
  const firstPeriod = periods.find((p) => p.periodNo === 1);
  const lastPeriod = periods[periods.length - 1];
  const dday = daysUntil(exam.examDate);

  /**
   * link: 단계로 들어가는 링크 (시험 준비 단계)
   * status: 링크 없이 완료·진행 전만 표시. 고사실 등록 단계는 카드 머리 버튼으로 들어가므로 링크를 겹쳐 두지 않는다
   * locked: 고사실 등록 전 시험 준비 단계. 링크·경고 강조 없이 "고사실 등록 후 진행"만 보인다
   */
  const stepRow = (s: SetupStep, mode: 'link' | 'status' | 'locked' = 'link') => {
    const meta = STEP_META[s.key];
    const locked = mode === 'locked';
    const warn = s.state === 'warn' && !locked;
    // 완료된 고사실 등록 단계는 요약을 제목 옆 한 줄로 붙여 높이를 아끼고 내용은 그대로 보인다
    const inlineSummary = mode === 'status' && s.state === 'done' && !firstVisit;
    return (
      <div className={`step-row ${locked ? 'locked' : s.state}`} key={s.key}>
        <div className="step-body">
          <b>
            <span className="home-step-number">{meta.no}</span> {meta.title}
            {warn && <span className="badge badge-red">확인 필요</span>}
            {s.key === 'baseline' && s.state !== 'done' && <span className="badge badge-gray">시험 당일</span>}
            {inlineSummary && s.summary && <span className="home-step-inline">{s.summary}</span>}
          </b>
          {!inlineSummary && <span className={warn ? 'warn' : ''}>{firstVisit || locked ? meta.intro : s.summary}</span>}
        </div>
        {locked ? (
          <span className="step-status">고사실 등록 후 진행</span>
        ) : mode === 'status' ? (
          <span className={`step-status ${s.state === 'done' ? 'done' : ''}`}>{s.state === 'done' ? '완료' : '진행 전'}</span>
        ) : (
          <Link to={meta.path} className="link">
            {firstVisit ? '시작 전' : s.state === 'done' ? meta.doneLink : meta.todoLink}
          </Link>
        )}
      </div>
    );
  };

  const room3d =
    room && layout ? (
      <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
        <Room3D widthM={room.widthM} depthM={room.depthM} layout={layout} sensors={layout.sensors} sensorNodes={sensors} cloud={cloud} />
      </Suspense>
    ) : null;

  return (
    <Page crumbs={['감독관', '감독관 홈']} className={`proctor-home ${firstVisit ? 'home-first' : ''}`}>
      <div className="home-head">
        <div>
          <h1>{room?.name ?? '담당 고사실'}</h1>
          <p className="home-exam-detail">
            <span>{shortExamName(exam.name)}</span>
            <span>{exam.examDate.slice(5).replace('-', '.')} ({weekday(exam.examDate)}) · {firstPeriod?.periodNo}~{lastPeriod?.periodNo}교시</span>
            <span>감독관 {home.proctorName}{room ? ` · ${room.building}` : ''}</span>
          </p>
        </div>
        <div className="dday">
          <b>{dday > 0 ? `D-${dday}` : dday === 0 ? 'D-DAY' : `D+${-dday}`}</b>
        </div>
      </div>
      <div className="home-grid">
        <div className="home-primary">
          <SetupCard name="고사실 등록" count={`${progress.registrationDone} / ${progress.registrationTotal}`} card={registration}>
            {steps.filter((s) => REGISTRATION_STEPS.includes(s.key)).map((s) => stepRow(s, 'status'))}
          </SetupCard>
          <SetupCard
            name="시험 준비"
            count={`${progress.preparationDone} / ${progress.preparationTotal}`}
            card={preparation}
            note={preparationLater ? '나중에 진행하더라도 시험을 시작하려면 시험 준비를 모두 마쳐야 해요.' : null}
          >
            {steps.filter((s) => PREPARATION_STEPS.includes(s.key)).map((s) => stepRow(s, registered ? 'link' : 'locked'))}
          </SetupCard>
        </div>
        <div className="home-secondary">
          {firstVisit ? (
            <section className="card assigned-room">
              <h2>담당 고사실</h2>
              <b>고사실 등록 전</b>
              <p>정보가 다르면 운영팀에 문의해 주세요.</p>
              <a className="link" href="#home-schedule">
                시험 일정 보기
              </a>
            </section>
          ) : (
            <section className="card room-card">
              <div className="room-card-head">
                <p className="card-label" style={{ margin: 0 }}>
                  고사실 정보
                </p>
                {room && layout && (
                  <div className="room-tools">
                    <span className="seg seg-sm" role="group" aria-label="평면도 보기">
                      {(['2d', '3d'] as const).map((v) => (
                        <button key={v} type="button" aria-pressed={roomView === v} className={roomView === v ? 'on' : ''} onClick={() => setRoomView(v)}>
                          {v.toUpperCase()}
                        </button>
                      ))}
                    </span>
                    <button type="button" className="btn btn-sm" onClick={() => setExpanded(true)}>
                      ⤢ 3D 크게 보기
                    </button>
                  </div>
                )}
              </div>
              {room && layout ? (
                <>
                  <div className="room-view">
                    {roomView === '3d' ? (
                      room3d
                    ) : (
                      <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} sensorNodes={sensors} />
                    )}
                  </div>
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
                    <span>수거함 {layout.zones.some((z) => z.zoneType === 'collection') ? (steps[3].state === 'done' ? '지정됨' : '기본 위치') : '-'}</span>
                    <Link to="/setup" className="link room-edit-link">
                      고사실에서 수정 →
                    </Link>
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
          <section className="card home-schedule" id="home-schedule">
            <table className="home-schedule-table">
              <caption>교시 일정</caption>
              <thead>
                <tr><th scope="col">구분</th><th scope="col">과목·준비</th><th scope="col">시간</th></tr>
              </thead>
              <tbody>
                {periods.map((p) => (
                  <tr key={p.periodId} className={p.periodNo === 0 ? 'base' : undefined}>
                    <th scope="row">{p.periodNo === 0 ? '시험 전' : `${p.periodNo}교시`}</th>
                    <td>{p.subject}</td>
                    <td>{p.endAt ? `${p.startAt} – ${p.endAt}` : p.startAt}</td>
                  </tr>
                ))}
              </tbody>
            </table>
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
