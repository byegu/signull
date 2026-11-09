import { useId, useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api';
import { hasServiceToken } from '../../api/service';
import { ServerAccountPage } from './ServerAccountPage';
import { useAuth } from '../../app/authContext';
import { ROLE_LABEL } from '../../app/roles';
import { Page } from '../../components/Shell';
import { ErrorState } from '../../components/ui';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './account.css';

export function AccountEditPage() {
  return hasServiceToken() ? <ServerAccountPage editing /> : <MockAccountEditPage />;
}

function MockAccountEditPage() {
  const { user, setUser } = useAuth();
  const navigate = useNavigate();
  const code = useAsync(() => api.accessCode());
  const [form, setForm] = useState({ name: user?.name ?? '', email: user?.email ?? '' });
  const [error, setError] = useState<string | null>(null);
  const [codeError, setCodeError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const errorId = useId();
  const [reissue, setReissue] = useState<'idle' | 'sending' | 'sent'>('idle');
  if (!user) return null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || reissue === 'sending') return;
    // 공백만 입력한 이름은 required를 통과하므로 요청 전에 막는다.
    if (!form.name.trim()) {
      setError('이름을 입력해 주세요.');
      nameRef.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // 소속과 역할은 시안에서 읽기 전용이다. 기존 API 계약의 소속 값은 그대로 보낸다.
      setUser(await api.updateMe({ name: form.name.trim(), email: form.email.trim(), organizationName: user.organizationName }));
      navigate('/account');
    } catch (err) {
      setError(errorMessage(err));
    } finally { setBusy(false); }
  };

  return (
    <Page crumbs={['공통', '내 정보 수정']} className="account-page">
      <header className="account-heading"><h1>내 정보 수정</h1><p>이름과 이메일을 수정할 수 있어요.</p></header>
      <form onSubmit={submit} className="account-grid">
        <section className="card account-card">
          <h2>기본 정보 수정</h2>
          <fieldset className="account-form-fields" disabled={busy || reissue === 'sending'}>
            <label className="field">이름<input ref={nameRef} autoComplete="name" required aria-invalid={error ? true : undefined} aria-describedby={error ? errorId : undefined} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className="field">이메일<input type="email" autoComplete="email" required aria-invalid={error ? true : undefined} aria-describedby={error ? errorId : undefined} value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
            <div className="account-readonly">
              <p>소속기관 · 역할</p>
              <div>{user.organizationName} · {ROLE_LABEL[user.role]}</div>
              <p className="account-help">소속과 역할 변경은 운영팀에 문의해 주세요.</p>
            </div>
            {error && <p id={errorId} className="error-text" role="alert">{error}</p>}
            <div className="account-form-actions">
              <button type="button" className="btn" onClick={() => navigate('/account')}>취소</button>
              <button type="submit" className="btn btn-primary">{busy ? '저장 중…' : '저장'}</button>
            </div>
          </fieldset>
        </section>
        <section className="card account-card">
          <h2>접속 코드</h2>
          {code.error ? <ErrorState message={code.error} onRetry={code.reload} /> : code.loading || !code.data ? (
            <p className="account-help" role="status">접속 코드를 불러오는 중…</p>
          ) : (
            <>
              <div className="account-code">{code.data.maskedCode}</div>
              <p className="account-help">{code.data.role === 'hq_admin' ? '교시별 코드' : '감독관 개인 코드'}</p>
            </>
          )}
          <p className="account-code-help">접속 코드는 다른 사람과 공유하지 마세요. 분실하거나 유출이 의심되면 운영팀에 문의해 주세요.</p>
          {codeError && <p className="error-text" role="alert">{codeError}</p>}
          <button type="button" className="btn" disabled={busy || reissue !== 'idle'} onClick={async () => {
            setReissue('sending');
            setCodeError(null);
            try { await api.requestCodeReissue(); setReissue('sent'); }
            catch (err) { setCodeError(errorMessage(err)); setReissue('idle'); }
          }}>
            {reissue === 'sending' ? '요청 중…' : '운영팀에 재발급 요청'}
          </button>
          {/* 결과는 이 상태 영역 한 곳에서만 알린다. 버튼 문구까지 바꾸면 화면 낭독기가 두 번 읽을 수 있다. */}
          <p role="status" className="account-help account-reissue-status">{reissue === 'sent' ? '재발급 요청을 보냈어요.' : ''}</p>
        </section>
      </form>
    </Page>
  );
}
