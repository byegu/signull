import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type BaselineState, type BaselineType, type NewSignal, type SensorNode, type Unsubscribe } from '../../api';
import { pollUsedRoomSensors } from '../../api/placementSync';
import { isServerProctor, loadProctorWorkspace } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupSteps } from '../../components/SetupSteps';
import { SetupHead } from '../../components/Stepper';
import { ErrorState, Modal } from '../../components/ui';
import { usedSensors } from '../../lib/sensorUse';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './baseline.css';

const mmss = (sec: number) => `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
const hms = (iso: string) => (iso ? new Date(iso).toTimeString().slice(0, 8) : '');
/** 측정 시간 안내. 1분 이상이면 분, 아니면 초 */
const about = (sec: number) => (sec >= 60 ? `약 ${Math.round(sec / 60)}분` : `약 ${sec}초`);
/** 진행 시간이 이만큼 바뀌지 않으면 "측정이 멈춘 것 같나요?" 안내를 띄운다 */
const STALL_SEC = 10;
/** 예외 등록 사유 선택지. 'other' 는 상세 사유를 직접 받고, 나머지는 label 을 사유 문자열로 보낸다 */
const ALLOW_REASONS = [
  { id: 'school', label: '학교 공용 장비' },
  { id: 'nearby', label: '옆 교실 · 복도에서 들어오는 신호' },
  { id: 'other', label: '기타 · 직접 입력' },
] as const;
type AllowReasonId = (typeof ALLOW_REASONS)[number]['id'];
/** 감독관에게 보이는 기기 종류. 신호 세기·식별자 같은 값은 상세에만 둔다 */
const KIND = { ble: '블루투스 기기', wifi: 'Wi-Fi 기기' } as const;

function SignalIcon({ type }: { type: NewSignal['signalType'] }) {
  return type === 'ble' ? (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-label="블루투스">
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
  // 마지막으로 진행 시간이 바뀐 때. 오래 그대로면 측정이 멈춘 것으로 보고 도움말을 띄운다
  const [progressAt, setProgressAt] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const [showEnv, setShowEnv] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<'allow' | 'complete' | null>(null);
  const [restartOpen, setRestartOpen] = useState(false);
  // 신호 목록에서 고르거나 가리킨 번호. 평면도의 같은 번호를 강조한다
  const [focusNo, setFocusNo] = useState<number | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const stopRef = useRef<Unsubscribe | null>(null);

  // 측정 전 센서 연결 상태. 서버 감독관은 서버 센서(사용 안 함 제외), 목업은 배치에 등록한 목업 센서
  const { user } = useAuth();
  const managed = isServerProctor(user);
  const workspace = useAsync(() => (managed ? loadProctorWorkspace() : Promise.resolve(null)));
  const [serverSensors, setServerSensors] = useState<SensorNode[] | null>(null);
  const serverRoomId = workspace.data?.serverRoom.roomId;
  useEffect(() => {
    if (!serverRoomId) return;
    return pollUsedRoomSensors(serverRoomId, setServerSensors, () => undefined, 3000);
  }, [serverRoomId]);

  useEffect(() => {
    if (initial.data) setState(initial.data);
  }, [initial.data]);
  // 화면을 떠나면 진행 중인 측정 구독을 끊는다
  useEffect(() => () => stopRef.current?.(), []);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);

  const start = (type: BaselineType) => {
    if (!state || running || pending) return;
    setError(null);
    setElapsed(0);
    setProgressAt(Date.now());
    setFocusNo(null);
    try {
      stopRef.current = api.startBaseline(type, (e) => {
        if (e.type === 'progress') {
          setElapsed(e.elapsedSec);
          setProgressAt(Date.now());
        }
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
  const stalled = measuring && now - progressAt > STALL_SEC * 1000;
  const envByCategory = envSignals.reduce<Record<string, number>>((acc, s) => ({ ...acc, [s.category]: (acc[s.category] ?? 0) + 1 }), {});
  const hits: FloorHit[] = newSignals.flatMap((s, i) => {
    const seat = layout.seats.find((x) => x.label === s.nearSeatLabel);
    return seat ? [{ no: i + 1, xM: seat.posXM, yM: seat.posYM }] : [];
  });

  // 측정 전에 보여 줄 센서 연결 상태
  const sensors = managed ? serverSensors : usedSensors(home.data?.sensors ?? [], layout);
  const sensorOnline = sensors?.filter((s) => s.status === 'online').length ?? 0;
  // 이름이 같은 센서는 (2)·(3)을 붙여 구분한다 (센서 연결 화면과 같다)
  const seen = new Map<string, number>();
  const sensorLabel = (s: SensorNode) => {
    const k = (seen.get(s.name) ?? 0) + 1;
    seen.set(s.name, k);
    return k > 1 ? `${s.name} (${k})` : s.name;
  };
  const sensorMissing = sensors ? sensors.map((s) => ({ s, name: sensorLabel(s) })).filter(({ s }) => s.status !== 'online' && !s.excluded).map(({ name }) => name) : [];
  const sensorLine = sensors && (
    <p className={`baseline-sensors ${sensorMissing.length ? 'is-warn' : 'is-ok'}`} role="status">
      센서 {sensorOnline} / {sensors.length} 연결됨
      {sensorMissing.length > 0 && (
        <>
          {' '}· {sensorMissing.join('·')} 응답 없음. 측정 결과가 부정확할 수 있으니 이전 단계(센서 연결)에서 확인해 주세요.
        </>
      )}
    </p>
  );

  // 이번에 확인할 교시. 입실 후 확인은 교시마다 시작 전에 한다.
  // 기준선 상태의 교시가 실제 교시(1교시~)가 아니면(0 = 아침 기준선) 아직 시작하지 않은 첫 교시, 없으면 첫 교시
  const classes = (home.data?.periods ?? []).filter((p) => p.periodNo > 0);
  const hhmm = new Date().toTimeString().slice(0, 5);
  const period = classes.find((p) => p.periodNo === state.periodNo) ?? classes.find((p) => p.startAt > hhmm) ?? classes[0];
  const periodName = period ? `${period.periodNo}교시 ${period.subject} · ${period.startAt} 시작` : '다음 교시 시작 전';
  const stage2 = period ? `${period.periodNo}교시 입실 후 확인` : '입실 후 확인';
  const stageText = (status: string) => (status === 'done' ? '완료' : status === 'measuring' ? '측정 중' : '대기');

  const title = measuring
    ? running === 'empty' ? '빈 교실의 신호를 기록하고 있어요' : '입실 후 새 신호를 확인하고 있어요'
    : empty.status !== 'done'
      ? '빈 교실의 신호를 먼저 기록해 주세요'
      : afterEntry.status === 'idle'
        ? '입실·수거가 끝나면 확인을 시작해 주세요'
        : newSignals.length > 0
          ? `새로 감지된 기기 ${newSignals.length}대를 확인해 주세요`
          : '새로 감지된 기기가 없어요';

  return (
    <Page crumbs={['감독관', '기준선 측정']} className="baseline-page">
      <header className="setup-heading baseline-heading">
        {/* 고사실 등록과 같은 단계 표시. 시험 준비 03 센서·구역 지정 → 04 센서 연결 → 05 기준선 측정 */}
        {/* 05 기준선은 흐름에서 숨겨져 있어 단계 뒤에 붙여 보여 준다 (주소로만 들어온다) */}
        <SetupSteps current="sensors" after="기준선 측정" />
        <h1>기준선 측정</h1>
        <p>시험 전 교실에 원래 있던 신호를 기록하고, 입실 뒤 새로 생긴 기기를 찾아요.</p>
      </header>

      <div className="baseline-grid">
        <section className={`card baseline-main ${measuring ? 'is-measuring' : ''}`} aria-busy={busy}>
          {/* 진행 단계는 여기 한 곳에서. 빈 교실 기록은 하루 한 번, 입실 후 확인은 교시마다 */}
          <ol className="baseline-steps" aria-label="기준선 측정 단계">
            <li className={`is-${empty.status}`}>
              <span className="baseline-step-no">1</span>
              <span>
                빈 교실 기록 <small>{stageText(empty.status)}{empty.status === 'done' && empty.measuredAt ? ` · ${empty.measuredAt}` : ''}</small>
              </span>
              {empty.status === 'done' && (
                <button type="button" className="baseline-text-btn" disabled={busy} onClick={() => setRestartOpen(true)}>
                  다시 기록
                </button>
              )}
            </li>
            <li className={`is-${afterEntry.status === 'done' && newSignals.length ? 'warn' : afterEntry.status}`}>
              <span className="baseline-step-no">2</span>
              <span>
                {stage2} <small>{afterEntry.status === 'done' && newSignals.length ? '확인 필요' : stageText(afterEntry.status)}</small>
              </span>
            </li>
          </ol>

          <h2 className="baseline-card-title" aria-live="polite">{title}</h2>

          {measuring ? (
            <div className="baseline-measurement">
              <div className="baseline-notice">
                <span>측정하는 동안</span>
                <b>{running === 'empty' ? '휴대폰 등 개인 기기를 교실 밖에 두세요.' : '입실과 기기 수거가 끝난 상태를 유지해 주세요.'}</b>
              </div>
              <div className="baseline-progress">
                <span>{running === 'empty' ? '1단계 · 빈 교실 기록' : `2단계 · ${stage2}`}</span>
                <b>{mmss(elapsed)} <small>/ {mmss(durationSec)}</small></b>
                <div role="progressbar" aria-label="기준선 측정 진행률" aria-valuenow={Math.round(progress)} aria-valuemin={0} aria-valuemax={100}>
                  <div style={{ width: `${progress}%` }} />
                </div>
              </div>
              {/* 진행이 한동안 멈췄을 때만 도움말을 띄운다 */}
              {stalled ? (
                <div className="baseline-stalled" role="alert">
                  <b>측정이 멈춘 것 같나요?</b>
                  <p>{STALL_SEC}초 넘게 진행이 바뀌지 않았어요. 센서 연결을 확인하고, 계속 멈춰 있으면 시험장에 안내된 운영팀 연락처로 도움을 요청해 주세요.</p>
                </div>
              ) : (
                <p className="baseline-hint">측정이 끝나면 결과를 보여드려요.</p>
              )}
            </div>
          ) : empty.status !== 'done' ? (
            <div className="baseline-intro">
              <p>수험생이 들어오기 전, 빈 교실에서 공유기·비콘처럼 원래 있던 신호를 기록해요. 측정은 {about(durationSec)} 걸려요.</p>
              <div className="baseline-notice">
                <span>측정 전 확인</span>
                <b>휴대폰 등 개인 기기는 교실 밖에 두세요.</b>
              </div>
              {sensorLine}
              <button className="btn btn-primary" disabled={busy} onClick={() => start('empty')}>빈 교실 기록 시작</button>
            </div>
          ) : afterEntry.status === 'idle' ? (
            <div className="baseline-intro">
              <p>수험생 입실과 기기 수거가 끝나면 시작하세요. 입실 후 확인은 교시마다 시작 전에 해요. 측정은 {about(durationSec)} 걸려요.</p>
              <div className="baseline-notice">
                <span>이번 확인</span>
                <b>{periodName}</b>
              </div>
              {sensorLine}
              <button className="btn btn-primary" disabled={busy} onClick={() => start('after_entry')}>입실 후 확인 시작</button>
            </div>
          ) : (
            <div className="baseline-result">
              {newSignals.length > 0 ? (
                <>
                  <ul className="baseline-signals" aria-label="새로 감지된 기기">
                    {newSignals.map((signal, i) => {
                      const no = i + 1;
                      const open = detailId === signal.shortIdentifier;
                      return (
                        <li
                          key={signal.shortIdentifier}
                          className={`baseline-signal ${focusNo === no ? 'on' : ''}`}
                          onPointerEnter={() => setFocusNo(no)}
                          onPointerLeave={() => setFocusNo(null)}
                        >
                          <span className="baseline-signal-no" aria-hidden>{no}</span>
                          <div className="baseline-signal-info">
                            {/* 위치를 먼저, 기기 종류를 다음에. 감독관은 이 자리로 가서 기기를 찾는다 */}
                            <b>{signal.nearSeatLabel ? `${signal.nearSeatLabel} 좌석 주변` : signal.areaHint}</b>
                            <span>
                              <SignalIcon type={signal.signalType} /> {KIND[signal.signalType]}
                              {signal.nearSeatLabel ? ` · ${signal.areaHint}` : ''}
                            </span>
                            <button
                              type="button"
                              className="baseline-text-btn"
                              aria-expanded={open}
                              onClick={() => setDetailId(open ? null : signal.shortIdentifier)}
                            >
                              {open ? '접기' : '상세'}
                            </button>
                            {open && (
                              <dl className="baseline-signal-detail">
                                <dt>기기 이름</dt>
                                <dd>{signal.label}</dd>
                                <dt>신호 세기</dt>
                                <dd>{signal.rssi} dBm</dd>
                                <dt>감지 방식</dt>
                                <dd>{signal.pattern}</dd>
                                <dt>처음 감지</dt>
                                <dd>{hms(signal.firstSeenAt)}</dd>
                                <dt>식별자</dt>
                                <dd>{signal.shortIdentifier}</dd>
                              </dl>
                            )}
                          </div>
                          <div className="baseline-signal-actions">
                            <span className="badge badge-red">수거 필요</span>
                            <button
                              className="btn btn-sm"
                              disabled={busy}
                              onClick={() => {
                                setAllowing(signal);
                                setReasonChoice(null);
                                setAllowReason('');
                                setAllowError(null);
                              }}
                            >
                              예외 등록<span className="sr-only"> · {no}번 기기</span>
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  {/* 가장 자주 하는 흐름: 해당 자리에서 기기를 수거하고 다시 확인 */}
                  <div className="baseline-next">
                    <p className="baseline-hint">평면도의 번호 자리에서 기기를 수거한 뒤 다시 확인하세요. 허용할 기기는 예외로 등록할 수 있어요.</p>
                    <button className="btn btn-primary" disabled={busy} onClick={() => start('after_entry')}>수거했어요 · 다시 확인</button>
                  </div>
                </>
              ) : (
                <div className="baseline-clear" role="status">
                  <b>{state.completed ? '기준선 점검을 완료했어요' : '점검을 완료할 수 있어요'}</b>
                  <p>{stage2}까지 마쳤어요. 아래 "점검 완료"를 누르면 홈으로 이동해요.</p>
                  <button type="button" className="baseline-text-btn" disabled={busy} onClick={() => start('after_entry')}>다시 확인</button>
                </div>
              )}
              <div className="baseline-env">
                <button className="link" aria-expanded={showEnv} aria-controls="baseline-env-list" onClick={() => setShowEnv((v) => !v)}>
                  원래 있던 신호 {envSignals.length}개 · {showEnv ? '접기' : '자세히 보기'}
                </button>
                {showEnv && (
                  <div id="baseline-env-list">
                    <p className="baseline-hint">빈 교실에서 기록한 신호는 탐지에서 자동으로 빠져요.</p>
                    <p className="baseline-env-categories">{Object.entries(envByCategory).map(([k, v]) => <span key={k}>{k} {v}개</span>)}</p>
                    <ul>{envSignals.map((signal) => (
                      <li key={signal.shortIdentifier}>{signal.signalType === 'ble' ? '블루투스' : 'Wi-Fi'} · {signal.shortIdentifier} · {signal.rssiAvg} dBm</li>
                    ))}</ul>
                  </div>
                )}
              </div>
            </div>
          )}
        </section>

        <aside className="baseline-aside" aria-label="기기 위치 평면도">
          {/* 측정 중에도 평면도를 그대로 둔다. 새 기기가 있으면 크게 보여 준다 */}
          <section className={`card baseline-preview ${newSignals.length ? 'has-hits' : ''}`}>
            <h2 className="baseline-card-title">
              {newSignals.length ? '기기 위치' : '평면도'} <span>{room.name} · 좌석 {layout.seats.length}개</span>
            </h2>
            <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} hits={hits} focusHitNo={focusNo} compact />
            <p className="baseline-hint">{newSignals.length ? '번호는 왼쪽 목록과 같아요. 위치는 추정이니 주변을 함께 확인해 주세요.' : '새 기기가 감지되면 여기에 번호로 표시돼요.'}</p>
          </section>
        </aside>
      </div>

      {error && <p className="error-text" role="alert">{error}</p>}
      <div className="actions baseline-actions">
        <button type="button" className="btn" disabled={busy} onClick={() => navigate('/setup/sensors')}>← 이전 · 센서 연결</button>
        <div className="right">
          {/* 완료 버튼이 꺼진 이유만 알려 준다 */}
          {!canComplete && !measuring && (
            <p className="baseline-hint">
              {empty.status !== 'done' ? '빈 교실 기록과 입실 후 확인을 마치면 완료할 수 있어요.' : afterEntry.status !== 'done' ? '입실 후 확인을 마치면 완료할 수 있어요.' : '새로 감지된 기기를 수거하거나 예외로 등록하면 완료할 수 있어요.'}
            </p>
          )}
          <button className="btn btn-primary" disabled={!canComplete} onClick={complete}>{pending === 'complete' ? '저장 중…' : '점검 완료 · 홈으로'}</button>
        </div>
      </div>

      <Modal open={allowing !== null} title="이 기기를 예외로 등록할까요?" className="baseline-modal" onClose={closeAllow} actions={<>
        <button className="btn" disabled={pending !== null} onClick={closeAllow}>취소</button>
        <button className="btn btn-primary" disabled={!selectedReason || busy} onClick={allow}>{pending === 'allow' ? '등록 중…' : '예외 등록'}</button>
      </>}>
        <p>{allowing && (allowing.nearSeatLabel ? `${allowing.nearSeatLabel} 좌석 주변 · ` : '')}{allowing && KIND[allowing.signalType]} · {allowing?.label}</p>
        <p>허용할 기기인지 확인하고 사유를 선택해 주세요.</p>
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
      <Modal open={restartOpen} title="빈 교실 기록부터 다시 할까요?" className="baseline-modal" onClose={() => setRestartOpen(false)} actions={<>
        <button className="btn" onClick={() => setRestartOpen(false)}>취소</button>
        <button className="btn btn-primary" disabled={busy} onClick={() => { setRestartOpen(false); start('empty'); }}>다시 기록</button>
      </>}>
        <p>원래 있던 신호 기록과 입실 후 확인 결과, 예외 등록을 지우고 다시 측정해요.</p>
        <p>수험생이 입실하기 전, 빈 교실 상태인지 확인해 주세요.</p>
      </Modal>
    </Page>
  );
}
