import { useState } from 'react';
import { Link } from 'react-router-dom';
import { serviceMe } from '../../api/service';
import { ROLE_LABEL } from '../../app/roles';
import { useAuth } from '../../app/authContext';
import { LogoutDialog, Page } from '../../components/Shell';
import { ErrorState } from '../../components/ui';
import { useAsync } from '../../lib/useAsync';
import './account.css';

/** 서버 로그인 계정은 실제 /me만 조회한다. 미지원 수정·이력·코드 기능을 목업으로 대신하지 않는다. */
export function ServerAccountPage({ editing = false }: { editing?: boolean }) {
  const profile = useAsync(serviceMe);
  const { user: account } = useAuth();
  const [confirmLogout, setConfirmLogout] = useState(false);
  const user = profile.data;
  return (
    <Page crumbs={[account?.role === 'hq_admin' ? '본부' : '감독관', '내 정보']} className="account-page">
      <header className="account-heading">
        <h1>내 정보</h1>
        <p>로그인한 계정의 소속기관과 역할을 확인해 주세요.</p>
      </header>
      <div className="account-grid">
        <section className="card account-card">
          <h2>기본 정보</h2>
          {profile.error ? <ErrorState message={profile.error} onRetry={profile.reload} /> : profile.loading || !user ? (
            <p className="account-help" role="status">계정 정보를 불러오는 중…</p>
          ) : (
            <dl className="account-profile">
              <div><dt>이름</dt><dd>{user.name}</dd></div>
              <div><dt>소속기관</dt><dd>{user.organizationName || '기관명 정보가 제공되지 않았어요'}</dd></div>
              <div><dt>역할</dt><dd>{ROLE_LABEL[user.role]}</dd></div>
              {user.examName && <div><dt>시험</dt><dd>{user.examName}</dd></div>}
              {user.enrollmentStatus && <div><dt>등록 상태</dt><dd>{user.enrollmentStatus === 'APPROVED' ? '승인됨' : '승인 대기'}</dd></div>}
              {user.credentialExpiresAt && <div><dt>개인 코드 만료</dt><dd>{new Date(user.credentialExpiresAt).toLocaleString('ko-KR')}</dd></div>}
            </dl>
          )}
          <p className="account-help">이름·이메일 수정은 현재 지원하지 않아요. 정보 변경이 필요하면 운영팀에 문의해 주세요.</p>
          {editing && <Link to="/account" className="btn">내 정보로 돌아가기</Link>}
        </section>
        <section className="card account-card">
          <h2>계정 이용 안내</h2>
          {user?.role === 'proctor' && (
            <>
              <p className="account-help">본부에서 새 시험의 초대 코드를 받았다면 등록해 주세요. 개인 접속 코드는 시험마다 발급돼요.</p>
              <Link to="/join" className="btn btn-primary">시험 초대 코드 등록</Link>
            </>
          )}
          {user?.role === 'hq_admin'
            ? <p className="account-code-help">로그인 이력 조회는 현재 지원하지 않아요. 기관 계정 정보 변경은 운영팀에 문의해 주세요.</p>
            : <p className="account-code-help">로그인 이력과 기존 코드 조회는 현재 지원하지 않아요. 개인 코드를 분실하면 본부에 재발급을 요청해 주세요.</p>}
          <p className="account-help">공용 기기에서는 사용 후 로그아웃해 주세요.</p>
          <button type="button" className="btn" onClick={() => setConfirmLogout(true)}>로그아웃</button>
          <LogoutDialog open={confirmLogout} onClose={() => setConfirmLogout(false)} />
        </section>
      </div>
    </Page>
  );
}
