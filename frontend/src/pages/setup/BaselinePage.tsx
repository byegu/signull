import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type BaselineState, type BaselineType, type NewSignal, type Unsubscribe } from '../../api';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { errorMessage, useAsync } from '../../lib/useAsync';

const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
const hms = (iso: string) => (iso ? new Date(iso).toTimeString().slice(0, 8) : '');

function SignalIcon({ type }: { type: NewSignal['signalType'] }) {
  return type === 'ble' ? (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-label="BLE">
      <path d="m4.5 5 7 6-3.5 3V2l3.5 3-7 6" strokeLinejoin="round" />
    </svg>
  ) : (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-label="Wi-Fi">
      <path d="M2 6.5a9 9 0 0 1 12 0M4.3 9a5.5 5.5 0 0 1 7.4 0M6.6 11.4a2 2 0 0 1 2.8 0" strokeLinecap="round" />
      <circle cx="8" cy="13.4" r=".6" fill="currentColor" />
    </svg>
  );
}

export function BaselinePage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const initial = useAsync(() => api.getBaseline());
  const [state, setState] = useState<BaselineState | null>(null);
  const [running, setRunning] = useState<BaselineType | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [showEnv, setShowEnv] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const stopRef = useRef<Unsubscribe | null>(null);

  useEffect(() => {
    if (initial.data) setState(initial.data);
  }, [initial.data]);
  // 화면을 떠나면 진행 중인 측정 구독을 끊는다
  useEffect(() => () => stopRef.current?.(), []);

  const start = (type: BaselineType) => {
    if (!state) return;
    setError(null);
    setElapsed(0);
    try {
      stopRef.current = api.startBaseline(type, (e) => {
        if (e.type === 'progress') setElapsed(e.elapsedSec);
        if (e.type === 'signal') setState((s) => (s ? { ...s, newSignals: [...s.newSignals, e.signal] } : s));
        if (e.type === 'done') {
          setState(e.state);
          setRunning(null);
          stopRef.current = null;
        }
      });
      setRunning(type);
      setState({
        ...state,
        ...(type === 'empty'
          ? { empty: { ...state.empty, status: 'measuring' }, afterEntry: { status: 'idle', measuredAt: null }, envSignals: [], newSignals: [], completed: false }
          : { afterEntry: { ...state.afterEntry, status: 'measuring' }, newSignals: [], completed: false }),
      });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  // 예외 등록 사유는 브라우저 prompt 대신 신호 줄 안에서 받는다 (prompt 를 막는 환경이 있다)
  const [allowing, setAllowing] = useState<string | null>(null);
  const [allowReason, setAllowReason] = useState('');
  const allow = async (sig: NewSignal) => {
    const reason = allowReason.trim();
    if (!reason) return;
    try {
      setState(await api.allowDevice(sig.shortIdentifier, reason));
      setAllowing(null);
      setAllowReason('');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const complete = async () => {
    try {
      await api.completeBaseline();
      navigate('/');
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const room = home.data?.room;
  const layout = home.data?.layout;
  if (!state || !room || !layout)
    return (
      <Page crumbs={['감독관', '고사실']}>
        <SetupHead step={4} title="기준선 측정" roomName={room?.name} done={home.data && !room ? 0 : undefined} />
        {!initial.error && !home.error && home.data && !room ? (
          <div className="card center-msg">
            고사실 스캔을 먼저 올려 주세요.
            <div style={{ marginTop: 16 }}>
              <Link to="/setup/room" className="btn btn-primary">
                고사실 스캔 가져오기 →
              </Link>
            </div>
          </div>
        ) : (
          <p className="muted">{initial.error ?? home.error ?? '불러오는 중…'}</p>
        )}
      </Page>
    );

  const { empty, afterEntry, newSignals, envSignals, durationSec } = state;
  const measuring = running !== null;
  const shownElapsed = measuring ? elapsed : afterEntry.status === 'done' || empty.status === 'done' ? durationSec : 0;
  const canComplete = afterEntry.status === 'done' && newSignals.length === 0 && !measuring;
  const envByCategory = envSignals.reduce<Record<string, number>>((acc, s) => ({ ...acc, [s.category]: (acc[s.category] ?? 0) + 1 }), {});
  const hits: FloorHit[] = newSignals.flatMap((s, i) => {
    const seat = layout.seats.find((x) => x.label === s.nearSeatLabel);
    return seat ? [{ no: i + 1, xM: seat.posXM, yM: seat.posYM }] : [];
  });

  const stageBadge = (status: string, doneText = '완료') =>
    status === 'done' ? <span className="badge badge-green">{doneText}</span> : status === 'measuring' ? <span className="badge badge-orange">측정 중</span> : <span className="badge badge-gray">대기</span>;

  return (
    <Page crumbs={['감독관', '고사실', room.name]}>
      <SetupHead step={4} title="기준선 측정" roomName={room.name} />

      <section className="card stage-bar">
        <div className="stage">
          <span className={`stage-no ${empty.status === 'done' ? 'done' : empty.status === 'measuring' ? 'active' : 'todo'}`}>{empty.status === 'done' ? '✓' : 1}</span>
          <div>
            <b>
              빈 교실 측정 {stageBadge(empty.status)}
            </b>
            <span>{empty.status === 'done' ? `${empty.measuredAt} · 입실 전 · 환경 신호 ${empty.envCount}개 학습` : '08:00 · 입실 전 · 주변 공유기·비콘 학습'}</span>
          </div>
        </div>
        <span className="muted" aria-hidden>
          →
        </span>
        <div className="stage">
          <span className={`stage-no ${afterEntry.status === 'done' ? 'done' : afterEntry.status === 'measuring' ? 'active' : 'todo'}`}>{afterEntry.status === 'done' ? '✓' : 2}</span>
          <div>
            <b>
              입실 · 수거 후 확인 {stageBadge(afterEntry.status)}
            </b>
            <span>{afterEntry.status === 'done' ? `${afterEntry.measuredAt} · 1단계와 비교 완료` : '시작 직전 · 1단계와 비교'}</span>
          </div>
        </div>
        <div className="timer">
          <b>{mmss(shownElapsed)}</b> <span>/ {mmss(durationSec)}</span>
          <div className="bar">
            <div style={{ width: `${(shownElapsed / durationSec) * 100}%` }} />
          </div>
        </div>
      </section>

      {empty.status !== 'done' ? (
        <section className="card center-msg">
          <p style={{ margin: '0 0 16px' }}>수험생 입실 전, 빈 교실에서 주변 신호를 학습해요. 측정 중에는 휴대폰 등 개인 기기를 교실 밖에 두세요.</p>
          <button className="btn btn-primary" disabled={measuring} onClick={() => start('empty')}>
            {measuring ? '측정 중…' : '빈 교실 측정 시작'}
          </button>
        </section>
      ) : (
        <div className="grid-main">
          <section className={`card signal-card ${afterEntry.status === 'done' && newSignals.length === 0 ? 'clear' : ''}`}>
            <div className="signal-head">
              <b>
                새로 감지된 신호 <span className="count">{newSignals.length}</span>
              </b>
              <span className="muted" style={{ fontSize: 12 }}>
                1단계에는 없던 신호예요
              </span>
            </div>
            {afterEntry.status === 'idle' && (
              <div className="center-msg" style={{ padding: 30 }}>
                <p style={{ margin: '0 0 16px' }}>수험생 입실과 기기 수거가 끝나면 2단계를 측정하세요.</p>
                <button className="btn btn-primary" onClick={() => start('after_entry')}>
                  입실 후 확인 시작
                </button>
              </div>
            )}
            {afterEntry.status === 'measuring' && newSignals.length === 0 && <p className="muted">측정 중이에요. 새 신호가 보이면 바로 여기에 나타나요.</p>}
            {newSignals.map((s, i) => (
              <div className="signal" key={s.shortIdentifier}>
                <span className="signal-ic">
                  <SignalIcon type={s.signalType} />
                </span>
                <div className="signal-name">
                  <span style={{ color: 'var(--red)', marginRight: 6 }}>{'①②③④⑤⑥⑦⑧⑨'[i] ?? i + 1}</span>
                  {s.label}
                  <small>
                    {s.rssi} dBm · {s.pattern} · {hms(s.firstSeenAt)}
                  </small>
                </div>
                <div className="signal-pos">
                  <small>위치 추정</small>
                  {s.areaHint}
                  {s.nearSeatLabel ? ` · ${s.nearSeatLabel} 주변` : ''}
                </div>
                <div className="signal-actions">
                  <span className="badge badge-red">수거 필요</span>
                  {allowing !== s.shortIdentifier && (
                    <button
                      className="link"
                      style={{ fontSize: 11 }}
                      onClick={() => {
                        setAllowing(s.shortIdentifier);
                        setAllowReason('');
                      }}
                    >
                      예외 등록
                    </button>
                  )}
                </div>
                {allowing === s.shortIdentifier && (
                  <form
                    style={{ gridColumn: '1 / -1', display: 'flex', gap: 8, alignItems: 'center', justifyContent: 'flex-end' }}
                    onSubmit={(e) => {
                      e.preventDefault();
                      allow(s);
                    }}
                  >
                    <span className="muted" style={{ fontSize: 12 }}>
                      허용 기기로 등록할 사유
                    </span>
                    <input
                      value={allowReason}
                      onChange={(e) => setAllowReason(e.target.value)}
                      placeholder="예: 감독관 무전기, 의료기기"
                      aria-label={`${s.label} 예외 등록 사유`}
                      autoFocus
                      style={{ flex: '0 1 220px', padding: '5px 8px', border: '1px solid var(--line)', borderRadius: 6, fontSize: 12 }}
                    />
                    <button className="btn btn-sm" disabled={!allowReason.trim()}>
                      등록
                    </button>
                    <button type="button" className="link" style={{ fontSize: 12 }} onClick={() => setAllowing(null)}>
                      취소
                    </button>
                  </form>
                )}
              </div>
            ))}
            {afterEntry.status === 'done' && newSignals.length === 0 && <p style={{ margin: 0, color: 'var(--green)' }}>새로 감지된 신호가 없어요. 점검을 완료할 수 있어요.</p>}
            {afterEntry.status !== 'idle' && (
              <div className="signal-foot" style={{ marginTop: 8 }}>
                {newSignals.length > 0 ? '해당 위치의 기기를 수거한 뒤 2단계를 다시 측정하세요.' : '필요하면 2단계를 다시 측정할 수 있어요.'}
                <button className="btn btn-sm" disabled={measuring} onClick={() => start('after_entry')}>
                  {afterEntry.status === 'measuring' ? '측정 중…' : '다시 측정'}
                </button>
              </div>
            )}
          </section>
          <section className="card">
            <p className="card-label">
              위치 추정 <span>2차 예정 · 목업 표시</span>
            </p>
            <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} hits={hits} compact />
          </section>
        </div>
      )}

      {empty.status === 'done' && (
        <section className="card" style={{ padding: 0 }}>
          <div className="env-bar">
            <b>환경 신호 {envSignals.length}개</b>
            <span className="badge badge-blue">자동 제외</span>
            {Object.entries(envByCategory).map(([k, v]) => (
              <span key={k}>
                {k} {v}
              </span>
            ))}
            <button className="link" style={{ marginLeft: 'auto', fontSize: 13 }} onClick={() => setShowEnv((v) => !v)}>
              {showEnv ? '접기 ⌃' : '펼치기 ⌄'}
            </button>
          </div>
          {showEnv && (
            <div className="env-list">
              {envSignals.map((s) => (
                <span key={s.shortIdentifier}>
                  {s.signalType === 'ble' ? 'BLE' : 'Wi-Fi'} · {s.shortIdentifier} · {s.rssiAvg} dBm
                </span>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="actions">
        <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
          <button type="button" className="btn" onClick={() => navigate('/setup/placement')}>
            ← 이전
          </button>
          {empty.status === 'done' && !measuring && (
            <button className="link" style={{ fontSize: 13 }} onClick={() => confirm('빈 교실 측정부터 다시 할까요?') && start('empty')}>
              빈 교실 측정 다시 하기
            </button>
          )}
        </div>
        <div className="right">
          {error && <p className="error-text">{error}</p>}
          {!canComplete && !error && empty.status === 'done' && !measuring && (
            <p className="error-text">● {afterEntry.status !== 'done' ? '입실 후 확인(2단계)을 마치면 점검을 완료할 수 있어요' : '새로 감지된 신호가 0이 되면 점검을 완료할 수 있어요'}</p>
          )}
          <button className="btn btn-primary" disabled={!canComplete} onClick={complete}>
            점검 완료 · 홈으로
          </button>
        </div>
      </div>
    </Page>
  );
}
