import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../api';
import { useAuth } from '../../app/authContext';
import { Page } from '../../components/Shell';
import { useAsync } from '../../lib/useAsync';

const ROLE_BADGE = { proctor: '감독관 · 사전 세팅', hq_admin: '본부 관리자' } as const;

export function formatDateTime(iso: string) {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}.${p(d.getMonth() + 1)}.${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function AccountPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const history = useAsync(() => api.loginHistory());
  if (!user) return null;
  const since = user.createdAt.slice(0, 7).replace('-', '.');

  return (
    <Page crumbs={['ACCOUNT', '마이페이지']}>
      <div>
        <p className="eyebrow">ACCOUNT</p>
        <h1 style={{ margin: '0 0 8px', fontSize: 44 }}>{user.name}</h1>
        <p className="muted" style={{ margin: 0, fontSize: 12 }}>
          {user.role === 'proctor' ? '감독관' : '본부 관리자'} · {user.organizationName} · SINCE {since}
        </p>
      </div>
      <div className="grid-main" style={{ gridTemplateColumns: '1fr 380px' }}>
        <section className="card">
          <p className="card-label">01 — PROFILE</p>
          <div className="kv">
            <span>이름</span>
            <span>{user.name}</span>
          </div>
          <div className="kv">
            <span>이메일</span>
            <span>{user.email}</span>
          </div>
          <div className="kv">
            <span>소속기관</span>
            <span>{user.organizationName}</span>
          </div>
          <div className="kv">
            <span>역할</span>
            <span className="badge badge-green">{ROLE_BADGE[user.role]}</span>
          </div>
          <Link to="/account/edit" className="btn btn-sm" style={{ marginTop: 16 }}>
            정보 수정 →
          </Link>
        </section>
        <section className="card">
          <p className="card-label">02 — SESSION</p>
          {history.data ? (
            <div className="fields" style={{ gap: 14 }}>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>
                  최근 로그인
                </div>
                {formatDateTime(history.data.lastLoginAt)}
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>
                  접속 위치
                </div>
                {history.data.location}
              </div>
              <div>
                <div className="muted" style={{ fontSize: 11 }}>
                  권한
                </div>
                {history.data.permissions}
              </div>
            </div>
          ) : (
            <p className="muted">{history.error ?? '불러오는 중…'}</p>
          )}
          <hr style={{ border: 0, borderTop: '1px dashed var(--line-dash)', margin: '18px 0' }} />
          <button
            className="btn btn-danger btn-block"
            onClick={async () => {
              await logout();
              navigate('/login', { replace: true });
            }}
          >
            로그아웃
          </button>
        </section>
      </div>
    </Page>
  );
}
