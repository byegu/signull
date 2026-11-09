import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { SERVICE_API, serviceProctorSignup, type DevProctorIssued } from '../api/service';
import { errorMessage } from '../lib/useAsync';

/**
 * 개발자용 임시 감독관 가입 (/dev/signup). 로그인·메인 화면 어디에도 링크를 두지 않고 주소로만 들어온다.
 * BE 개발 서버 감독관 로그인(signull.dev-proctor.enabled)이 켜진 서버에서만 동작한다. 운영 감독관 인증(AUTH-02)은 별도.
 */
export function DevSignupPage() {
  const [name, setName] = useState('');
  const [room, setRoom] = useState<'A' | 'B'>('A');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [issued, setIssued] = useState<DevProctorIssued | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!name.trim()) return setError('이름을 입력해 주세요');
    setBusy(true);
    try {
      setIssued(await serviceProctorSignup(name, room));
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
          <p>개발용 임시 감독관 가입</p>
        </div>
      </section>
      <section className="login-form">
        {!SERVICE_API ? (
          <div style={{ width: '100%', maxWidth: 460 }}>
            <h1>감독관 가입</h1>
            <p className="login-intro">서버 연결이 꺼져 있어요. frontend/.env.local 에 VITE_SERVICE_API=true 를 넣고 다시 실행해 주세요.</p>
          </div>
        ) : issued ? (
          <div style={{ width: '100%', maxWidth: 460 }}>
            <h1>가입했어요</h1>
            <p className="login-intro">접속 코드는 지금 한 번만 보여요. 잃어버리면 다른 이름으로 다시 가입해 주세요.</p>
            <dl className="dev-signup-result">
              <dt>이름</dt>
              <dd>{issued.name}</dd>
              <dt>접속 코드</dt>
              <dd className="dev-signup-code">{issued.accessCode}</dd>
              <dt>배정 고사실</dt>
              <dd>연동 테스트 {room}실 (#{issued.roomId})</dd>
              <dt>만료</dt>
              <dd>{new Date(issued.expiresAt).toLocaleString()}</dd>
            </dl>
            <Link className="btn btn-primary btn-block" to="/login">
              로그인 화면으로
            </Link>
          </div>
        ) : (
          <form onSubmit={submit} noValidate>
            <h1>감독관 가입</h1>
            <p className="login-intro">개발 서버 테스트 시험의 감독관을 만들고 접속 코드를 발급해요.</p>
            <label className="field">
              이름
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="이름 입력" maxLength={60} autoComplete="off" />
            </label>
            <label className="field">
              배정 고사실
              <select value={room} onChange={(e) => setRoom(e.target.value as 'A' | 'B')}>
                <option value="A">연동 테스트 A실</option>
                <option value="B">연동 테스트 B실</option>
              </select>
            </label>
            {error && (
              <p className="error-text" role="alert">
                {error}
              </p>
            )}
            <button className="btn btn-primary btn-block" disabled={busy}>
              {busy ? '만드는 중…' : '가입하고 코드 받기'}
            </button>
          </form>
        )}
      </section>
    </div>
  );
}
