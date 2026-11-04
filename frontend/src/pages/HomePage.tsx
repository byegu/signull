import { lazy, Suspense, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type SetupStep, type SetupStepKey } from '../api';
import { FloorPlan, layoutPlanProps } from '../components/FloorPlan';
import { Page } from '../components/Shell';
import { useAsync } from '../lib/useAsync';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../components/Room3D').then((m) => ({ default: m.Room3D })));

const STEP_META: Record<SetupStepKey, { no: string; title: string; path: string; doneLink: string; todoLink: string }> = {
  room: { no: '01', title: '고사실 스캔', path: '/setup/room', doneLink: '다시 스캔', todoLink: '가져오기' },
  layout: { no: '02', title: '배치 확인', path: '/setup/layout', doneLink: '배치 편집', todoLink: '배치 확인' },
  sensors: { no: '03', title: '센서 연결', path: '/setup/sensors', doneLink: '보기', todoLink: '센서 연결' },
  placement: { no: '04', title: '센서 · 구역 지정', path: '/setup/placement', doneLink: '보기', todoLink: '지정하기' },
  baseline: { no: '05', title: '기준선 측정', path: '/setup/baseline', doneLink: '결과 보기', todoLink: '시험 당일 진행' },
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

function StepIcon({ step, index }: { step: SetupStep; index: number }) {
  if (step.state === 'done')
    return (
      <span className="step-icon done" aria-label="완료">
        <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="#fff" strokeWidth="2">
          <path d="M2.5 6.2 5 8.5l4.5-5" />
        </svg>
      </span>
    );
  if (step.state === 'warn')
    return (
      <span className="step-icon warn" aria-label="확인 필요">
        !
      </span>
    );
  return <span className="step-icon todo">{index + 1}</span>;
}

export function HomePage() {
  const navigate = useNavigate();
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
  const firstPeriod = periods.find((p) => p.periodNo === 1);
  const lastPeriod = periods[periods.length - 1];
  const dday = daysUntil(exam.examDate);

  const room3d =
    room && layout ? (
      <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
        <Room3D widthM={room.widthM} depthM={room.depthM} layout={layout} sensors={layout.sensors} sensorNodes={sensors} cloud={cloud} />
      </Suspense>
    ) : null;

  return (
    <Page crumbs={['감독관', '홈']}>
      <div className="home-head">
        <div>
          <p className="eyebrow">배정 고사실 · 운영팀 지정</p>
          <h1>{room?.name ?? '고사실 미등록'}</h1>
          <p className="muted" style={{ margin: 0 }}>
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
      <div className="progress" style={{ gridTemplateColumns: `repeat(${steps.length}, 1fr)` }}>
        {steps.map((s) => (
          <div key={s.key} className={s.state === 'done' ? 'ok' : s.state === 'warn' ? 'warn' : ''} />
        ))}
      </div>

      <div className="home-grid">
        <section className="card room-card">
          <div className="room-card-head">
            <p className="card-label" style={{ margin: 0 }}>
              고사실 현황 <span className="badge badge-gray">보기 전용</span>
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
              <span className="muted">LiDAR 스캔 파일을 올리면 평면도와 3D가 만들어져요.</span>
              <Link to="/setup/room" className="btn btn-primary">
                고사실 스캔 가져오기 →
              </Link>
            </div>
          )}
        </section>

        <div className="home-side">
          <section className="card steps-card">
            <p className="card-label">
              준비 단계{' '}
              <span>
                {doneCount} / {steps.length}
              </span>
            </p>
            {steps.map((s, i) => {
              const meta = STEP_META[s.key];
              const primary = s === next || s.state === 'warn';
              return (
                <div className="step-row" key={s.key}>
                  <StepIcon step={s} index={i} />
                  <div className="step-body">
                    <b>
                      {meta.no} {meta.title}
                      {s.state === 'warn' && <span className="badge badge-red">확인 필요</span>}
                      {s.key === 'baseline' && s.state !== 'done' && <span className="badge badge-gray">시험 당일</span>}
                    </b>
                    <span className={s.state === 'warn' ? 'warn' : ''}>{s.summary}</span>
                  </div>
                  {primary ? (
                    <Link to={meta.path} className="btn btn-primary btn-sm">
                      {meta.todoLink} →
                    </Link>
                  ) : (
                    <Link to={meta.path} className="link">
                      {s.state === 'done' ? meta.doneLink : meta.todoLink}
                    </Link>
                  )}
                </div>
              );
            })}
          </section>
          <section className="card">
            <p className="card-label">
              교시 일정 <span>본부 관리자는 교시별 배정</span>
            </p>
            {periods.map((p) => (
              <div key={p.periodId} className={`schedule-row ${p.periodNo === 0 ? 'base' : ''}`}>
                <span>{p.periodNo === 0 ? p.startAt : `${p.periodNo}교시`}</span>
                <span>{p.subject}</span>
                <span>{p.endAt ? `${p.startAt} – ${p.endAt}` : '빈 교실 측정'}</span>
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

      <div className="actions">
        {warn ? (
          <p className="error-text">● {warn.key === 'sensors' ? `센서 ${offline.map((s) => s.name).join('·')} 연결이 남아 있어요` : '확인이 필요한 단계가 있어요'}</p>
        ) : (
          <span />
        )}
        <div className="right">
          {doneCount === steps.length && (
            <Link to="/setup/detect-test" className="link" style={{ fontSize: 13 }}>
              탐지 시험 해보기
            </Link>
          )}
          {doneCount === steps.length ? (
            <span className="badge badge-green" style={{ fontSize: 13, padding: '8px 14px' }}>
              모든 준비 완료
            </span>
          ) : (
            // 4단계를 마치면 "완료"는 상태로 보여 주고, 기준선은 시험 당일 할 일이라고 버튼에 적는다
            preDone ? (
              <>
                <span className="badge badge-green" style={{ fontSize: 13, padding: '8px 14px' }}>
                  시험 전 점검 완료
                </span>
                <button className="btn" onClick={() => navigate('/setup/baseline')}>
                  기준선 측정 · 시험 당일 →
                </button>
              </>
            ) : (
              <button className="btn" disabled>
                시험 전 점검 완료
              </button>
            )
          )}
          {next && (
            <button className="btn btn-primary" onClick={() => navigate(STEP_META[next.key].path)}>
              이어서 하기 · {STEP_META[next.key].title} →
            </button>
          )}
        </div>
      </div>
    </Page>
  );
}
