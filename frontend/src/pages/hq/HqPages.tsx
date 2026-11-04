import { lazy, Suspense, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { db } from '../../api/mock/db';
import { FloorPlan } from '../../components/FloorPlan';
import { EmptyState, LevelBadge, Modal, StatusDot } from '../../components/ui';
import type { RoomLayout, Seat, SensorPlacement, WallSegment, Zone } from '../../api';
import { DESK_D, DESK_W } from '../../lib/grid';
import { HQ_ASSIGNMENT, HQ_ROOMS, RESULT_LABEL, addHighAlert, endExam, isOpen, periodPills, roomOf, summaryLink, type HqIncident } from './hqMock';
import { useHq } from './HqState';
import './hq.css';

// Figma의 불규칙 고사실 배치를 재현한 예시 좌표. 실제 데이터는 추후 본부 API에서 받는다.
const seatPositions = [[5, 1.3], [5.8, 1.3], [5, 2.05], [5.8, 2.05], [5, 2.9], [5.8, 2.8], [1.5, 3.35], [5.2, 3.2], [5.65, 3.25], [1.2, 4], [1.5, 4.65], [2.75, 5.05], [3.4, 5.05], [5.15, 4.95], [5.95, 4.95], [3.8, 5.35]];
const seats: Seat[] = seatPositions.map(([posXM, posYM], index) => ({
  seatId: String(index + 1), label: String(index + 1), posXM, posYM,
  rowNo: null, colNo: null, rotDeg: 0,
}));
const sensors: SensorPlacement[] = [[0.35, 1.05], [6.5, 0.55], [0.35, 5.3], [6.5, 5.6]].map(([posXM, posYM], index) => ({ sensorNodeId: index + 1, anchorNo: index + 1, posXM, posYM, heightM: 1 }));
const walls: WallSegment[] = [
  { x1: 0.2, y1: 0.3, x2: 6.7, y2: 0.3 }, { x1: 0.2, y1: 0.3, x2: 0.2, y2: 5.5 },
  { x1: 0.2, y1: 5.5, x2: 1, y2: 5.5 }, { x1: 1, y1: 5.5, x2: 1, y2: 5.8 },
  { x1: 1, y1: 5.8, x2: 2.5, y2: 5.8 }, { x1: 2.5, y1: 5.8, x2: 2.5, y2: 5.55 },
  { x1: 2.5, y1: 5.55, x2: 4.75, y2: 5.55 }, { x1: 4.75, y1: 5.55, x2: 4.75, y2: 5.85 },
  { x1: 4.75, y1: 5.85, x2: 6.55, y2: 5.85 }, { x1: 6.55, y1: 5.85, x2: 6.55, y2: 5.55 },
  { x1: 6.7, y1: 0.3, x2: 6.7, y2: 5.55 },
];
const zones: Zone[] = [{ zoneId: 'collection', zoneType: 'collection', label: '수거함', xM: .45, yM: 1.45, wM: .9, hM: 1.3 }];
// 3D 보기용으로 같은 예시 배치를 묶는다
const layout: RoomLayout = { roomLayoutId: 0, versionNo: 1, source: 'scan', deskWM: DESK_W, deskDM: DESK_D, walls, seats, zones, sensors };

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../../components/Room3D').then((m) => ({ default: m.Room3D })));

/** 사건의 후보 좌석을 경고 표시한다. 예시 좌석은 번호와 seatId가 같다. view3d 면 같은 표시를 3D 교실에 */
export function Plan({ incidents = [], compact = false, view3d = false }: { incidents?: HqIncident[]; compact?: boolean; view3d?: boolean }) {
  const alertSeatIds = new Set(incidents.flatMap((incident) => incident.candidates.map((candidate) => candidate.seatLabel)));
  if (view3d)
    return (
      <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
        <Room3D widthM={7} depthM={6.2} layout={layout} sensors={sensors} alertSeatIds={alertSeatIds} />
      </Suspense>
    );
  return (
    <div className={`hq-plan-canvas${alertSeatIds.size ? ' has-alert' : ''}`}>
      <FloorPlan
        widthM={7}
        depthM={6.2}
        seats={seats}
        sensors={sensors}
        walls={walls}
        zones={zones}
        compact={compact}
        alertSeatIds={alertSeatIds.size ? alertSeatIds : undefined}
      />
    </div>
  );
}

/** 사건이 난 고사실의 실시간 탐지 화면 주소 */
export function liveLink(incident: HqIncident) {
  return `/hq/live?room=${incident.roomId}&incident=${incident.incidentId}`;
}

export function HqHeader({ title, room }: { title: string; room?: string }) {
  const { state, update } = useHq();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const pending = state.incidents.filter(isOpen);
  const pills = periodPills(db().periods, HQ_ASSIGNMENT.periodNo);
  const active = pills.find((pill) => pill.kind === 'period' && pill.state === 'active');
  const activeLabel = active?.label ?? '';
  const activeTime = active?.kind === 'period' ? `${active.startAt} – ${active.endAt ?? ''}` : '';

  return (
    <>
      <header className="hq-top">
        <div>
          <span className="hq-muted">{room ? '대시보드 / ' : ''}</span>
          <b>{room ?? title}</b> <span className="hq-pill">● {state.ended ? '종료됨' : '진행 중'} · 예시</span>
        </div>
        <div className="hq-top-actions">
          <span>{activeTime}</span>
          <button className="btn btn-sm" disabled={state.ended} onClick={() => setOpen(true)}>시험 종료</button>
        </div>
      </header>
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

export function HqDashboardPage() {
  const { state, update } = useHq();
  const pending = state.incidents.filter(isOpen);
  const high = state.ended ? undefined : pending.find((incident) => incident.kind === 'high');

  return (
    <>
      <HqHeader title="대시보드" />
      {high && (
        <div className="hq-high-banner" role="alert">
          <div>
            <b>{high.alertLabel ?? high.signal.type} · {roomOf(high.roomId).label}</b>
            <small>{high.seatLabel}번 좌석 주변{high.note ? ` · ${high.note}` : ''} · 등급 높음 · {high.detectedAt}</small>
          </div>
          <Link className="btn btn-sm" to={liveLink(high)}>고사실 보기 →</Link>
        </div>
      )}
      <main className="hq-content">
        <p className="hq-overview">
          <StatusDot tone={pending.length ? 'warn' : 'ok'}>
            {high ? '즉시 확인이 필요한 고등급 경고가 있어요' : pending.length ? '확인이 필요한 사건이 있어요' : '모든 고사실 정상 · 기준선 대비 이상 신호 없음'}
          </StatusDot>
          {state.ended ? (
            <span>
              교시 종료됨 · <Link to={summaryLink()}>종료 요약 보기 →</Link>
            </span>
          ) : (
            <span>
              예시 데이터 ·{' '}
              <button type="button" className="link" disabled={Boolean(high)} onClick={() => update((previous) => addHighAlert(previous))}>
                높은 등급 알림 예시 발생
              </button>
            </span>
          )}
        </p>
        <div className="hq-dashboard">
          <div className="hq-stack">
            <section className="card hq-card">
              <h2>지금 확인할 사건 <span className="hq-muted">{pending.length}</span></h2>
              {pending.length ? (
                pending.map((incident) => (
                  <Link key={incident.incidentId} className="hq-incident-link" to={liveLink(incident)}>
                    <LevelBadge level={incident.kind === 'high' ? 'high' : 'suspect'} /> {roomOf(incident.roomId).label} · {incident.title} <span>확인 →</span>
                  </Link>
                ))
              ) : (
                <EmptyState title="지금 확인할 사건이 없어요" />
              )}
            </section>
            <div className="hq-rooms">
              {HQ_ROOMS.map((room) => {
                const roomPending = pending.filter((incident) => incident.roomId === room.roomId);
                const roomHigh = roomPending.some((incident) => incident.kind === 'high');
                const weakSensorNo = roomPending.find((incident) => incident.weakSensorNo)?.weakSensorNo;
                const liveSensors = room.sensorCount - (weakSensorNo ? 1 : 0);
                return (
                  <section className={`card hq-card${roomHigh ? ' hq-high-context' : ''}`} key={room.roomId}>
                    <div className="hq-card-head">
                      <b>{room.label}</b>
                      <StatusDot tone={roomPending.length ? 'warn' : 'ok'}>{roomHigh ? '경고' : roomPending.length ? '확인 필요' : '정상'}</StatusDot>
                      <Link to={`/hq/live?room=${room.roomId}`}>열기 →</Link>
                    </div>
                    <Plan compact incidents={roomPending} />
                    <p className="hq-caption">
                      센서 {liveSensors}/{room.sensorCount} · 내선 {room.extension} · {room.proctorName}
                      {weakSensorNo && <> · <span className="hq-sensor-caution">● 센서 {weakSensorNo} 신호 약함</span></>}
                    </p>
                  </section>
                );
              })}
            </div>
          </div>
          <section className="card hq-card hq-history">
            <div className="hq-card-head"><b>누적 기록</b><span>오늘 {state.incidents.length}건</span></div>
            {state.incidents.map((incident) => (
              <div className="hq-log" key={incident.incidentId}>
                <small>{incident.detectedAt} · {incident.status === 'closed' ? '종결' : incident.kind === 'high' ? '높음' : '의심'}</small>
                <p>{roomOf(incident.roomId).label} · {incident.title}</p>
                {incident.result && <small>{RESULT_LABEL[incident.result]}</small>}
              </div>
            ))}
          </section>
        </div>
      </main>
    </>
  );
}
