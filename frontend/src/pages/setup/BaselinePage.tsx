import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type BaselineState, type BaselineType, type NewSignal, type Unsubscribe } from '../../api';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupSteps } from '../../components/SetupSteps';
import { SetupHead } from '../../components/Stepper';
import { ErrorState, Modal } from '../../components/ui';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './baseline.css';

const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
const hms = (iso: string) => (iso ? new Date(iso).toTimeString().slice(0, 8) : '');
/** 예외 등록 사유 선택지. 'other' 는 상세 사유를 직접 받고, 나머지는 label 을 사유 문자열로 보낸다 */
const ALLOW_REASONS = [
  { id: 'school', label: '학교 공용 장비' },
  { id: 'nearby', label: '옆 교실 · 복도에서 들어오는 신호' },
  { id: 'other', label: '기타 · 직접 입력' },
] as const;
type AllowReasonId = (typeof ALLOW_REASONS)[number]['id'];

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
  const [pending, setPending] = useState<'allow' | 'complete' | null>(null);
  const [restartOpen, setRestartOpen] = useState(false);
  const stopRef = useRef<Unsubscribe | null>(null);

  useEffect(() => {
    if (initial.data) setState(initial.data);
  }, [initial.data]);
  // 화면을 떠나면 진행 중인 측정 구독을 끊는다
  useEffect(() => () => stopRef.current?.(), []);

  const start = (type: BaselineType) => {
    if (!state || running || pending) return;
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
      setAllowing(null);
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

  // API가 받는 사유 문자열만 전달한다. 적용 범위·수거 기록은 별도 계약이 없어 추가하지 않는다.
  const [allowing, setAllowing] = useState<NewSignal | null>(null);
  const [reasonChoice, setReasonChoice] = useState<AllowReasonId | null>(null);
  const [allowReason, setAllowReason] = useState('');
  const [allowError, setAllowError] = useState<string | null>(null);
  const selectedReason = reasonChoice === 'other' ? allowReason.trim() : (ALLOW_REASONS.find((r) => r.id === reasonChoice)?.label ?? '');
  const closeAllow = () => {
    if (pending) return;
    setAllowing(null);
    setAllowError(null);
  };
  const allow = async () => {
    if (!allowing || !selectedReason || pending || running) return;
    setPending('allow');
    setAllowError(null);
    try {
      setState(await api.allowDevice(allowing.shortIdentifier, selectedReason));
      setAllowing(null);
      setAllowReason('');
    } catch (err) {
      setAllowError(errorMessage(err));
    } finally {
      setPending(null);
    }
  };

  const complete = async () => {
    if (pending || running) return;
    setPending('complete');
    setError(null);
    try {
      await api.completeBaseline();
      navigate('/');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPending(null);
    }
  };

  const room = home.data?.room;
  const layout = home.data?.layout;
  if (!state || !room || !layout)
    return (
      <Page crumbs={['감독관', '기준선 측정']} className="baseline-page">
        <SetupHead step={4} title="기준선 측정" roomName={room?.name} done={home.data && !room ? 0 : undefined} />
        {initial.error || home.error ? (
          <ErrorState message={initial.error ?? home.error!} onRetry={() => { void initial.reload(); void home.reload(); }} />
        ) : home.data && (!room || !layout) ? (
          <div className="card center-msg">
            교실 영상을 먼저 등록해 주세요.
            <div className="baseline-empty-action">
              <Link to="/setup/room" className="btn btn-primary">영상 등록하기 →</Link>
            </div>
          </div>
        ) : <p className="muted" role="status">불러오는 중…</p>}
      </Page>
    );

  const { empty, afterEntry, newSignals, envSignals, durationSec } = state;
  const measuring = running !== null;
  const busy = measuring || pending !== null;
  const canComplete = afterEntry.status === 'done' && newSignals.length === 0 && !busy;
  const progress = durationSec > 0 ? Math.min(100, Math.max(0, elapsed / durationSec * 100)) : 0;
  const envByCategory = envSignals.reduce<Record<string, number>>((acc, s) => ({ ...acc, [s.category]: (acc[s.category] ?? 0) + 1 }), {});
  const hits: FloorHit[] = newSignals.flatMap((s, i) => {
    const seat = layout.seats.find((x) => x.label === s.nearSeatLabel);
    return seat ? [{ no: i + 1, xM: seat.posXM, yM: seat.posYM }] : [];
  });
  // 1단계가 끝난 뒤 결과 카드 요약. 2단계 대기·측정 중·확인 필요·완료를 구분한다
  const summaryText = `빈 교실 측정 완료 · ${
    afterEntry.status === 'idle'
      ? '입실·수거 후 확인 대기'
      : afterEntry.status === 'measuring'
        ? '입실·수거 후 확인 측정 중'
        : newSignals.length > 0
          ? `입실·수거 후 확인 · 확인 필요 ${newSignals.length}건`
          : '입실·수거 후 확인 완료'
  }`;
  const stageText = (status: string) => status === 'done' ? '완료' : status === 'measuring' ? '측정 중' : '대기';
  const title = measuring
    ? '교실의 신호를 측정하고 있어요'
    : empty.status !== 'done'
      ? '빈 교실의 신호를 먼저 측정해 주세요'
      : afterEntry.status === 'idle'
        ? '입실·수거 후 신호를 확인해 주세요'
        : newSignals.length > 0
          ? `확인이 필요한 신호 ${newSignals.length}건`
          : '새로 감지된 신호가 없어요';

  return (
    <Page crumbs={['감독관', '기준선 측정']} className="baseline-page">
      <header className="setup-heading baseline-heading">
        {/* 고사실 등록과 같은 단계 표시. 시험 준비 03 센서·구역 지정 → 04 센서 연결 → 05 기준선 측정 */}
        <SetupSteps current="baseline" />
        <h1>기준선 측정</h1>
        <p>{measuring ? '시험 전 교실의 신호를 측정하고 있어요.' : '시험 전 교실에 원래 있던 신호를 확인해요'}</p>
      </header>

      <div className="baseline-grid">
        <section className={`card baseline-main ${measuring ? 'is-measuring' : ''}`} aria-busy={busy}>
          <h2 className="baseline-card-title" aria-live="polite">{title}</h2>
          {measuring ? (
            <div className="baseline-measurement">
              <p className="baseline-hint">측정이 끝날 때까지 잠시 기다려 주세요.</p>
              <div className="baseline-notice">
                <span>측정하는 동안</span>
                <b>{running === 'empty' ? '휴대폰 등 개인 기기를 교실 밖에 두세요.' : '입실과 기기 수거가 끝난 상태를 유지해 주세요.'}</b>
              </div>
              <div className="baseline-progress">
                <span>{running === 'empty' ? '1단계 · 빈 교실 측정' : '2단계 · 입실·수거 후 확인'}</span>
                <b>{mmss(elapsed)} <small>/ {mmss(durationSec)}</small></b>
                <div role="progressbar" aria-label="기준선 측정 진행률" aria-valuenow={Math.round(progress)} aria-valuemin={0} aria-valuemax={100}>
                  <div style={{ width: `${progress}%` }} />
                </div>
              </div>
              <p className="baseline-hint">측정이 완료되면 확인할 신호를 보여드려요.</p>
            </div>
          ) : empty.status !== 'done' ? (
            <div className="baseline-intro">
              <p>수험생 입실 전, 빈 교실에서 주변 공유기·비콘 등 환경 신호를 학습해요.</p>
              <div className="baseline-notice">
                <span>측정 전 확인</span>
                <b>휴대폰 등 개인 기기는 교실 밖에 두세요.</b>
              </div>
              <button className="btn btn-primary" disabled={busy} onClick={() => start('empty')}>빈 교실 측정 시작</button>
            </div>
          ) : (
            <div className="baseline-result">
              <div className="baseline-summary">
                <b>{summaryText}</b>
                <p>입실 전 환경 신호 {empty.envCount}개 기록{empty.measuredAt ? ` · ${empty.measuredAt}` : ''}</p>
              </div>
              {afterEntry.status === 'idle' && (
                <div className="baseline-entry">
                  <p>수험생 입실과 기기 수거가 끝나면 2단계를 측정하세요.</p>
                  <button className="btn btn-primary" disabled={busy} onClick={() => start('after_entry')}>입실 후 확인 시작</button>
                </div>
              )}
              {newSignals.map((signal, i) => (
                <div className="baseline-signal" key={signal.shortIdentifier}>
                  <span className="baseline-signal-icon"><SignalIcon type={signal.signalType} /></span>
                  <div className="baseline-signal-info">
                    <b><span className="baseline-signal-no">{i + 1}</span>{signal.label}</b>
                    <span>{signal.areaHint}{signal.nearSeatLabel ? ` · ${signal.nearSeatLabel} 주변 추정` : ''}</span>
                    <small>{signal.rssi} dBm · {signal.pattern} · {hms(signal.firstSeenAt)}</small>
                  </div>
                  <div className="baseline-signal-actions">
                    <span className="badge badge-red">수거 필요</span>
                    <button className="btn btn-sm" disabled={busy} onClick={() => {
                      setAllowing(signal);
                      setReasonChoice(null);
                      setAllowReason('');
                      setAllowError(null);
                    }}>예외 등록<span className="sr-only"> · {signal.label}</span></button>
                  </div>
                </div>
              ))}
              {afterEntry.status === 'done' && newSignals.length === 0 && (
                <div className="baseline-clear" role="status">
                  <b>{state.completed ? '기준선 점검을 완료했어요' : '점검을 완료할 수 있어요'}</b>
                  <p>입실·수거 후 확인까지 마쳤어요. 점검 완료를 누르면 홈으로 이동해요.</p>
                </div>
              )}
              <div className="baseline-env">
                <button className="link" aria-expanded={showEnv} aria-controls="baseline-env-list" onClick={() => setShowEnv((v) => !v)}>
                  기존 환경 신호 {envSignals.length}개 · {showEnv ? '접기' : '자세히 보기'}
                </button>
                {showEnv && (
                  <div id="baseline-env-list">
                    <p className="baseline-hint">빈 교실에서 기록한 환경 신호는 자동 제외돼요.</p>
                    <p className="baseline-env-categories">{Object.entries(envByCategory).map(([k, v]) => <span key={k}>{k} {v}개</span>)}</p>
                    <ul>{envSignals.map((signal) => (
                      <li key={signal.shortIdentifier}>{signal.signalType === 'ble' ? 'BLE' : 'Wi-Fi'} · {signal.shortIdentifier} · {signal.rssiAvg} dBm</li>
                    ))}</ul>
                  </div>
                )}
              </div>
              {afterEntry.status !== 'idle' && (
                <p className="baseline-hint">{newSignals.length > 0 ? '해당 위치의 기기를 수거한 뒤 다시 측정하세요. 허용할 기기는 사유를 입력해 예외로 등록할 수 있어요.' : '필요하면 입실·수거 후 신호를 다시 측정할 수 있어요.'}</p>
              )}
            </div>
          )}
        </section>

        <aside className="baseline-aside" aria-label="고사실 미리보기와 측정 안내">
          {measuring ? (
            <section className="card baseline-help">
              <h2 className="baseline-card-title">측정이 멈춘 것 같나요?</h2>
              <p>잠시 기다려도 바뀌지 않으면<br />운영팀에 도움을 요청해 주세요.</p>
              <p className="baseline-hint">시험장에 안내된 운영팀 연락처를 이용해 주세요.</p>
            </section>
          ) : (
            <section className="card baseline-preview">
              <h2 className="baseline-card-title">미리보기 <span>{room.name} · 좌석 {layout.seats.length}개</span></h2>
              <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} hits={hits} compact />
              <p className="baseline-hint">위치는 추정 정보예요. 실제 위치를 함께 확인해 주세요.</p>
            </section>
          )}
          <section className="card baseline-stages">
            <h2 className="baseline-card-title">측정 단계</h2>
            <ol>
              <li className={empty.status === 'done' ? 'is-done' : ''}>1　빈 교실 신호 측정 <span>· {stageText(empty.status)}</span></li>
              <li className={afterEntry.status === 'done' && !newSignals.length ? 'is-done' : ''}>2　입실·수거 후 신호 확인 <span>· {afterEntry.status === 'done' && newSignals.length ? '확인 필요' : stageText(afterEntry.status)}</span></li>
            </ol>
            <p className="baseline-hint">{empty.status !== 'done' ? '빈 교실 측정 후 입실·수거 후 확인을 진행해요.' : '새로 감지된 신호가 0이 되면 점검을 완료할 수 있어요.'}</p>
            {empty.status === 'done' && afterEntry.status !== 'idle' && (
              <button className="btn" disabled={busy} onClick={() => start('after_entry')}>{running === 'after_entry' ? '측정 중…' : '다시 측정'}</button>
            )}
          </section>
        </aside>
      </div>

      {error && <p className="error-text" role="alert">{error}</p>}
      <div className="actions baseline-actions">
        <div className="baseline-back-actions">
          <button type="button" className="btn" disabled={busy} onClick={() => navigate('/setup/sensors')}>← 이전 · 센서 연결</button>
          {empty.status === 'done' && (
            <button className="link" disabled={busy} onClick={() => setRestartOpen(true)}>빈 교실 측정 다시 하기</button>
          )}
        </div>
        <div className="right">
          <p className="baseline-hint">{measuring ? '측정이 끝날 때까지 기다려 주세요.' : canComplete ? '확인한 내용을 점검 완료로 저장해 주세요.' : '두 단계 측정과 신호 확인을 마치면 완료할 수 있어요.'}</p>
          <button className="btn btn-primary" disabled={!canComplete} onClick={complete}>{pending === 'complete' ? '저장 중…' : '점검 완료 · 홈으로'}</button>
        </div>
      </div>

      <Modal open={allowing !== null} title="신호를 예외로 등록할까요?" className="baseline-modal" onClose={closeAllow} actions={<>
        <button className="btn" disabled={pending !== null} onClick={closeAllow}>취소</button>
        <button className="btn btn-primary" disabled={!selectedReason || busy} onClick={allow}>{pending === 'allow' ? '등록 중…' : '예외 등록'}</button>
      </>}>
        <p>{allowing?.label} · {allowing?.shortIdentifier}</p>
        <p>허용할 기기인지 확인하고 제외 사유를 선택해 주세요.</p>
        <fieldset className="baseline-reasons" disabled={pending !== null}>
          <legend className="sr-only">예외 등록 사유</legend>
          {ALLOW_REASONS.map((reason) => (
            <label key={reason.id} className={reasonChoice === reason.id ? 'is-selected' : ''}>
              <input type="radio" name="baseline-allow-reason" value={reason.id} checked={reasonChoice === reason.id} onChange={() => { setReasonChoice(reason.id); setAllowError(null); }} />
              {reason.label}
            </label>
          ))}
          {reasonChoice === 'other' && (
            <label className="field baseline-other-reason">상세 사유
              {/* '기타'를 고르면 입력칸이 새로 생기므로 바로 입력할 수 있게 포커스를 옮긴다 */}
              <input autoFocus value={allowReason} onChange={(e) => { setAllowReason(e.target.value); setAllowError(null); }} placeholder="예: 감독관 무전기, 의료기기" />
            </label>
          )}
        </fieldset>
        {allowError && <p className="error-text" role="alert">{allowError}</p>}
      </Modal>
      <Modal open={restartOpen} title="빈 교실 측정부터 다시 할까요?" className="baseline-modal" onClose={() => setRestartOpen(false)} actions={<>
        <button className="btn" onClick={() => setRestartOpen(false)}>취소</button>
        <button className="btn btn-primary" disabled={busy} onClick={() => { setRestartOpen(false); start('empty'); }}>다시 측정</button>
      </>}>
        <p>환경 신호와 입실·수거 후 확인 결과, 예외 등록을 초기화하고 다시 측정해요.</p>
        <p>수험생이 입실하기 전, 빈 교실 상태인지 확인해 주세요.</p>
      </Modal>
    </Page>
  );
}
