import { useRef, useState, type FormEvent } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { hasServiceToken, isInvitationCode, registerProctor, type ProctorRegistered } from '../api/service';
import { useAuth } from '../app/authContext';
import { ROLE_HOME } from '../app/roles';
import { errorMessage } from '../lib/useAsync';
import { LogoutDialog } from '../components/Shell';
import './onboarding.css';

/** 비밀 코드는 이 컴포넌트의 메모리에만 유지한다. 복사 실패 시 원문을 지우지 않는다. */
export function IssuedCode({ code, expiresAt, label = '개인 접속 코드', onClose }: { code: string; expiresAt: string; label?: string; onClose?: () => void }) {
  const [message, setMessage] = useState('');
  const copy = async () => {
    try { await navigator.clipboard.writeText(code); setMessage('복사했어요. 안전한 곳에 보관해 주세요.'); }
    catch { setMessage('복사하지 못했어요. 아래 코드를 직접 선택해 복사해 주세요.'); }
  };
  return <section className="issued-code" aria-label={label}>
    <h2>{label}</h2><p>이 화면에서만 확인할 수 있어요. 닫기 전에 안전한 곳에 보관해 주세요.</p>
    <code tabIndex={0}>{code}</code><p>만료: {new Date(expiresAt).toLocaleString('ko-KR')}</p>
    <div className="onboarding-actions"><button className="btn" type="button" onClick={() => void copy()}>코드 복사</button>{onClose && <button className="btn" type="button" onClick={onClose}>보관 완료 · 닫기</button>}</div>
    <p role="status">{message}</p>
  </section>;
}
export function JoinPage() {
  const { user, loading } = useAuth();
  const [enteredName, setName] = useState<string | null>(null);
  const [code, setCode] = useState('');
  const [issued, setIssued] = useState<ProctorRegistered | null>(null);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const submitting = useRef(false);
  if (loading) return <div className="center-msg">불러오는 중…</div>;
  const signedInProctor = user?.role === 'proctor' && hasServiceToken() && user.enrollmentStatus !== 'PENDING';
  if (user && !signedInProctor) return <Navigate to={user.enrollmentStatus === 'PENDING' ? '/waiting' : ROLE_HOME[user.role]} replace />;
  const name = enteredName ?? (signedInProctor ? user.name : '');
  const submit = async (event: FormEvent) => {
    event.preventDefault(); if (submitting.current) return;
    if (!name.trim() || name.trim().length > 60) return setError('이름을 1~60자로 입력해 주세요.');
    if (!isInvitationCode(code)) return setError('본부에서 받은 I-로 시작하는 24자리 초대 코드를 입력해 주세요.');
    submitting.current = true; setBusy(true); setError('');
    try { setIssued(await registerProctor(name, code)); setCode(''); }
    catch (e) { setError(errorMessage(e)); }
    finally { submitting.current = false; setBusy(false); }
  };
  return (
    <main className="onboarding-public">
      <Link to={signedInProctor ? '/account' : '/login'} className="onboarding-brand">Signull</Link>
      <section className="card onboarding-panel">
        <h1>{issued ? '감독관 등록 완료' : '시험 감독관 등록'}</h1>
        {issued ? (
          <>
            <p>{issued.organizationName} · {issued.examName}</p>
            <p>{issued.name} 님, 본부 승인 후 배정된 고사실을 이용할 수 있어요.</p>
            <IssuedCode code={issued.personalCode} expiresAt={issued.expiresAt} />
            {signedInProctor ? (
              <>
                <p>코드를 보관해 주세요. 새 시험은 이 개인 코드로 로그인할 수 있어요.</p>
                <div className="onboarding-actions">
                  <Link className="btn" to="/account">내 정보로 돌아가기</Link>
                  <button type="button" className="btn btn-primary" onClick={() => setConfirmLogout(true)}>로그아웃하고 새 코드로 로그인</button>
                </div>
                <LogoutDialog open={confirmLogout} onClose={() => setConfirmLogout(false)} />
              </>
            ) : <Link className="btn btn-primary" to="/login">코드 보관 완료 · 로그인</Link>}
          </>
        ) : (
          <form onSubmit={submit}>
            <p>본부에서 받은 시험 초대 코드와 이름을 입력해 주세요.</p>
            {signedInProctor && <p>등록하면 새 시험의 개인 접속 코드가 발급돼요.</p>}
            <label className="field">이름<input value={name} onChange={e => setName(e.target.value)} autoComplete="name" maxLength={60} disabled={busy} /></label>
            <label className="field">시험 초대 코드<input value={code} onChange={e => setCode(e.target.value)} autoComplete="off" spellCheck={false} placeholder="I-로 시작하는 코드" disabled={busy} /></label>
            {error && <p role="alert" className="error-text">{error}</p>}
            <button className="btn btn-primary btn-block" disabled={busy}>{busy ? '등록 중…' : '감독관으로 등록'}</button>
            <p>{signedInProctor ? <Link to="/account">내 정보로 돌아가기</Link> : <>이미 등록했나요? <Link to="/login">개인 코드로 로그인</Link></>}</p>
          </form>
        )}
      </section>
    </main>
  );
}
export function WaitingPage() {
  const { user, loading, refreshUser, logout } = useAuth(); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  if (loading) return <div className="center-msg">불러오는 중…</div>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.enrollmentStatus !== 'PENDING') return <Navigate to={ROLE_HOME[user.role]} replace />;
  const refresh = async () => { if (busy) return; setBusy(true); setError(''); try { await refreshUser(); } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); } };
  return <main className="onboarding-public"><section className="card onboarding-panel"><span className="onboarding-badge">승인 대기</span><h1>본부 승인을 기다리고 있어요</h1><p>{user.name} 님 · {user.organizationName}</p><h2>{user.examName}</h2><p>본부가 등록을 확인하고 고사실을 배정하면 업무 화면을 이용할 수 있어요.</p>{user.credentialExpiresAt && <p>개인 코드 만료: {new Date(user.credentialExpiresAt).toLocaleString('ko-KR')}</p>}{error && <p role="alert" className="error-text">{error}</p>}<div className="onboarding-actions"><button className="btn btn-primary" disabled={busy} onClick={() => void refresh()}>{busy ? '확인 중…' : '승인 상태 새로고침'}</button><button className="btn" disabled={busy} onClick={() => void logout()}>로그아웃</button></div></section></main>;
}
