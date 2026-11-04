import { lazy, Suspense, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type SetupStepKey } from '../api';
import { FloorPlan, layoutPlanProps } from '../components/FloorPlan';
import { Page } from '../components/Shell';
import { shortExamName } from '../lib/reports';
import { useAsync } from '../lib/useAsync';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../components/Room3D').then((m) => ({ default: m.Room3D })));

/** action: "다음에 할 일" 제목, intro: 첫 진입 때 단계 설명 */
const STEP_META: Record<SetupStepKey, { no: string; title: string; path: string; doneLink: string; todoLink: string; action: string; intro: string }> = {
  room: { no: '01', title: '영상 등록', path: '/setup/room', doneLink: '다시 보기', todoLink: '가져오기', action: '교실 영상을 등록해 주세요', intro: '교실 영상을 등록해 구조를 불러와요' },
  layout: { no: '02', title: '배치 확인', path: '/setup/layout', doneLink: '배치 편집', todoLink: '배치 확인', action: '좌석 배치를 확인해 주세요', intro: '좌석과 출입문을 확인해요' },
  sensors: { no: '03', title: '센서 연결', path: '/setup/sensors', doneLink: '보기', todoLink: '센서 연결', action: '센서를 연결해 주세요', intro: '센서가 응답하는지 확인해요' },
  placement: { no: '04', title: '센서 · 구역 지정', path: '/setup/placement', doneLink: '보기', todoLink: '지정하기', action: '센서와 구역 위치를 지정해 주세요', intro: '센서와 수거함 위치를 지정해요' },
  baseline: { no: '05', title: '기준선 측정', path: '/setup/baseline', doneLink: '결과 보기', todoLink: '시험 당일 진행', action: '기준선을 측정해 주세요', intro: '시험 전 신호를 확인해요' },
};

function daysUntil(date: string) {
  const target = new Date(`${date}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((target.getTime() - today.getTime()) / 86_400_000);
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
  const doneCount = steps.filter((s) => s.state === 'done').length;
  // 시험 당일 단계(기준선)를 뺀 4단계가 끝나면 "시험 전 점검 완료"
  const preDone = steps.filter((s) => s.key !== 'baseline').every((s) => s.state === 'done');
  const next = steps.find((s) => s.state !== 'done' && s.key !== 'baseline');
  const warn = steps.find((s) => s.state === 'warn');
  const offline = sensors.filter((s) => s.status !== 'online');
  const firstVisit = !room;
  const allDone = doneCount === steps.length;
  const actionStep = warn ?? next ?? steps.find((s) => s.state !== 'done');
  const firstPeriod = periods.find((p) => p.periodNo === 1);
  const lastPeriod = periods[periods.length - 1];
  const dday = daysUntil(exam.examDate);

  let nextAction = {
    title: '시험 전 준비를 시작해요',
    description: '아래 순서대로 고사실을 준비해 주세요.',
    label: '준비 시작하기',
    path: '/setup/room',
  };
  if (!firstVisit) {
    if (allDone) {
      nextAction = { title: '시험 전 준비를 마쳤어요', description: '완료한 단계도 다시 확인하거나 수정할 수 있어요.', label: '기준선 결과 보기', path: '/setup/baseline' };
    } else if (warn) {
      nextAction = {
        title: warn.key === 'sensors' ? `센서 ${offline.filter((sensor) => !sensor.excluded).map((sensor) => sensor.name).join('·')}가 응답하지 않아요` : STEP_META[warn.key].action,
        description: warn.key === 'sensors' ? '센서 전원을 확인한 뒤 다시 연결해 주세요.' : warn.summary,
        label: warn.key === 'sensors' ? '센서 상태 확인' : '이어서 하기',
        path: STEP_META[warn.key].path,
      };
    } else if (preDone) {
      nextAction = { title: '사전 점검을 마쳤어요', description: '기준선은 시험 당일 측정해 주세요.', label: '기준선 측정', path: '/setup/baseline' };
    } else if (actionStep) {
      nextAction = { title: STEP_META[actionStep.key].action, description: actionStep.summary, label: '이어서 하기', path: STEP_META[actionStep.key].path };
    }
  }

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
          <p className="home-subtitle">{shortExamName(exam.name)} · 시험 전 준비 {doneCount} / {steps.length}</p>
          <p className="muted home-exam-detail" style={{ margin: 0 }}>
            {exam.name} · {exam.examDate.slice(5).replace('-', '.')} ({weekday(exam.examDate)}) {firstPeriod?.periodNo}~{lastPeriod?.periodNo}교시 · 감독관 {home.proctorName}
            {room ? ` · ${room.building}` : ''}
          </p>
        </div>
        <div className="dday">
          <b>{dday > 0 ? `D-${dday}` : dday === 0 ? 'D-DAY' : `D+${-dday}`}</b>
          <span>
            시험 전 준비 {doneCount} / {steps.length}
          </span>
        </div>
      </div>
      <div className="home-grid">
        <div className="home-primary">
          <section className={`home-next card ${firstVisit ? 'welcome' : ''}`} aria-label="다음에 할 일">
            <div>
              {!firstVisit && <p className="home-next-label">{warn ? '지금 확인할 일' : preDone ? '점검 완료' : '다음에 할 일'}</p>}
              <h2>{nextAction.title}</h2>
              <p>{nextAction.description}</p>
            </div>
            <div className="home-next-actions">
              <Link className="btn btn-primary" to={nextAction.path}>{nextAction.label}</Link>
              {allDone && <Link className="link" to="/setup/detect-test">탐지 시험 해보기</Link>}
            </div>
          </section>
          <section className="card steps-card">
            <p className="card-label home-steps-heading">
              준비 단계{' '}
              <span>
                {doneCount} / {steps.length}
              </span>
            </p>
            {steps.map((s) => {
              const meta = STEP_META[s.key];
              return (
                <div className={`step-row ${s.state}`} key={s.key}>
                  <div className="step-body">
                    <b>
                      {meta.no} {meta.title}
                      {s.state === 'warn' && <span className="badge badge-red">확인 필요</span>}
                      {s.key === 'baseline' && s.state !== 'done' && <span className="badge badge-gray">시험 당일</span>}
                    </b>
                    <span className={s.state === 'warn' ? 'warn' : ''}>{firstVisit ? meta.intro : s.summary}</span>
                  </div>
                  <Link to={meta.path} className="link">
                    {firstVisit ? '시작 전' : s.state === 'done' ? meta.doneLink : meta.todoLink}
                  </Link>
                </div>
              );
            })}
          </section>
          {/* 첫 진입은 위 카드가 순서를 안내하므로 덧붙이지 않는다 */}
          {!firstVisit && <p className="home-step-note">완료한 단계도 다시 확인하거나 수정할 수 있어요.</p>}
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
                        <button key={v} type="button" className={roomView === v ? 'on' : ''} onClick={() => setRoomView(v)}>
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
                      센서 {sensors.length - offline.length} / {sensors.length}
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
            <p className="card-label">
              교시 일정
            </p>
            {periods.map((p) => (
              <div key={p.periodId} className={`schedule-row ${p.periodNo === 0 ? 'base' : ''}`}>
                <span>{p.periodNo === 0 ? '시험 전' : `${p.periodNo}교시`}</span>
                <span>{p.subject}</span>
                <span>{p.endAt ? `${p.startAt} – ${p.endAt}` : p.startAt}</span>
              </div>
            ))}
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
