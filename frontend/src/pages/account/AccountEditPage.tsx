import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api';
import { useAuth } from '../../app/authContext';
import { Page } from '../../components/Shell';
import { errorMessage, useAsync } from '../../lib/useAsync';

export function AccountEditPage() {
  const { user, setUser } = useAuth();
  const navigate = useNavigate();
  const code = useAsync(() => api.accessCode());
  const [form, setForm] = useState({ name: user?.name ?? '', email: user?.email ?? '', organizationName: user?.organizationName ?? '' });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reissue, setReissue] = useState<'idle' | 'sending' | 'sent'>('idle');

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setUser(await api.updateMe(form));
      navigate('/account');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const field = (key: keyof typeof form, label: string, type = 'text') => (
    <label className="field">
      {label}
      <input type={type} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </label>
  );

  return (
    <Page crumbs={['ACCOUNT', '내 정보 수정']}>
      <div>
        <p className="eyebrow">ACCOUNT — EDIT</p>
        <h1 style={{ margin: 0, fontSize: 38 }}>내 정보 수정</h1>
      </div>
      <form onSubmit={submit} className="fields" style={{ maxWidth: 1040, gap: 24 }}>
        <div className="grid-2" style={{ alignItems: 'start' }}>
          <section className="card fields">
            <p className="card-label" style={{ margin: 0 }}>
              01 — PROFILE
            </p>
            {field('name', '이름')}
            {field('email', '이메일', 'email')}
            {field('organizationName', '소속기관')}
          </section>
          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              02 — 접속 코드
            </p>
            <div style={{ background: '#eeeff1', borderRadius: 10, padding: '14px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span style={{ fontSize: 18, letterSpacing: '.12em' }}>{code.data?.maskedCode ?? '…'}</span>
              <span className="muted" style={{ fontSize: 12 }}>
                {code.data?.role === 'hq_admin' ? '교시별 코드' : '감독관 개인 코드'}
              </span>
            </div>
            <p className="muted" style={{ fontSize: 13, margin: 0, lineHeight: 1.5 }}>
              코드는 비밀번호처럼 다른 사람과 공유하지 마세요. 분실하거나 유출이 의심되면 운영팀이 즉시 재발급해요.
            </p>
            <button
              type="button"
              className="btn btn-block"
              disabled={reissue !== 'idle'}
              onClick={async () => {
                setReissue('sending');
                try {
                  await api.requestCodeReissue();
                  setReissue('sent');
                } catch (err) {
                  setError(errorMessage(err));
                  setReissue('idle');
                }
              }}
            >
              {reissue === 'sent' ? '재발급 요청을 보냈어요' : reissue === 'sending' ? '요청 중…' : '운영팀에 재발급 요청'}
            </button>
          </section>
        </div>
        <div className="actions">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <div className="right">
            <button type="button" className="btn" onClick={() => navigate('/account')}>
              취소
            </button>
            <button className="btn btn-primary" disabled={busy}>
              {busy ? '저장 중…' : '저장'}
            </button>
          </div>
        </div>
      </form>
    </Page>
  );
}
