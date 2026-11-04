import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type DetectionTestEvent, type Unsubscribe } from '../../api';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SETUP_STEPS, Stepper } from '../../components/Stepper';
import { errorMessage, useAsync } from '../../lib/useAsync';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../../components/Room3D').then((m) => ({ default: m.Room3D })));

type Result = Extract<DetectionTestEvent, { type: 'detected' }>;

/** 예시 좌석은 이 고사실의 실제 좌석 번호로 보여 준다 */
const stepsFor = (seatLabel?: string) => [
  { title: '테스트 기기 준비', desc: '휴대폰 하나의 블루투스를 켜요' },
  { title: '아무 좌석에 두기', desc: seatLabel ? `예: ${seatLabel}번 책상 위` : '책상 위 아무 곳' },
  { title: '화면에서 위치 확인', desc: '두었던 좌석 주변이 뜨면 정상' },
];

/** 탐지 시험은 5단계를 마친 뒤의 확인이라, 단계 표시는 모두 완료로 보여 준다. 고사실이 없으면 스캔 단계를 가리킨다 */
function DetectTestHead({ roomName }: { roomName?: string }) {
  return (
    <div className="page-head">
      <div>
        <p className="eyebrow">SETUP — {roomName ?? '새 고사실'} · 준비 완료 후 확인</p>
        <h1>탐지 시험</h1>
      </div>
      <Stepper current={roomName ? SETUP_STEPS.length : 0} />
    </div>
  );
}

/** B-09b 탐지 시험: 기준선 측정 뒤, 테스트 기기를 두고 위치가 맞게 뜨는지 본다 */
export function DetectTestPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const cloud = useAsync(() => api.getRoomCloud());
  const [planView, setPlanView] = useState<'2d' | '3d'>('2d');
  const [elapsed, setElapsed] = useState<number | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [verdict, setVerdict] = useState<'ok' | 'wrong' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stopRef = useRef<Unsubscribe | null>(null);

  // 화면을 떠나면 진행 중인 시험을 멈춘다
  useEffect(() => () => stopRef.current?.(), []);

  const start = () => {
    stopRef.current?.();
    setError(null);
    setResult(null);
    setVerdict(null);
    setElapsed(0);
    try {
      stopRef.current = api.startDetectionTest((e) => {
        if (e.type === 'progress') setElapsed(e.elapsedSec);
        else {
          setResult(e);
          setElapsed(null);
          stopRef.current = null;
        }
      });
    } catch (err) {
      setElapsed(null);
      setError(errorMessage(err));
    }
  };

  const room = home.data?.room;
  const layout = home.data?.layout;
  const sensors = home.data?.sensors ?? [];
  if (home.error) return <Page crumbs={['감독관', '고사실']}><p className="error-text">{home.error}</p></Page>;
  if (!room || !layout)
    return (
      <Page crumbs={['감독관', '고사실']}>
        <DetectTestHead roomName={room?.name} />
        {home.data ? (
          <div className="card center-msg">
            고사실 스캔을 먼저 올려 주세요.
            <div style={{ marginTop: 16 }}>
              <Link to="/setup/room" className="btn btn-primary">
                고사실 스캔 가져오기 →
              </Link>
            </div>
          </div>
        ) : (
          <p className="muted">불러오는 중…</p>
        )}
      </Page>
    );

  const running = elapsed !== null;
  const seat = result?.seatLabel ? layout.seats.find((s) => s.label === result.seatLabel) : undefined;
  const hits: FloorHit[] = seat ? [{ no: 1, xM: seat.posXM, yM: seat.posYM }] : [];

  return (
    <Page crumbs={['감독관', '고사실', room.name]}>
      <DetectTestHead roomName={room.name} />
      <ol className="detect-steps">
        {stepsFor(layout.seats[0]?.label).map((s, i) => (
          <li key={s.title}>
            <b>
              <span className="detect-step-no">{i + 1}</span>
              {s.title}
            </b>
            <span>{s.desc}</span>
          </li>
        ))}
      </ol>
      <div className="grid-main grid-scan">
        <section className="card">
          <div className="room-card-head">
            <p className="card-label" style={{ margin: 0 }}>
              평면도 · 실시간
            </p>
            <span className="seg seg-sm" role="group" aria-label="평면도 보기">
              {(['2d', '3d'] as const).map((v) => (
                <button key={v} type="button" className={planView === v ? 'on' : ''} onClick={() => setPlanView(v)}>
                  {v.toUpperCase()}
                </button>
              ))}
            </span>
          </div>
          {planView === '3d' ? (
            <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
              <Room3D widthM={room.widthM} depthM={room.depthM} layout={layout} sensors={layout.sensors} sensorNodes={sensors} cloud={cloud.data} hits={hits} />
            </Suspense>
          ) : (
            <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} sensorNodes={sensors} hits={hits} />
          )}
        </section>
        <section className={`card detect-result ${verdict === 'ok' ? 'ok' : verdict === 'wrong' ? 'wrong' : ''}`}>
          {!result ? (
            <>
              <b className="detect-title">{running ? '테스트 기기를 찾는 중…' : '테스트 기기를 좌석에 두고 시작하세요'}</b>
              <p className="muted">{running ? `${elapsed}초 · 센서가 신호를 모으고 있어요` : '수험생 입실 전에, 감독관 휴대폰 하나로 해요.'}</p>
              <button type="button" className="btn btn-primary btn-block" disabled={running} onClick={start}>
                {running ? '찾는 중…' : '탐지 시험 시작'}
              </button>
            </>
          ) : (
            <>
              <b className="detect-title">
                {verdict === 'ok' ? '✓ 정상적으로 탐지됐어요' : verdict === 'wrong' ? '! 다른 자리로 표시됐어요' : '테스트 기기를 찾았어요'}
              </b>
              <div className="kv">
                <span>화면 표시</span>
                <span>{result.seatLabel ? `${result.seatLabel}번 좌석 주변 · 가능성 ${result.likelihood}` : '위치를 좁히지 못했어요'}</span>
              </div>
              <div className="kv">
                <span>걸린 시간</span>
                <span>{result.elapsedSec}초</span>
              </div>
              <div className="kv">
                <span>참여 센서</span>
                <span>{result.sensorNames.join('·')}</span>
              </div>
              {verdict === null && (
                <>
                  <p className="detect-q">
                    실제로 둔 자리와 같나요?
                  </p>
                  <div className="detect-verdict">
                    <button type="button" className="btn" onClick={() => setVerdict('wrong')}>
                      달라요
                    </button>
                    <button type="button" className="btn btn-primary" onClick={() => setVerdict('ok')}>
                      맞아요
                    </button>
                  </div>
                </>
              )}
              {verdict === 'ok' && <p className="muted">테스트 기기는 시험 시작 전에 꼭 회수하세요. 시연·리허설 때도 이 단계로 동작을 먼저 확인해요.</p>}
              {verdict === 'wrong' && (
                <p className="muted">
                  센서 위치가 실제와 다르면 위치가 틀어져요. <Link to="/setup/placement">센서·구역 지정</Link>에서 위치를 확인한 뒤 다시 시험해 주세요.
                </p>
              )}
              {verdict !== null && (
                <button type="button" className="btn btn-block" onClick={start}>
                  다시 시험
                </button>
              )}
            </>
          )}
          {error && <p className="error-text">{error}</p>}
        </section>
      </div>
      <div className="actions">
        <button type="button" className="btn" onClick={() => navigate('/setup/baseline')}>
          ← 이전
        </button>
        <div className="right">
          {/* 위치가 맞게 뜬 것을 확인해야 "완료"라고 부른다. 그 전에는 그냥 홈으로 나갈 수만 있다 */}
          {verdict !== 'ok' && !running && <p className="muted" style={{ margin: 0, fontSize: 13 }}>위치가 맞게 뜨면 점검을 완료할 수 있어요</p>}
          {verdict === 'ok' ? (
            <button type="button" className="btn btn-primary" onClick={() => navigate('/')}>
              점검 완료 · 홈으로
            </button>
          ) : (
            <button type="button" className="btn" disabled={running} onClick={() => navigate('/')}>
              홈으로
            </button>
          )}
        </div>
      </div>
    </Page>
  );
}
