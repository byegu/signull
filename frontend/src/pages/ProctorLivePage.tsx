import { lazy, Suspense, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { roomCloud } from '../api/hq';
import { proctorLiveRoom, type ProctorLiveRoom } from '../api/proctorHome';
import { useAuth } from '../app/authContext';
import { FloorPlan, layoutPlanProps } from '../components/FloorPlan';
import { ClearSessionEventsButton } from '../components/PreparationGate';
import { RoomEvents, eventHits, eventSeatIds, useRoomEvents } from '../components/RoomEvents';
import { Page } from '../components/Shell';
import { SensorLegend, SilentSensorBanner } from '../components/SensorLegend';
import { useAsync } from '../lib/useAsync';
import { ErrorState } from '../components/ui';
import { useLiveSensors, withLiveSensors } from './liveSensors';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../components/Room3D').then((m) => ({ default: m.Room3D })));

/** 감독관 실시간 탐지. 배정 고사실의 평면도에 사건 좌석을 위험 빨강·의심 주황으로, 옆에 사건 목록. 고사실을 바꾸면 처음부터 다시 읽는다 */
export function ProctorLivePage() {
  const [params] = useSearchParams();
  const wanted = params.get('room');
  return <LiveRoom key={wanted ?? ''} wanted={wanted} />;
}

function LiveRoom({ wanted }: { wanted: string | null }) {
  const { data: loaded, error } = useAsync(() => proctorLiveRoom(wanted));
  // 확인 기록(PROCTOR_ACK)은 로그인한 감독관 이름으로 남는다
  const { user } = useAuth();
  // 새 사건은 실시간 알림을 받으면 바로, 아니면 5초마다 다시 읽는다
  const events = useRoomEvents(loaded?.roomId ?? null);
  // 센서 연결 상태도 5초마다 다시 읽어 '모두 응답 없음' 띠와 평면도 센서 색을 갱신한다 (LR-12)
  const sensors = useLiveSensors(loaded?.roomId ?? null);
  const room = loaded ? withLiveSensors(loaded, sensors.data) : null;
  const [view3d, setView3d] = useState(false);
  // 개발 서버 시험용 "신호 다 지우기"가 지울 세션. 목록에 보이는 사건의 세션을 그대로 쓴다
  const sessionIds = [...new Set((events.data ?? []).flatMap((event) => event.sessionId ?? []))];

  if (error) return <Page crumbs={['감독관', '실시간 탐지']}><ErrorState message={error} /></Page>;
  if (!room) return <Page crumbs={['감독관', '실시간 탐지']}><p className="muted">불러오는 중…</p></Page>;
  const { layout } = room;
  const { alerts, suspects } = layout ? eventSeatIds(events.data, layout.seats) : { alerts: new Set<string>(), suspects: new Set<string>() };
  const hits = layout ? eventHits(events.data, layout.seats) : [];

  return (
    <Page crumbs={['감독관', '실시간 탐지']} className="proctor-home proctor-live">
      <div className="home-head">
        <div>
          <p className="home-exam-name">실시간 탐지</p>
          <h1>{room.name}</h1>
          {/* 여러 고사실을 배정받았을 때만 바꿀 수 있다. 배정 밖 고사실은 고를 수 없다 */}
          {room.rooms.length > 1 && (
            <p className="room-tools">
              {room.rooms.map((r) => (
                <Link key={r.roomId} to={`/live?room=${encodeURIComponent(r.roomId)}`} className={`btn btn-sm ${r.roomId === room.roomId ? 'btn-primary' : ''}`} aria-current={r.roomId === room.roomId ? 'page' : undefined}>
                  {r.name}
                </Link>
              ))}
            </p>
          )}
        </div>
      </div>
      <div className="home-grid">
        <section className="card room-card">
          <div className="room-card-head">
            <p className="card-label" style={{ margin: 0 }}>좌석 배치 · 신호 위치</p>
            {layout && (
              <div className="room-tools" role="group" aria-label="평면도 보기">
                <button type="button" className={`btn btn-sm ${view3d ? '' : 'btn-primary'}`} aria-pressed={!view3d} onClick={() => setView3d(false)}>2D</button>
                <button type="button" className={`btn btn-sm ${view3d ? 'btn-primary' : ''}`} aria-pressed={view3d} onClick={() => setView3d(true)}>3D</button>
              </div>
            )}
          </div>
          {layout && <SilentSensorBanner sensors={layout.sensors} sensorNodes={room.sensors} />}
          <div className="room-view">
            {!layout ? (
              <p className="muted">아직 고사실 배치가 없어요. 교실 영상을 등록하면 평면도에 신호 위치가 보여요.</p>
            ) : view3d ? (
              <Room3DView room={room} alerts={alerts} suspects={suspects} hits={hits} />
            ) : (
              <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} sensorNodes={room.sensors} alertSeatIds={alerts.size ? alerts : undefined} suspectSeatIds={suspects} hits={hits} />
            )}
          </div>
          {layout && <SensorLegend />}
          <p className="muted" style={{ margin: 0, fontSize: 12 }}>빨간 좌석은 위험, 주황 좌석은 의심 신호가 잡힌 추정 위치예요. 실제 위치는 현장에서 확인해 주세요.</p>
        </section>
        <section className="card home-events">
          <RoomEvents query={events} ackAs={user?.subjectId} />
        </section>
      </div>
      {/* 개발 서버 시험용: 목록에 보이는 사건을 모두 지운다. 원본 신호는 남는다. 화면 맨 아래 */}
      <ClearSessionEventsButton sessionIds={sessionIds} roomName={room.name} onDone={events.refresh} />
    </Page>
  );
}

/** 점군은 3D 를 열 때만 받는다 */
function Room3DView({ room, alerts, suspects, hits }: { room: ProctorLiveRoom; alerts: Set<string>; suspects: Set<string>; hits: ReturnType<typeof eventHits> }) {
  const { data: cloud, loading } = useAsync(() => roomCloud(room.roomId));
  // 점군을 받기 전에 그리면 장면을 한 번 더 만들며 시점이 바뀌어 보여서, 받은 뒤(없거나 실패해도)에 그린다 (S15P31B104-206)
  if (loading) return <div className="room3d center-msg">3D 불러오는 중…</div>;
  return (
    <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
      <Room3D widthM={room.widthM} depthM={room.depthM} layout={room.layout!} sensors={room.layout!.sensors} sensorNodes={room.sensors} cloud={cloud} alertSeatIds={alerts} suspectSeatIds={suspects} hits={hits} />
    </Suspense>
  );
}
