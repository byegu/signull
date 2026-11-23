import { useState } from 'react';
import { Link, Outlet } from 'react-router-dom';
import { clearSessionEvents } from '../api/hq';
import { preparationClosed, resetExamStart, type PreparationClosed } from '../api/proctorHome';
import { isServerProctor } from '../api/service';
import { useAuth } from '../app/authContext';
import { errorMessage, useAsync } from '../lib/useAsync';
import { Page } from './Shell';
import { ErrorState } from './ui';

/**
 * 감독관 시험 준비 화면(setup/*) 앞에서 서버가 준비 쓰기를 막는지 먼저 본다.
 * 같은 시험의 교시가 진행 중이거나 시험이 끝나면 서버는 배치·센서·구역 저장을 "접근 권한이 없습니다"로 거절하므로,
 * 화면에 들어가기 전에 진행 중인 교시를 알려 준다. 목업 계정은 그대로 들어간다
 */
export function PreparationGate() {
  const { user } = useAuth();
  return isServerProctor(user) ? <ServerGate /> : <Outlet />;
}

function ServerGate() {
  const check = useAsync(preparationClosed);
  if (check.error) return <Page crumbs={['감독관', '고사실']}><ErrorState message={check.error} onRetry={check.reload} /></Page>;
  if (check.loading) return <Page crumbs={['감독관', '고사실']}><p className="muted">시험 상태를 확인하는 중…</p></Page>;
  if (!check.data) return <Outlet />;
  return (
    <Page crumbs={['감독관', '고사실']}>
      <section className="card" role="alert">
        <h2>지금은 시험 준비 내용을 바꿀 수 없어요</h2>
        <p>{closedReason(check.data)}</p>
        <p className="muted">교시가 진행되는 동안에는 같은 시험의 배치·센서·구역을 바꿀 수 없어요. 본부에 교시 상태를 확인해 주세요.</p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          <Link className="btn" to="/">홈으로</Link>
          <ResetExamStartButton examId={check.data.examId} onDone={() => void check.reload()} />
        </div>
      </section>
    </Page>
  );
}

function closedReason({ ended, running }: Pick<PreparationClosed, 'ended' | 'running'>) {
  if (running.length) return `진행 중인 교시: ${running.join(', ')}`;
  return ended ? '시험이 끝났어요.' : '시험이 진행 중이에요.';
}

/**
 * 개발 서버 시험용 버튼. 시험의 모든 고사실을 교시 시작 전으로 되돌린다(BE DevExamResetController).
 * 개발용 감독관 로그인을 켠 서버에서만 API가 열리고, 그 밖의 서버는 거절한다
 */
export function ResetExamStartButton({ examId, onDone }: { examId: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reset = async () => {
    if (!window.confirm('시험의 모든 고사실을 교시 시작 전으로 되돌릴까요? 개발 서버 시험용 기능이에요.')) return;
    setBusy(true);
    setError(null);
    try {
      await resetExamStart(examId);
      onDone();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button type="button" className="btn" disabled={busy} onClick={() => void reset()}>
        {busy ? '되돌리는 중…' : '테스트: 시험 시작 전으로 되돌리기'}
      </button>
      {error && <p className="error-text" role="alert">{error}</p>}
    </>
  );
}

/**
 * 개발 서버 시험용 버튼. 지금 화면에 보이는 사건을 세션(교시×고사실) 단위로 모두 지운다(BE DevSessionEventsController).
 * 실측 중에 같은 신호가 몇 분마다 다시 쌓여 화면을 한 번 비우고 다시 볼 때 쓴다.
 * 센서가 올린 원본 신호와 종료 보고서는 남고, 지운 사건은 되살릴 수 없다.
 * 개발용 감독관 로그인을 켠 서버에서만 API가 열리고, 그 밖의 서버는 거절한다.
 * <p>부르는 쪽이 화면에 보이는 사건의 세션을 넘긴다. 본부 고사실 화면처럼 여러 교시의 사건을 함께 보여 주면
 * 그 교시들을 모두 지운다. 지울 사건이 없으면 아무것도 그리지 않는다
 */
export function ClearSessionEventsButton({ sessionIds, roomName, onDone }: { sessionIds: string[]; roomName?: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!sessionIds.length) return null;
  const clear = async () => {
    const where = roomName ? `${roomName}의 ` : '';
    if (!window.confirm(`${where}화면에 보이는 신호를 모두 지울까요? 되돌릴 수 없어요. 개발 서버 시험용 기능이에요.`)) return;
    setBusy(true);
    setError(null);
    try {
      for (const sessionId of sessionIds) await clearSessionEvents(sessionId);
      onDone();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="room-tools">
      <button type="button" className="btn" disabled={busy} onClick={() => void clear()}>
        {busy ? '지우는 중…' : '테스트: 이 고사실 신호 다 지우기'}
      </button>
      {error && <p className="error-text" role="alert">{error}</p>}
    </div>
  );
}
