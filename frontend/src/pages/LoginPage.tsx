import { useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { SERVICE_API, isPersonalCode, serviceLogin } from '../api/service';
import { useAuth } from '../app/authContext';
import { ROLE_HOME, homeAfterLogin } from '../app/roles';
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
  // 접속 방법: 감독관(이름+개인 코드) / 기관 계정(아이디+비밀번호). 기관 계정은 서버 연결일 때만 (S15P31B104-194)
  const [mode, setMode] = useState<'proctor' | 'org'>('proctor');
  const changeMode = (next: 'proctor' | 'org') => {
    if (busy) return;
    setMode(next);
    setError(null);
  };

  if (user) return <Navigate to={user.enrollmentStatus === 'PENDING' ? '/waiting' : ROLE_HOME[user.role]} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    if (!name.trim()) return setError('이름을 입력해 주세요.');
    if (!isPersonalCode(code) && code.replace(/[^0-9a-z]/gi, '').length !== 8) return setError('개인 접속 코드는 8자리예요. 다시 확인해 주세요.');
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
        <div className="login-panel">
          {/* 두 접속 방법을 같은 무게의 탭으로 나란히 둔다. 기관 계정이 접힌 글자 링크에 묻혀 안 보이던 문제 (S15P31B104-194) */}
          {SERVICE_API && (
            <div className="login-tabs" role="tablist" aria-label="접속 방법">
              <button type="button" role="tab" id="login-tab-proctor" aria-controls="login-panel-proctor" aria-selected={mode === 'proctor'} className={mode === 'proctor' ? 'on' : ''} disabled={busy} onClick={() => changeMode('proctor')}>
                감독관
              </button>
              <button type="button" role="tab" id="login-tab-org" aria-controls="login-panel-org" aria-selected={mode === 'org'} className={mode === 'org' ? 'on' : ''} disabled={busy} onClick={() => changeMode('org')}>
                시험장 본부·기관
              </button>
            </div>
          )}
          {mode === 'proctor' ? (
            <form onSubmit={submit} noValidate id="login-panel-proctor" role={SERVICE_API ? 'tabpanel' : undefined} aria-labelledby={SERVICE_API ? 'login-tab-proctor' : undefined}>
              <h1>감독관 접속</h1>
              <p className="login-intro">감독관 이름과 개인 접속 코드를 입력해 주세요.</p>
              <label className="field">
                이름
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="이름 입력" autoComplete="name" />
              </label>
              <label className="field">
                개인 접속 코드
                <input
                  value={code}
                  onChange={(e) => setCode(formatCode(e.target.value))}
                  placeholder="개인 접속 코드 입력"
                  autoComplete="one-time-code"
                />
                <span className="help">감독관 등록 후 받은 개인 접속 코드를 입력해 주세요.</span>
              </label>
              {error && (
                <p className="error-text" role="alert">
                  {error}
                </p>
              )}
              <button className="btn btn-primary btn-block" disabled={busy}>
                {busy ? '확인 중…' : '접속'}
              </button>
              <p className="login-support">개인 접속 코드를 잃어버렸나요? 시험장 본부에 재발급을 요청해 주세요.</p>
              <p><Link to="/join">시험 초대 코드로 감독관 등록</Link></p>
            </form>
          ) : (
            <OrgLogin busy={busy} error={error} onSubmit={submitOrg} />
          )}
        </div>
      </section>
    </div>
  );
}

/**
 * 서버(service-api) 기관 계정 접속. BE 에 있는 로그인은 이것뿐이라 본부 화면을 서버 데이터로 본다.
 * 감독관 접속과 나란한 탭의 독립 폼이라 Enter 로 바로 제출된다.
 * ponytail: 본부·감독관 로그인 계약(이름+접속 코드)이 BE 에 생기면 위 폼으로 합친다
 */
function OrgLogin({ busy, error, onSubmit }: { busy: boolean; error: string | null; onSubmit: (loginId: string, password: string) => void }) {
  const [loginId, setLoginId] = useState('');
  const [password, setPassword] = useState('');
  // 빈칸으로 누르면 버튼을 끄는 대신 무엇이 빠졌는지 알려 준다 (감독관 탭과 같은 방식)
  const [missing, setMissing] = useState<string | null>(null);
  return (
    <form
      id="login-panel-org"
      role="tabpanel"
      aria-labelledby="login-tab-org"
      noValidate
      onSubmit={(e) => {
        e.preventDefault();
        if (busy) return;
        if (!loginId.trim() || !password) {
          setMissing(!loginId.trim() && !password ? '기관 아이디와 비밀번호를 입력해 주세요.' : !loginId.trim() ? '기관 아이디를 입력해 주세요.' : '비밀번호를 입력해 주세요.');
          return;
        }
        setMissing(null);
        onSubmit(loginId.trim(), password);
      }}
    >
      <h1>기관 계정 접속</h1>
      <p className="login-intro">시험장 본부·기관 관리자는 기관 아이디와 비밀번호로 접속해요.</p>
      <label className="field">
        기관 아이디
        <input value={loginId} onChange={(e) => setLoginId(e.target.value)} placeholder="기관 아이디 입력" autoComplete="username" />
      </label>
      <label className="field">
        비밀번호
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="비밀번호 입력" autoComplete="current-password" />
      </label>
      {(missing ?? error) && (
        <p className="error-text" role="alert">
          {missing ?? error}
        </p>
      )}
      <button className="btn btn-primary btn-block" disabled={busy}>
        {busy ? '확인 중…' : '기관 계정으로 접속'}
      </button>
      <p className="login-support">감독관은 위 "감독관" 탭에서 이름과 개인 접속 코드로 접속해 주세요.</p>
    </form>
  );
}
