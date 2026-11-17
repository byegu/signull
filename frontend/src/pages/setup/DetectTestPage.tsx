import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { USE_MOCK, api, type DetectionTestEvent, type Unsubscribe } from '../../api';
import { SERVICE_API } from '../../api/service';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupSteps } from '../../components/SetupSteps';
import { DetectPracticeNotice, DetectPracticeResult } from './DetectPractice';
import { ErrorState } from '../../components/ui';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './detection.css';

// Three.js 는 3D 를 처음 열 때만 불러온다
const Room3D = lazy(() => import('../../components/Room3D').then((m) => ({ default: m.Room3D })));

type Result = Extract<DetectionTestEvent, { type: 'detected' }>;

/**
 * 서비스 API 모드인데 탐지 시험만 목업 api 를 쓰는 경우(dev 배포). 서버 탐지 시험은 아직 501 이라
 * 목업이 4초 뒤 무작위 좌석을 돌려준다. 이때는 연습(목업) 결과로 표시하고 실측은 /live 로 안내한다 (LR-10)
 */
const PRACTICE = SERVICE_API && USE_MOCK;

function DetectTestHead({ running, failed }: { running?: boolean; failed?: boolean }) {
  let description = '센서가 신호를 감지하는지 확인해 주세요';
  if (running) description = '시험 기기의 신호가 감지되는지 확인하고 있어요.';
  if (failed) description = '시험 결과를 확인하고 다시 시험해 주세요.';
  return (
    <header className="setup-heading detection-heading">
      {/* 고사실 등록과 같은 단계 표시. 시험 준비 03 센서·구역 지정 → 04 센서 연결 */}
      <SetupSteps current="sensors" after="준비 완료 후 확인" />
      <h1>탐지 시험</h1>
      <p>{description}</p>
      {PRACTICE && <DetectPracticeNotice />}
      {/* 탐지 시험은 5단계를 모두 마친 뒤의 확인이라 단계 뒤에 현재 위치를 붙인다 */}
    </header>
  );
}

/** B-09b 탐지 시험: 시험 준비를 마친 뒤, 테스트 기기를 두고 위치가 맞게 뜨는지 본다 */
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
  const runRef = useRef(0);
  const [stopped, setStopped] = useState(false);

  // 화면을 떠나면 시험 구독을 해제하고 늦게 도착한 결과를 무시한다.
  useEffect(() => () => {
    runRef.current += 1;
    stopRef.current?.();
  }, []);

  const start = () => {
    if (elapsed !== null) return;
    const run = ++runRef.current;
    stopRef.current?.();
    setStopped(false);
    setError(null);
    setResult(null);
    setVerdict(null);
    setElapsed(0);
    try {
      stopRef.current = api.startDetectionTest((e) => {
        if (run !== runRef.current) return;
        if (e.type === 'progress') setElapsed(e.elapsedSec);
        else {
          setResult(e);
          setElapsed(null);
          stopRef.current?.();
          stopRef.current = null;
        }
      });
    } catch (err) {
      runRef.current += 1;
      stopRef.current = null;
      setElapsed(null);
      setError(errorMessage(err));
    }
  };

  const stop = () => {
    runRef.current += 1;
    stopRef.current?.();
    stopRef.current = null;
    setElapsed(null);
    setStopped(true);
  };

  const room = home.data?.room;
  const layout = home.data?.layout;
  const sensors = home.data?.sensors ?? [];
  if (home.error || !room || !layout) {
    return (
      <Page crumbs={['감독관', '탐지 시험']} className="detection-page">
        <DetectTestHead />
        {home.error ? <ErrorState message={home.error} onRetry={() => void home.reload()} /> : home.data ? (
          <div className="card center-msg">
            <p>교실 영상을 먼저 등록해 주세요.</p>
            <Link to="/setup/room" className="btn btn-primary">영상 등록하기 →</Link>
          </div>
        ) : <p className="muted" role="status">불러오는 중…</p>}
      </Page>
    );
  }

  const running = elapsed !== null;
  const seat = result?.seatLabel ? layout.seats.find((s) => s.label === result.seatLabel) : undefined;
  const hits: FloorHit[] = seat ? [{ no: 1, xM: seat.posXM, yM: seat.posYM }] : [];
  // 좌석 없는 detected 응답은 신호 부재로 단정하지 않고 위치 추정 불가로 안내한다.
  const failed = !!error || (!!result && !result.seatLabel);
  const needsCheck = failed || verdict === 'wrong';
  let resultTitle = PRACTICE ? '연습(목업) 결과가 나왔어요' : '테스트 기기를 찾았어요';
  if (verdict === 'ok') resultTitle = '정상적으로 탐지됐어요';
  if (verdict === 'wrong') resultTitle = '다른 자리로 표시됐어요';
  if (failed) resultTitle = error ? '탐지 시험을 시작하지 못했어요' : '시험 기기의 위치를 좁히지 못했어요';
  // 화면 읽기 프로그램 안내. 상태마다 제목이 새로 그려져도 읽히도록 항상 있는 영역 하나에 문구만 바꿔 넣는다
  let liveText = '';
  if (running) liveText = '탐지 시험 진행 중';
  else if (result || error) liveText = resultTitle;
  else if (stopped) liveText = '시험을 중단했어요';

  return (
    <Page crumbs={['감독관', '탐지 시험']} className="detection-page">
      <DetectTestHead running={running} failed={needsCheck} />
      <div className="detection-grid">
        <section className={`card detection-main ${running ? 'is-running' : ''} ${needsCheck ? 'needs-check' : ''} ${verdict === 'ok' ? 'is-ok' : ''}`}>
          <p className="sr-only" role="status">{liveText}</p>
          {running ? (
            <>
              <h2 className="detection-status">탐지 시험 진행 중</h2>
              <p className="detection-description">시험 기기를 둔 위치에서 잠시 기다려 주세요.</p>
              <div className="detection-notice">
                <span>측정하는 동안</span>
                <b>시험 기기를 둔 자리에서 옮기지 마세요.</b>
                <p>결과가 나오면 실제로 둔 자리와 비교해 주세요.</p>
              </div>
              <div className="detection-progress">
                <b>신호 감지 여부를 확인하고 있어요.</b>
                <p>결과가 나오면 이 화면에서 확인할 수 있어요.</p>
                <span role="timer" aria-label="탐지 시험 경과 시간">{elapsed}초 경과</span>
              </div>
              <div className="detection-card-actions"><button type="button" className="btn" onClick={stop}>시험 중단</button></div>
            </>
          ) : needsCheck ? (
            <>
              <h2 className="detection-status">{resultTitle}</h2>
              <p className="detection-description">{verdict === 'wrong' ? '화면의 추정 위치와 실제 기기를 둔 자리가 달라요.' : '기기와 센서 상태를 확인한 뒤 다시 시험해 주세요.'}</p>
              {error && <p className="error-text" role="alert">{error}</p>}
              {result && (
                <p className="detection-hint">{PRACTICE && '연습(목업) · '}화면 표시: {result.seatLabel ? `${result.seatLabel}번 좌석 주변 · 가능성 ${result.likelihood}` : '위치 추정 불가'} · {result.elapsedSec}초 · 참여 센서 {result.sensorNames.join(' · ') || '없음'}</p>
              )}
              <div className="detection-notice">
                <b>다음 순서대로 확인해 주세요</b>
                <ol>
                  <li>시험 기기의 전원·블루투스와 위치 확인</li>
                  <li>주변 센서의 전원과 연결 상태 확인</li>
                  {verdict === 'wrong' && <li>센서·구역 지정에서 실제 센서 위치 확인</li>}
                </ol>
              </div>
              <p className="detection-hint">확인한 뒤 다시 시험해 주세요.</p>
              <div className="detection-card-actions">
                <Link to="/setup/sensors" className="btn">센서 연결 확인</Link>
                {verdict === 'wrong' && <Link to="/setup/placement" className="btn">센서·구역 지정</Link>}
                <button type="button" className="btn btn-primary" onClick={start}>다시 시험하기</button>
              </div>
            </>
          ) : result ? (
            <>
              <h2 className="detection-status">{resultTitle}</h2>
              <dl className="detection-facts">
                <div><dt>화면 표시</dt><dd>{PRACTICE && <span className="badge badge-gray">목업</span>} {result.seatLabel}번 좌석 주변 · 가능성 {result.likelihood}</dd></div>
                <div><dt>걸린 시간</dt><dd>{result.elapsedSec}초</dd></div>
                <div><dt>참여 센서</dt><dd>{result.sensorNames.join(' · ') || '없음'}</dd></div>
              </dl>
              {PRACTICE ? <DetectPracticeResult /> : verdict === null ? (
                <>
                  <p className="detection-question">실제로 둔 자리와 같나요?</p>
                  <div className="detection-card-actions">
                    <button type="button" className="btn" onClick={() => setVerdict('wrong')}>달라요</button>
                    <button type="button" className="btn btn-primary" onClick={() => setVerdict('ok')}>맞아요</button>
                  </div>
                </>
              ) : (
                <>
                  <p className="detection-recover">시험을 마친 뒤 기기를 꼭 회수해 주세요.</p>
                  <p className="detection-hint">시연·리허설 때도 이 단계로 동작을 먼저 확인해요.</p>
                  <div className="detection-card-actions"><button type="button" className="btn" onClick={start}>다시 시험</button></div>
                </>
              )}
            </>
          ) : (
            <>
              <h2 className="detection-card-title">탐지 시험</h2>
              <div className="detection-intro">
                <b>시험 기기를 준비해 주세요.</b>
                <p>수험생 입실 전에 감독관 휴대폰 하나로 시험해요. 결과를 확인한 뒤 준비를 마칠 수 있어요.</p>
              </div>
              <ol className="detection-instructions">
                <li>시험 기기의 블루투스를 켜 주세요.</li>
                <li>아무 좌석의 책상 위에 기기를 놓아 주세요.{layout.seats[0] && <span>예: {layout.seats[0].label}번 책상 위</span>}</li>
                <li>화면의 추정 위치가 맞는지 확인해요.</li>
              </ol>
              <p className="detection-recover">시험을 마친 뒤 기기를 꼭 회수해 주세요.</p>
              {stopped && <p className="detection-hint">시험을 중단했어요. 준비되면 다시 시작해 주세요.</p>}
              <div className="detection-card-actions"><button type="button" className="btn btn-primary" onClick={start}>탐지 시험 시작</button></div>
            </>
          )}
        </section>

        <aside className="detection-aside" aria-label="고사실과 시험 안내">
          {failed ? (
            <section className="card detection-help">
              <h2 className="detection-card-title">여전히 확인되지 않나요?</h2>
              <p>문제가 계속되면 고사본부 또는 운영팀에 도움을 요청해 주세요.</p>
              <p className="detection-hint">시험장에 안내된 운영팀 연락처를 이용해 주세요.</p>
            </section>
          ) : (
            <section className="card detection-preview">
              <div className="detection-preview-head">
                <h2 className="detection-card-title">{running ? '시험 기기 위치 확인' : '미리보기'}</h2>
                <div className="seg seg-sm" role="group" aria-label="평면도 보기">
                  {(['2d', '3d'] as const).map((view) => (
                    <button key={view} type="button" className={planView === view ? 'on' : ''} aria-pressed={planView === view} onClick={() => setPlanView(view)}>{view.toUpperCase()}</button>
                  ))}
                </div>
              </div>
              <p className="detection-hint detection-room-name">{room.name} · 좌석 {layout.seats.length}개</p>
              {planView === '3d' ? (
                <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
                  <Room3D widthM={room.widthM} depthM={room.depthM} layout={layout} sensors={layout.sensors} sensorNodes={sensors} cloud={cloud.data} hits={hits} />
                </Suspense>
              ) : <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} sensorNodes={sensors} hits={hits} />}
              <p className="detection-hint detection-plan-note">{PRACTICE ? '연습(목업) 위치예요. 실제 센서 신호로 잡은 위치가 아니에요.' : running ? '결과가 나오면 추정 위치를 표시해요.' : '위치는 추정 정보예요. 기기를 둔 실제 자리와 비교해 주세요.'}</p>
              {cloud.error && planView === '3d' && <p className="detection-hint">점군을 불러오지 못해 배치 모형으로 표시해요.</p>}
            </section>
          )}
        </aside>
      </div>
      <div className="actions detection-actions">
        <button type="button" className="btn" disabled={running} onClick={() => navigate('/setup/sensors')}>← 이전 · 센서 연결</button>
        <div className="right">
          <p className="detection-hint">{running ? '시험을 중단한 뒤 이동할 수 있어요.' : verdict === 'ok' ? '시험 기기를 회수하고 점검을 마쳐 주세요.' : PRACTICE ? '연습 화면이라 점검 완료로 치지 않아요.' : '위치가 맞게 뜨면 점검을 완료할 수 있어요.'}</p>
          <button type="button" className={`btn ${verdict === 'ok' ? 'btn-primary' : ''}`} disabled={running} onClick={() => navigate('/')}>
            {verdict === 'ok' ? '점검 완료 · 홈으로' : '홈으로'}
          </button>
        </div>
      </div>
    </Page>
  );
}
