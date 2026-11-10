import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { loadHqOverview, roomCloud, roomEvents, roomView, roomLayoutLabel as layoutLabel, type HqEvent, type HqRoom, type HqSensor } from '../../api/hq';
import { fromRoom04 } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { Page } from '../../components/Shell';
import { FloorPlan } from '../../components/FloorPlan';
import { EmptyState, ErrorState, LevelBadge } from '../../components/ui';
import { EVENT_RECEIVED } from '../../app/proctorAlerts';
import { usePolling } from '../../lib/usePolling';
import type { RoomLayout } from '../../api/types';
import './server.css';

const Room3D = lazy(() => import('../../components/Room3D').then(m => ({ default: m.Room3D })));
const stateName: Record<string, string> = { PREPARING: '준비 중', READY: '준비 완료', STARTING: '시작 요청 중', RUNNING: '진행 중', STOPPING: '종료 요청 중', ENDED: '종료', UNKNOWN: '상태 미확인', ONLINE: '연결됨', OFFLINE: '연결 끊김' };
const time = (value: string) => new Date(value).toLocaleString('ko-KR');
const LEVEL = { INFO: 'info', SUSPICIOUS: 'suspect', HIGH: 'high' } as const;
const EVENT_STATUS: Record<string, string> = { OPEN: '미처리', REVIEWING: '확인 중', RELAYED: '전달됨', CLOSED: '종료' };

/** 기관의 저장 데이터를 표시한다. 사건·제어 권한이나 가짜 탐지 상태를 만들지 않는다. */
export function HqServerPage({ detail = false }: { detail?: boolean }) {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const examId = params.get('exam') ?? ''; const periodId = params.get('period') ?? '';
  const scope = `${user?.userId}:${examId}:${periodId}`;
  const query = usePolling(scope, signal => loadHqOverview(examId, periodId, signal));
  const data = query.data;
  const selectedId = params.get('room') ?? data?.rooms[0]?.roomId;
  const selected = data?.rooms.find(r => r.roomId === selectedId);
  const periods = data?.exam?.periods ?? [];
  const sessions = periods.filter(p => !periodId || p.periodId === periodId).flatMap(p => p.sessions);
  const url = (roomId: string) => {
    const next = new URLSearchParams(params); next.set('room', roomId); return `/hq/live?${next}`;
  };
  const change = (key: 'exam' | 'period', value: string) => {
    const next = new URLSearchParams(params); next.delete('room');
    if (key === 'exam') next.delete('period');
    if (value) next.set(key, value); else next.delete(key);
    setParams(next);
  };
  const proctors = (roomId: string) => data?.exam
    ? data.operators.filter(o => o.role === 'PROCTOR' && o.roomIds.includes(roomId)).map(o => o.name).join(', ') || '배정된 감독관 없음'
    : '시험을 선택하면 배정 담당자가 표시됩니다';
  return (
    <Page crumbs={['본부', detail ? '고사실 상세' : '대시보드']} className="hq-server-page">
      <header className="hq-server-heading">
        <div><span className="hq-server-eyebrow">기관 고사실 관리</span><h1>{detail ? '고사실 상세' : '고사실 현황'}</h1>
          <p>감독관이 서버에 저장한 배치와 고사실 정보를 확인합니다.</p></div>
        <button className="btn" onClick={query.refresh}>새로고침</button>
      </header>
      <div className="card hq-server-filters">
        <label>시험<select value={examId} onChange={e => change('exam', e.target.value)}>
          <option value="">기관 전체 고사실</option>
          {data?.exams.map(e => <option key={e.examId} value={e.examId}>{e.name} · {e.examDate}</option>)}
          {examId && !data?.exams.some(e => e.examId === examId) && <option value={examId}>선택한 시험 확인 중</option>}
        </select></label>
        <label>교시<select disabled={!examId} value={periodId} onChange={e => change('period', e.target.value)}>
          <option value="">전체 교시</option>
          {periods.map(p => <option key={p.periodId} value={p.periodId}>{p.periodNo}교시 · {p.name}</option>)}
          {periodId && !periods.some(p => p.periodId === periodId) && <option value={periodId}>선택한 교시 확인 중</option>}
        </select></label>
        <div className="hq-server-sync" role="status"><b>{query.error ? '갱신 실패' : query.updatedAt ? '서버 데이터' : '불러오는 중'}</b>
          <span>{query.updatedAt ? `최근 조회 ${new Date(query.updatedAt).toLocaleTimeString('ko-KR')}` : '서버 응답을 기다리고 있어요'}</span>
          <small>화면을 보는 동안 5초 간격 자동 갱신</small></div>
      </div>
      {query.error && <ErrorState message={`${query.error}${data ? ' · 이전 조회 결과입니다.' : ''}`} onRetry={query.refresh} />}
      {(examId || periodId) && query.error && <button className="btn" onClick={() => setParams({})}>선택 초기화</button>}
      {!data && !query.error && <EmptyState title="고사실 정보를 불러오는 중이에요" />}
      {data && <>
        <div className="hq-server-stats">
          <div className="card"><span>고사실</span><strong>{data.rooms.length}<small>곳</small></strong></div>
          <div className="card"><span>배치 저장됨</span><strong>{data.rooms.filter(r => r.layoutVersion > 0).length}<small>곳</small></strong></div>
          <div className="card"><span>고사실에 등록된 센서</span><strong>{data.sensors.filter(s => data.rooms.some(r => r.roomId === s.roomId)).length}<small>대</small></strong></div>
          <div className="card"><span>탐지 상태</span><strong className="hq-server-unconnected">미연동</strong></div>
        </div>
        {data.exam && <section className="card hq-server-exam"><h2>{data.exam.name}</h2><p>{data.exam.examDate} · {stateName[data.exam.status] ?? data.exam.status}</p>
          <ul>{periods.filter(p => !periodId || p.periodId === periodId).map(p => <li key={p.periodId}>{p.periodNo}교시 · {p.name} · {stateName[p.status] ?? p.status}<small>{time(p.scheduledStart)} ~ {time(p.scheduledEnd)}</small></li>)}</ul>
        </section>}
        {!data.rooms.length ? <EmptyState title="표시할 고사실이 없어요" description={examId ? '선택한 시험의 고사실 배정 또는 교시별 세션 등록을 확인해 주세요.' : '이 기관에 등록된 고사실이 없습니다. 감독관이 배정된 기관과 같은 계정인지 확인해 주세요.'} /> :
          <section aria-label="고사실 목록" className="hq-server-rooms">{data.rooms.map(r => {
            const sensors = data.sensors.filter(s => s.roomId === r.roomId);
            return <Link to={url(r.roomId)} key={r.roomId} className={`card hq-server-room ${detail && r.roomId === selectedId ? 'selected' : ''}`}>
              <div><h2>{r.name}</h2><span className="hq-server-badge">{layoutLabel(r)}</span></div>
              <p>{proctors(r.roomId)}</p><p>센서 {sensors.length}대 등록 · {r.layoutVersion > 0 ? `배치 v${r.layoutVersion}` : '배치 미등록'}</p>
              <p>{sessions.filter(s => s.roomId === r.roomId).map(s => stateName[s.state] ?? s.state).join(' · ') || (data.exam ? '교시 세션 미등록' : '시험 미선택')}</p>
              <small>고사실 보기 →</small>
            </Link>;
          })}</section>}
        {detail && (selected ? <ServerRoomPanel key={`${user?.userId}:${selected.roomId}`} room={selected} sensors={data.sensors.filter(s => s.roomId === selected.roomId)} proctors={proctors(selected.roomId)} />
          : data.rooms.length > 0 && <EmptyState title="선택한 고사실을 찾을 수 없어요" description="현재 기관·시험 범위의 고사실을 목록에서 다시 선택해 주세요." />)}
      </>}
      <aside className="card hq-server-notice"><h2>현재 확인할 수 있는 정보</h2><p>고사실·배치·점군·담당자 배정·등록 센서는 서버 저장 정보를 사용합니다. 센서 등록 수가 실제 수신 성공을 의미하지는 않습니다.</p><p>탐지 사건은 서버에 저장된 고사실 사건을 보여 주고, 새 사건이 오면 바로 다시 읽습니다(그 밖에는 5초 간격). 확인 처리·시험 시작과 종료·리포트는 아직 이 화면과 연동되지 않았습니다.</p></aside>
    </Page>
  );
}

function ServerRoomPanel({ room, sensors, proctors }: { room: HqRoom; sensors: HqSensor[]; proctors: string }) {
  const events = usePolling(`events:${room.roomId}`, s => roomEvents(room.roomId, s));
  const refreshEvents = events.refresh;
  // 실시간 알림(SSE)이 오면 5초를 기다리지 않고 바로 다시 읽는다
  useEffect(() => { window.addEventListener(EVENT_RECEIVED, refreshEvents); return () => window.removeEventListener(EVENT_RECEIVED, refreshEvents); }, [refreshEvents]);
  const [view, setView] = useState<'2D' | '3D'>('2D');
  const query = usePolling(`room:${room.roomId}`, s => roomView(room.roomId, s));
  const detail = query.data; const raw = detail?.layout;
  const valid = detail && detail.layoutVersion > 0 && raw && Number.isFinite(raw.width) && Number.isFinite(raw.depth) && Array.isArray(raw.seats) && Array.isArray(raw.objects) && Array.isArray(raw.zones);
  // 현재 Room3D/FloorPlan의 표시용 센서 ID는 숫자다. DB ID를 Number로 변환하지 않고 이 화면 안의 번호만 부여한다.
  const placements = sensors.flatMap((s, i) => typeof s.placement?.x === 'number' && typeof s.placement.y === 'number'
    ? [{ sensorNodeId: i + 1, anchorNo: i + 1, posXM: s.placement.x, posYM: s.placement.y, heightM: s.placement.z ?? 1.2 }] : []);
  const layout = valid ? fromRoom04(raw, detail.layoutVersion, placements) : null;
  // 끝나지 않은 사건의 첫 좌석 후보를 평면도에 번호로 표시한다 (번호는 사건 목록의 순서)
  const open = (events.data ?? []).filter(e => e.status !== 'CLOSED').sort(newest);
  const hits = layout ? open.flatMap((e, i) => {
    const seat = layout.seats.find(s => s.label === e.seatCandidates?.[0]?.seatLabel || s.seatId === e.seatCandidates?.[0]?.seatId);
    return seat ? [{ no: i + 1, xM: seat.posXM, yM: seat.posYM }] : [];
  }) : [];
  return <section className="card hq-server-detail" aria-label="저장된 고사실 배치">
    <header><div><h2>{room.name}</h2><p>{proctors}</p></div><div className="hq-tabs" role="group" aria-label="배치 보기">
      {(['2D', '3D'] as const).map(v => <button key={v} aria-pressed={view === v} className={view === v ? 'active' : ''} onClick={() => setView(v)}>{v}</button>)}
      <button className="btn" onClick={query.refresh}>배치 갱신</button></div></header>
    {query.error && <ErrorState message={`${query.error}${detail ? ' · 이전 배치를 표시하고 있어요.' : ''}`} onRetry={query.refresh} />}
    {layout && raw ? <><p>{layoutLabel(detail!)} · v{detail!.layoutVersion} · {raw.width} × {raw.depth} m · 좌석 {layout.seats.length}개</p>
      <div className="hq-server-plan">{view === '2D' ? <FloorPlan widthM={raw.width} depthM={raw.depth} deskWM={layout.deskWM} deskDM={layout.deskDM} seats={layout.seats} zones={layout.zones} sensors={layout.sensors} walls={layout.walls} hits={hits} />
        : <ServerCloud key={room.roomId} roomId={room.roomId} layout={layout} width={raw.width} depth={raw.depth} />}</div></>
      : !query.error && <EmptyState title={!detail ? '배치를 불러오는 중이에요' : detail.layoutVersion === 0 ? '아직 배치가 저장되지 않았어요' : '저장된 배치를 표시할 수 없어요'} description="감독관이 등록한 배치는 다음 갱신 때 표시됩니다." />}
    <RoomEvents query={events} />
    <div className="hq-server-sensors"><h3>등록 센서 {sensors.length}대</h3>{sensors.length ? <ul>{sensors.map(s => <li key={s.nodeId}><b>{s.label}</b><span>{stateName[s.status] ?? s.status} · {s.placement?.enabled === false ? '사용 제외 설정' : s.placement?.x === undefined ? '설치 위치 미설정' : '설치 위치 저장됨'}</span><small>마지막 heartbeat: {s.heartbeatAt ? time(s.heartbeatAt) : '기록 없음'} · 관측: {s.observedAt ? time(s.observedAt) : '기록 없음'}</small></li>)}</ul> : <p>이 고사실에 등록된 센서가 없습니다.</p>}</div>
  </section>;
}

const newest = (a: HqEvent, b: HqEvent) => b.lastObservedAt.localeCompare(a.lastObservedAt);

/** 이 고사실에 저장된 사건. 감독관 접속 여부·시험 선택과 상관없이 DB에서 읽는다. 끝나지 않은 사건이 위, 최근 관측 순 */
function RoomEvents({ query }: { query: { data: HqEvent[] | null; error: string | null; refresh: () => void } }) {
  const events = [...(query.data ?? [])].sort((a, b) => Number(a.status === 'CLOSED') - Number(b.status === 'CLOSED') || newest(a, b));
  let no = 0;
  return <div className="hq-server-sensors"><h3>탐지 사건 {query.data ? `${events.length}건` : ''}</h3>
    {query.error ? <ErrorState message={query.error} onRetry={query.refresh} />
      : events.length ? <ul>{events.map(e => {
        const seat = e.seatCandidates?.[0]?.seatLabel;
        const mark = e.status === 'CLOSED' ? '' : `${++no}. `;
        return <li key={e.eventId}><b>{mark}<LevelBadge level={LEVEL[e.severity] ?? 'info'} /> {EVENT_STATUS[e.status] ?? e.status} · {seat ? `${seat} 좌석 주변 추정` : '위치 미산출'}</b>
          {e.message && <span>{e.message}</span>}
          <small>사건 #{e.eventId} · 세션 {e.sessionId} · 최근 관측 {time(e.lastObservedAt)}{e.revision > 1 ? ` · 갱신 ${e.revision - 1}회` : ''}</small></li>;
      })}</ul>
      : <p>{query.data ? '저장된 사건이 없습니다.' : '사건을 불러오는 중이에요'}</p>}
  </div>;
}

function ServerCloud({ roomId, layout, width, depth }: { roomId: string; layout: RoomLayout; width: number; depth: number }) {
  const query = usePolling(`cloud:${roomId}`, s => roomCloud(roomId, s));
  // 같은 점군 재조회만으로 Three.js 장면과 사용자가 조작한 카메라를 재생성하지 않는다.
  const value = query.data;
  const cloud = useMemo(() => value, [value?.count, value?.positions, value?.colors, value?.board?.[0], value?.board?.[1]]);
  return <><div className="hq-server-cloud-status" role="status">{query.error ? `점군 조회 실패 · ${query.error}` : !query.updatedAt ? '점군 불러오는 중…' : query.data ? `저장 점군 ${query.data.count.toLocaleString()}개` : '저장된 점군 없음 · 좌석 모형만 표시합니다'}<button className="link" onClick={query.refresh}>점군 갱신</button></div>
    <Suspense fallback={<EmptyState title="3D 화면을 불러오는 중이에요" />}><Room3D widthM={width} depthM={depth} layout={layout} sensors={layout.sensors} cloud={cloud} cloudOn /></Suspense></>;
}

export function HqServerUnavailable() {
  return <Page crumbs={['본부', '리포트']}><EmptyState title="리포트 연동을 준비하고 있어요" description="실제 서버 계정의 리포트 조회는 아직 연결되지 않았습니다. 고사실 저장 정보는 대시보드에서 확인할 수 있어요." action={<Link className="btn" to="/hq">대시보드로 이동</Link>} /></Page>;
}
