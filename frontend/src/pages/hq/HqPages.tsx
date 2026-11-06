import { lazy, Suspense, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../api';
import { db } from '../../api/mock/db';
import { room103, room103Cloud } from '../../api/mock/room103';
import { SERVICE_API, hasServiceToken, serverRoom } from '../../api/service';
import { FloorPlan } from '../../components/FloorPlan';
import { EmptyState, LevelBadge, Modal, StatusDot } from '../../components/ui';
import type { RoomCloud, RoomLayout } from '../../api';
import { useAsync } from '../../lib/useAsync';
import { HQ_ASSIGNMENT, HQ_ROOMS, RESULT_LABEL, STATUS_LABEL, addHighAlert, endExam, isOpen, periodPills, roomOf, summaryLink, type HqIncident, type RoomId } from './hqMock';
import { useHq } from './HqState';
import './hq.css';
import './dashboard.css';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../../components/Room3D').then((m) => ({ default: m.Room3D })));

type PlanRoom = { widthM: number; depthM: number; layout: RoomLayout; cloud: () => Promise<RoomCloud | null> };

/**
 * 기관 계정(서버)으로 접속했으면 BE 에 저장된 고사실. 아니면 목업에 등록한 고사실(영상 등록이면 점군까지), 그것도 없으면 103호 예시.
 * ponytail: 본부 고사실 목록(HQ_ROOMS)·사건이 아직 목업이라 목록 순서(A→첫 고사실, B→둘째)로 BE 고사실과 짝짓는다. 본부 API 가 생기면 roomId 로
 */
async function loadPlanRoom(roomId?: RoomId): Promise<PlanRoom> {
  if (SERVICE_API && hasServiceToken()) {
    const room = await serverRoom(Math.max(0, HQ_ROOMS.findIndex((r) => r.roomId === roomId)));
    if (!room) throw new Error('서버에 등록된 고사실이 없어요');
    return room;
  }
  const home = await api.getHome().catch(() => null);
  if (home?.room && home.layout) return { widthM: home.room.widthM, depthM: home.room.depthM, layout: home.layout, cloud: () => api.getRoomCloud() };
  return { ...room103(), cloud: room103Cloud };
}

/** 사건의 후보 좌석(번호)을 경고 표시한다. view3d 면 같은 표시를 3D 교실에 */
export function Plan({ roomId, incidents = [], compact = false, view3d = false }: { roomId?: RoomId; incidents?: HqIncident[]; compact?: boolean; view3d?: boolean }) {
  const { data: room, error } = useAsync(() => loadPlanRoom(roomId));
  if (error) return <div className="hq-plan-canvas center-msg">고사실을 불러오지 못했어요 · {error}</div>;
  if (!room) return <div className="hq-plan-canvas center-msg">고사실 불러오는 중…</div>;
  const labels = new Set(incidents.flatMap((incident) => incident.candidates.map((candidate) => candidate.seatLabel)));
  const alerts = new Set(room.layout.seats.filter((seat) => labels.has(seat.label)).map((seat) => seat.seatId));
  if (view3d) return <Plan3D room={room} alerts={alerts} />;
  return (
    <div className={`hq-plan-canvas${alerts.size ? ' has-alert' : ''}`}>
      <FloorPlan
        widthM={room.widthM}
        depthM={room.depthM}
        seats={room.layout.seats}
        sensors={room.layout.sensors}
        walls={room.layout.walls}
        zones={room.layout.zones}
        compact={compact}
        alertSeatIds={alerts.size ? alerts : undefined}
      />
    </div>
  );
}

/** 점군(약 1 MB)은 3D 를 열 때만 받는다 */
function Plan3D({ room, alerts }: { room: PlanRoom; alerts: Set<string> }) {
  const { data: cloud } = useAsync(room.cloud);
  return (
    <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
      <Room3D widthM={room.widthM} depthM={room.depthM} layout={room.layout} sensors={room.layout.sensors} alertSeatIds={alerts} cloud={cloud} />
    </Suspense>
  );
}

/** 사건이 난 고사실의 실시간 탐지 화면 주소 */
export function liveLink(incident: HqIncident) {
  return `/hq/live?room=${incident.roomId}&incident=${incident.incidentId}`;
}

export function HqHeader({ title, room, dashboard = false, live = false }: { title: string; room?: string; dashboard?: boolean; live?: boolean }) {
  const { state, update } = useHq();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const pending = state.incidents.filter(isOpen);
  const pills = periodPills(db().periods, HQ_ASSIGNMENT.periodNo);
  const active = pills.find((pill) => pill.kind === 'period' && pill.state === 'active');
  const activeLabel = active?.label ?? '';
  const activeTime = active?.kind === 'period' ? `${active.startAt} – ${active.endAt ?? ''}` : '';

  const schedule = (
    <div className="hq-period">
      <b>{HQ_ASSIGNMENT.examLabel}</b>
      {pills.map((pill) =>
        pill.kind === 'break' ? (
          <span key={pill.key} className="hq-period-pill">{pill.label} {pill.startAt}</span>
        ) : pill.state === 'active' ? (
          <span key={pill.key} className="hq-period-pill active">● {pill.label} <small>{activeTime}</small></span>
        ) : (
          <span key={pill.key} className="hq-period-pill">{pill.state === 'done' ? `✓ ${pill.label}` : `${pill.label} ${pill.startAt}`}</span>
        ),
      )}
      <span className="hq-code">내 코드 · {activeLabel} 전용</span>
    </div>
  );

  return (
    <>
      <header className="hq-top">
        <div>
          {dashboard ? (
            <span className="hq-dashboard-crumb">시험장 본부 / 대시보드</span>
          ) : <><span className="hq-muted">{room ? '대시보드 / ' : ''}</span><b>{room ?? title}</b></>}
          <span className="hq-pill">{!dashboard && '● '}{state.ended ? '종료됨' : '진행 중'} · 예시</span>
        </div>
        <div className="hq-top-actions">
          <span>{dashboard || live ? `${activeLabel} · ${activeTime}` : activeTime}</span>
          {(dashboard || live) && (
            <details className="hq-dashboard-schedule">
              <summary>교시 일정</summary>
              {schedule}
            </details>
          )}
          <button className="btn btn-sm" disabled={state.ended} onClick={() => setOpen(true)}>시험 종료</button>
        </div>
      </header>
      {!dashboard && !live && schedule}
      <Modal
        open={open}
        title={`${activeLabel}을 종료할까요?`}
        onClose={() => setOpen(false)}
        actions={
          <>
            <button className="btn" onClick={() => { setOpen(false); if (pending.length) navigate(liveLink(pending[0])); }}>미처리 건 처리</button>
            <button className="btn hq-end" onClick={() => { update(endExam); setOpen(false); navigate(summaryLink()); }}>{activeLabel} 종료</button>
          </>
        }
      >
        <p>예시 데이터를 종료 상태로 바꿉니다. 처리하지 않은 사건은 미처리로 남고, 종료 후에도 결과는 기록할 수 있어요.</p>
        <div className="hq-warning">
          미처리 {pending.length}건
          {pending.map((incident) => <p key={incident.incidentId}>{incident.detectedAt} · {roomOf(incident.roomId).label} · {incident.title}</p>)}
        </div>
        <p>종료 후 리포트 연동은 준비 중이에요. 현재 화면은 예시 데이터입니다.</p>
      </Modal>
    </>
  );
}

/** C-01: 현재 사건과 담당 고사실을 한눈에 확인한다. 목업에 없는 수신·응시 인원 값은 만들지 않는다. */
export function HqDashboardPage() {
  const { state, update } = useHq();
  const pending = state.incidents.filter(isOpen);
  const high = state.ended ? undefined : pending.find((incident) => incident.kind === 'high');
  const featured = high ?? pending[0];
  const otherPending = pending.filter((incident) => incident.incidentId !== featured?.incidentId);
  const affectedRooms = new Set(pending.map((incident) => incident.roomId));
  const activePeriod = db().periods.find((period) => period.periodNo === HQ_ASSIGNMENT.periodNo);
  const statusLabel = state.ended ? '교시 종료됨' : pending.length ? `확인 필요 ${affectedRooms.size}곳` : '확인할 알림 없음';

  return (
    <>
      <HqHeader title="대시보드" dashboard />
      {high && (
        <div className="hq-high-banner" role="alert">
          <div>
            <b>높음 · {roomOf(high.roomId).label} · {high.alertLabel ?? high.signal.type}</b>
            <small>{high.seatLabel}번 좌석 주변 추정{high.note ? ` · ${high.note}` : ''} · {high.detectedAt} · 예시</small>
          </div>
          <Link className="btn btn-sm" to={liveLink(high)}>고사실 보기 →</Link>
        </div>
      )}
      <main className="hq-dashboard-page">
        <header className="hq-dashboard-heading">
          <h1>고사실 현황</h1>
          <StatusDot tone={state.ended ? 'idle' : high ? 'danger' : pending.length ? 'warn' : 'ok'}>{statusLabel}</StatusDot>
          <p>{HQ_ASSIGNMENT.examLabel} · {HQ_ASSIGNMENT.periodNo}교시 {activePeriod?.subject}{activePeriod ? ` · ${activePeriod.startAt} – ${activePeriod.endAt ?? ''}` : ''}</p>
        </header>

        <section className="card hq-dashboard-summary" aria-label="고사실 현황 요약">
          <div className="hq-dashboard-summary-copy">
            <span className={`hq-dashboard-summary-icon ${state.ended ? 'is-ended' : pending.length ? 'needs-attention' : ''}`} aria-hidden="true">{state.ended ? '—' : pending.length ? '!' : '✓'}</span>
            <div>
              <h2>{state.ended ? '교시가 종료됐어요' : pending.length ? `확인이 필요한 사건 ${pending.length}건이 있어요` : '현재 확인할 알림이 없어요'}</h2>
              <p>{state.ended ? '남은 사건의 결과를 기록하거나 종료 요약을 확인해 주세요.' : pending.length ? '추정 위치와 신호를 확인하고 현장 확인을 진행해 주세요.' : '새 알림이 있으면 이곳에 표시돼요.'}</p>
            </div>
          </div>
          <dl>
            <div><dt>누적 알림</dt><dd>{state.incidents.length}건</dd></div>
            <div><dt>미처리</dt><dd>{pending.length}건</dd></div>
            <div><dt>담당 고사실</dt><dd>{HQ_ROOMS.length}곳</dd></div>
          </dl>
          {state.ended && <Link className="btn" to={summaryLink()}>종료 요약 보기 →</Link>}
        </section>

        {featured && (
          <section className="card hq-dashboard-featured" aria-labelledby="hq-featured-title">
            <div className="hq-dashboard-featured-copy">
              <div className="hq-dashboard-featured-level">
                <LevelBadge level={featured.kind === 'high' ? 'high' : 'suspect'} />
                <span>{state.ended ? '결과 기록 필요' : STATUS_LABEL[featured.status]}</span>
              </div>
              <h2 id="hq-featured-title">{roomOf(featured.roomId).label} · {featured.seatLabel}번 좌석 주변 추정</h2>
              <p>{featured.title}</p>
              <dl>
                <div><dt>담당 감독관</dt><dd>{roomOf(featured.roomId).proctorName}</dd></div>
                <div><dt>감지 시각</dt><dd>{featured.detectedAt}</dd></div>
                <div><dt>내선</dt><dd>{roomOf(featured.roomId).extension}</dd></div>
              </dl>
              <Link className="btn btn-primary" to={liveLink(featured)}>{state.ended ? '결과 기록하기' : '확인하기'}</Link>
            </div>
            <div className="hq-dashboard-featured-plan">
              <p>{roomOf(featured.roomId).label} · 위치 미리보기 · 예시</p>
              <Plan key={featured.roomId} compact roomId={featured.roomId} incidents={[featured]} />
            </div>
          </section>
        )}

        {otherPending.length > 0 && (
          <section className="card hq-dashboard-other" aria-label="추가 확인할 사건">
            <h2>추가 확인할 사건 <span>{otherPending.length}건</span></h2>
            {otherPending.map((incident) => (
              <Link key={incident.incidentId} className="hq-incident-link" to={liveLink(incident)}>
                <LevelBadge level={incident.kind === 'high' ? 'high' : 'suspect'} />
                <span>{roomOf(incident.roomId).label} · {incident.title}</span>
                <span>{state.ended ? '결과 기록 →' : '확인 →'}</span>
              </Link>
            ))}
          </section>
        )}

        <section aria-labelledby="hq-dashboard-rooms-title">
          <h2 id="hq-dashboard-rooms-title" className="hq-dashboard-section-title">고사실 {HQ_ROOMS.length}곳</h2>
          <div className="hq-dashboard-rooms">
            {HQ_ROOMS.map((room) => {
              const roomPending = pending.filter((incident) => incident.roomId === room.roomId);
              // 종료 후에는 경고 대신 결과 기록이 남았는지만 보여준다 (상단 배너와 같은 기준)
              const roomHigh = !state.ended && roomPending.some((incident) => incident.kind === 'high');
              const roomStatus = roomHigh ? '경고' : !roomPending.length ? '알림 없음' : state.ended ? '결과 기록 필요' : '확인 필요';
              const weakSensorNo = roomPending.find((incident) => incident.weakSensorNo)?.weakSensorNo;
              return (
                <Link className={`card hq-dashboard-room ${roomHigh ? 'has-high-alert' : ''}`} key={room.roomId} to={`/hq/live?room=${room.roomId}`}>
                  <div className="hq-dashboard-room-head">
                    <h3><StatusDot tone={roomHigh ? 'danger' : roomPending.length ? 'warn' : 'ok'}>{room.label}</StatusDot></h3>
                    <span className={`hq-dashboard-room-badge ${roomPending.length ? 'needs-attention' : ''}`}>{roomStatus}</span>
                  </div>
                  <p>담당 {room.proctorName} · 내선 {room.extension}</p>
                  <p>센서 {room.sensorCount}개 · 미처리 {roomPending.length}건</p>
                  {weakSensorNo && <p className="hq-dashboard-weak">센서 {weakSensorNo} 신호 약함 · 연결 상태 확인</p>}
                </Link>
              );
            })}
          </div>
        </section>

        <details className="hq-dashboard-history">
          <summary>누적 기록 · {state.incidents.length}건</summary>
          {state.incidents.length ? state.incidents.map((incident) => (
            <Link className="hq-dashboard-log" key={incident.incidentId} to={liveLink(incident)}>
              <span>{incident.detectedAt} · {incident.status === 'closed' ? '종결' : incident.kind === 'high' ? '높음' : '의심'}</span>
              <b>{roomOf(incident.roomId).label} · {incident.title}</b>
              {incident.result && <span>{RESULT_LABEL[incident.result]}</span>}
            </Link>
          )) : <EmptyState title="누적 기록이 없어요" />}
        </details>
        <footer className="hq-dashboard-demo">
          <span>예시 데이터 · 실제 센서 연결·수신 상태를 나타내지 않아요.</span>
          {!state.ended && <button type="button" className="link" disabled={Boolean(high)} onClick={() => update((previous) => addHighAlert(previous))}>높은 등급 알림 예시 발생</button>}
        </footer>
      </main>
    </>
  );
}
