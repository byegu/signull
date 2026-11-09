import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api';
import { hasServiceToken } from '../../api/service';
import { ServerAccountPage } from './ServerAccountPage';
import { useAuth } from '../../app/authContext';
import { ROLE_LABEL } from '../../app/roles';
import { LogoutDialog, Page } from '../../components/Shell';
import { ErrorState } from '../../components/ui';
import { useAsync } from '../../lib/useAsync';
import './account.css';

export function formatDateTime(iso: string) {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}.${p(d.getMonth() + 1)}.${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function AccountPage() {
  return hasServiceToken() ? <ServerAccountPage /> : <MockAccountPage />;
}

function MockAccountPage() {
  const { user } = useAuth();
  const history = useAsync(() => api.loginHistory());
  const [confirmLogout, setConfirmLogout] = useState(false);
  if (!user) return null;

  return (
    <Page crumbs={['공통', '내 정보']} className="account-page">
      <header className="account-heading">
        <h1>내 정보</h1>
        <p>계정 정보와 접속 상태를 확인해 주세요.</p>
      </header>
      <div className="account-grid">
        <section className="card account-card">
          <h2>기본 정보</h2>
          <dl className="account-profile">
            <div><dt>이름</dt><dd>{user.name}</dd></div>
            <div><dt>이메일</dt><dd>{user.email}</dd></div>
            <div><dt>소속기관</dt><dd>{user.organizationName}</dd></div>
            <div><dt>역할</dt><dd>{ROLE_LABEL[user.role]}</dd></div>
          </dl>
          <p className="account-help">정보가 다르면 운영팀에 문의해 주세요.</p>
          <Link to="/account/edit" className="btn btn-primary">정보 수정</Link>
        </section>
        <section className="card account-card">
          <h2>접속 정보</h2>
          {history.error ? <ErrorState message={history.error} onRetry={history.reload} /> : history.loading || !history.data ? (
            <p className="account-help" role="status">접속 정보를 불러오는 중…</p>
          ) : (
            <dl className="account-session">
              <div><dt>최근 로그인</dt><dd>{formatDateTime(history.data.lastLoginAt)}</dd></div>
              <div><dt>접속 위치</dt><dd>{history.data.location}</dd></div>
              <div><dt>권한</dt><dd>{history.data.permissions}</dd></div>
            </dl>
          )}
          <p className="account-help">공용 기기에서는 사용 후 로그아웃해 주세요.</p>
          <button type="button" className="btn" onClick={() => setConfirmLogout(true)}>로그아웃</button>
          <LogoutDialog open={confirmLogout} onClose={() => setConfirmLogout(false)} />
        </section>
      </div>
    </Page>
  );
}
