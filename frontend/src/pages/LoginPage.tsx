import { useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { USE_MOCK } from '../api';
import { SERVICE_API, isPersonalCode, serviceLogin } from '../api/service';
import { DEMO_LOGINS } from '../api/mock/db';
import { useAuth } from '../app/authContext';
import { ROLE_HOME, ROLE_LABEL, homeAfterLogin } from '../app/roles';
import { errorMessage } from '../lib/useAsync';

/** 입력을 "7KQ2 – M9XD" 형태로 맞춘다 */
function formatCode(raw: string) {
  if (/^\s*[pi]/i.test(raw)) return raw.slice(0, 80);
  const v = raw.replace(/[^0-9a-z]/gi, '').toUpperCase().slice(0, 8);
  return v.length > 4 ? `${v.slice(0, 4)} – ${v.slice(4)}` : v;
}

export function LoginPage() {
  const { user, login, setUser } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={user.enrollmentStatus === 'PENDING' ? '/waiting' : ROLE_HOME[user.role]} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    if (!name.trim()) return setError('이름을 입력해 주세요');
    if (!isPersonalCode(code) && code.replace(/[^0-9a-z]/gi, '').length !== 8) return setError('개인 접속 코드(P-로 시작) 또는 개발용 8자리 코드를 입력해 주세요');
    setBusy(true);
    try {
      const loggedIn = await login(name, code);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(loggedIn.enrollmentStatus === 'PENDING' ? '/waiting' : homeAfterLogin(loggedIn.role, from), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const submitOrg = async (loginId: string, password: string) => {
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      const loggedIn = await serviceLogin(loginId, password);
      setUser(loggedIn);
      navigate(homeAfterLogin(loggedIn.role, (location.state as { from?: string } | null)?.from), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <section className="login-hero">
        <div className="login-brand">
          <img src="/images/signull-logo.png" width="336" height="195" alt="Signull" />
          <p>시험장의 보이지 않는 신호를 봅니다</p>
        </div>
      </section>
      <section className="login-form">
        <form onSubmit={submit} noValidate>
          <h1>접속</h1>
          <p className="login-intro">이름과 접속 코드를 입력해 주세요.</p>
          <label className="field">
            이름
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="이름 입력" autoComplete="name" />
          </label>
          <label className="field">
            접속 코드
            <input
              value={code}
              onChange={(e) => setCode(formatCode(e.target.value))}
              placeholder="P-로 시작하는 개인 접속 코드"
              autoComplete="one-time-code"
            />
            <span className="help">등록할 때 받은 개인 코드 또는 개발용 8자리 코드를 입력해 주세요.</span>
          </label>
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button className="btn btn-primary btn-block" disabled={busy}>
            {busy ? '확인 중…' : '접속'}
          </button>
          <p className="login-support">코드를 분실했나요? 시험장 본부에 재발급을 요청해 주세요.</p>
          <p><Link to="/join">시험 초대 코드로 감독관 등록</Link></p>
          {SERVICE_API && <OrgLogin busy={busy} onSubmit={submitOrg} />}
          {USE_MOCK && (
            <details className="login-demo"><summary>개발용 목업 계정</summary><div style={{ display: 'flex', flexDirection: 'column', gap: 6, alignItems: 'flex-start' }}>
              {(['proctor', 'hq_admin'] as const).map((role) => (
                <button
                  key={role}
                  type="button"
                  className="link"
                  style={{ fontSize: 12, color: 'var(--muted)' }}
                  onClick={() => {
                    setName(DEMO_LOGINS[role].name);
                    setCode(formatCode(DEMO_LOGINS[role].code));
                  }}
                >
                  목업 {ROLE_LABEL[role]} 계정 채우기 ({DEMO_LOGINS[role].name} / {formatCode(DEMO_LOGINS[role].code)})
                </button>
              ))}
            </div></details>
          )}
        </form>
      </section>
    </div>
  );
}

/**
 * 서버(service-api) 기관 계정 접속. BE 에 있는 로그인은 이것뿐이라 본부 화면을 서버 데이터로 본다.
 * ponytail: 본부·감독관 로그인 계약(이름+접속 코드)이 BE 에 생기면 위 폼으로 합친다
 */
function OrgLogin({ busy, onSubmit }: { busy: boolean; onSubmit: (loginId: string, password: string) => void }) {
  const [loginId, setLoginId] = useState('');
  const [password, setPassword] = useState('');
  return (
    <details className="login-org">
      <summary>기관 계정으로 접속 (서버)</summary>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
        <label className="field">
          기관 아이디
          <input value={loginId} onChange={(e) => setLoginId(e.target.value)} autoComplete="username" />
        </label>
        <label className="field">
          비밀번호
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onKeyDown={(e) => {
              // 바깥 접속 폼(이름+코드)으로 제출되지 않게 여기서 처리한다
              if (e.key !== 'Enter') return;
              e.preventDefault();
              if (loginId.trim() && password) onSubmit(loginId.trim(), password);
            }}
            autoComplete="current-password"
          />
        </label>
        <button type="button" className="btn btn-block" disabled={busy || !loginId.trim() || !password} onClick={() => onSubmit(loginId.trim(), password)}>
          기관 계정으로 접속
        </button>
      </div>
    </details>
  );
}
