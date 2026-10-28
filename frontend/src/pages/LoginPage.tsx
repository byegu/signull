import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { USE_MOCK } from '../api';
import { DEMO_LOGINS } from '../api/mock/db';
import { useAuth } from '../app/authContext';
import { ROLE_HOME, ROLE_LABEL, homeAfterLogin } from '../app/roles';
import { Logo } from '../components/Logo';
import { errorMessage } from '../lib/useAsync';

/** 입력을 "7KQ2 – M9XD" 형태로 맞춘다 */
function formatCode(raw: string) {
  const v = raw.replace(/[^0-9a-z]/gi, '').toUpperCase().slice(0, 8);
  return v.length > 4 ? `${v.slice(0, 4)} – ${v.slice(4)}` : v;
}

function Radar() {
  const ticks = Array.from({ length: 72 }, (_, i) => {
    const a = (i * 5 * Math.PI) / 180;
    const r1 = i % 6 === 0 ? 170 : 175;
    return <line key={i} x1={Math.cos(a) * r1} y1={Math.sin(a) * r1} x2={Math.cos(a) * 182} y2={Math.sin(a) * 182} stroke="#b9bcc4" strokeWidth={1} />;
  });
  const device = (x: number, y: number, d: string) => (
    <g transform={`translate(${x} ${y})`}>
      <circle r={17} fill="#fff" stroke="#d9dbe0" />
      <path d={d} fill="none" stroke="#161b2e" strokeWidth={1.4} />
    </g>
  );
  return (
    <svg viewBox="-200 -200 400 400" width="380" height="380" aria-hidden>
      <defs>
        <linearGradient id="sweep" x1="0" y1="1" x2="0.6" y2="0">
          <stop offset="0" stopColor="#e5484d" stopOpacity=".45" />
          <stop offset="1" stopColor="#e5484d" stopOpacity="0" />
        </linearGradient>
      </defs>
      <circle r={170} fill="#f1f2f5" stroke="#c9ccd3" />
      <circle r={120} fill="none" stroke="#d3d6dc" strokeDasharray="2 4" />
      <circle r={85} fill="none" stroke="#c9ccd3" />
      <circle r={42} fill="none" stroke="#d3d6dc" strokeDasharray="2 4" />
      <line x1={-185} x2={185} y1={0} y2={0} stroke="#d3d6dc" />
      <line y1={-185} y2={185} x1={0} x2={0} stroke="#d3d6dc" />
      {ticks}
      <path d="M0 0 L170 0 A170 170 0 0 0 85 -147 Z" fill="url(#sweep)" />
      <line x1={0} y1={0} x2={170} y2={0} stroke="#e5484d" strokeWidth={1.5} />
      <line x1={0} y1={0} x2={110} y2={-44} stroke="#e5484d" strokeDasharray="3 3" />
      {device(-108, -76, 'M-4 -7h8v14h-8zM-1 4h2')}
      {device(-48, 92, 'M-7 -4h14v8h-14zM-9 5h18')}
      {device(92, 116, 'M-4 -5h8v10h-8zM-2 -8v3M2 5v3')}
      <circle cx={110} cy={-44} r={34} fill="none" stroke="#f3b1b3" />
      <circle cx={110} cy={-44} r={26} fill="#e5484d" />
      <path d="M100 -46a4 4 0 1 0 8 0a4 4 0 1 0-8 0M112 -46a4 4 0 1 0 8 0a4 4 0 1 0-8 0M108 -47h4" fill="none" stroke="#fff" strokeWidth={2} transform="translate(-0 1)" />
      <circle r={9} fill="#fff" stroke="#c9ccd3" />
      <rect x={-5} y={-5} width={10} height={10} rx={2} fill="#161b2e" />
    </svg>
  );
}

export function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={ROLE_HOME[user.role]} replace />;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!name.trim()) return setError('이름을 입력해 주세요');
    if (code.replace(/[^0-9a-z]/gi, '').length !== 8) return setError('접속 코드 8자리를 입력해 주세요');
    setBusy(true);
    try {
      const loggedIn = await login(name, code);
      const from = (location.state as { from?: string } | null)?.from;
      navigate(homeAfterLogin(loggedIn.role, from), { replace: true });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <section className="login-hero">
        <Logo size={1.15} />
        <h2>
          시험장의 보이지 않는
          <br />
          신호를 봅니다.
        </h2>
        <div style={{ alignSelf: 'center' }}>
          <Radar />
        </div>
      </section>
      <section className="login-form">
        <form onSubmit={submit} noValidate>
          <p className="eyebrow" style={{ margin: 0 }}>
            01 — SIGN IN
          </p>
          <h1>접속</h1>
          <p>이름과 접속 코드를 입력하세요. 감독관은 배정된 시험의 고사실로, 본부 관리자는 맡은 교시의 대시보드로 연결돼요.</p>
          <label className="field">
            이름
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="홍길동" autoComplete="name" autoFocus />
          </label>
          <label className="field">
            접속 코드
            <input
              value={code}
              onChange={(e) => setCode(formatCode(e.target.value))}
              placeholder="7KQ2 – M9XD"
              autoComplete="one-time-code"
              style={{ letterSpacing: '.12em' }}
            />
            <span className="help">감독관 개인 코드 또는 시험 코드 (8자리)</span>
          </label>
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button className="btn btn-primary btn-block" disabled={busy}>
            {busy ? '확인 중…' : '접속'}
          </button>
          <div className="code-help">
            <div>
              <span className="badge badge-gray">감독관</span>시험 단위 개인 코드 · 예) 2026 수능 · 배정 고사실 하나
            </div>
            <div>
              <span className="badge badge-red">본부 관리자</span>교시(과목)별 코드 · 예) 2교시 수학 · 그 시간에만 유효
            </div>
          </div>
          <p style={{ fontSize: 12, color: 'var(--soft)' }}>계정 발급과 코드 분실은 운영팀에 문의하세요</p>
          {USE_MOCK && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6, alignItems: 'flex-start' }}>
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
            </div>
          )}
        </form>
      </section>
    </div>
  );
}
