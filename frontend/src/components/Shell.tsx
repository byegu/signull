import { useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { api, USE_MOCK, type Exam } from '../api';
import { resetMockDb } from '../api/mock/db';
import { saveDraft } from '../lib/scan/draftStore';
import { useAuth } from '../app/authContext';
import { Logo } from './Logo';

const ROLE_LABEL = { proctor: '감독관', hq_admin: '본부 관리자' } as const;

function HomeIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden>
      <path d="M2.5 7 8 2.5 13.5 7v6.5h-3.5V10h-4v3.5H2.5z" strokeLinejoin="round" />
    </svg>
  );
}
function RoomIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden>
      <rect x="2" y="3" width="12" height="10" rx="1.5" />
      <path d="M5 6.5h2M9 6.5h2M5 9.5h2M9 9.5h2" />
    </svg>
  );
}
function CalendarIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden>
      <rect x="2" y="3" width="12" height="11" rx="1.5" />
      <path d="M2 6.5h12M5 1.5v3M11 1.5v3" />
    </svg>
  );
}

/** "2026 대학수학능력시험" → "2026 수능" */
function shortExamName(name: string) {
  return name.replace('대학수학능력시험', '수능');
}

export function Shell() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const [exam, setExam] = useState<Exam | null>(null);

  useEffect(() => {
    api.getHome().then((h) => setExam(h.exam)).catch(() => setExam(null));
  }, []);

  return (
    <div className="shell">
      <aside className="sidebar">
        <Link to="/" aria-label="홈">
          <Logo />
        </Link>
        <p className="side-label">MENU</p>
        <nav className="side-nav">
          <NavLink to="/" end>
            <HomeIcon /> 홈
          </NavLink>
          <NavLink to="/setup/room" className={() => (pathname.startsWith('/setup') ? 'active' : '')}>
            <RoomIcon /> 고사실
          </NavLink>
        </nav>
        <hr className="side-sep" />
        <p className="side-label">UPCOMING</p>
        {exam && (
          <div className="upcoming">
            <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <CalendarIcon /> {shortExamName(exam.name)}
            </span>
            <span>{exam.examDate.slice(5).replace('-', '.')}</span>
          </div>
        )}
        {user && (
          <Link to="/account" className="side-user">
            <b>{user.name}</b>
            <span>
              {ROLE_LABEL[user.role]} · {user.organizationName}
            </span>
          </Link>
        )}
      </aside>
      <div className="main">
        <Outlet />
      </div>
      {USE_MOCK && (
        <button
          className="mock-tag"
          title="목업 데이터를 처음 상태로 되돌립니다"
          onClick={() => {
            if (confirm('목업 데이터를 초기화할까요? (로그아웃됩니다)')) {
              resetMockDb();
              saveDraft(null);
              localStorage.removeItem('signull.token');
              location.href = '/login';
            }
          }}
        >
          MOCK · 초기화
        </button>
      )}
    </div>
  );
}

const WEEK = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];

export function Page({ crumbs, children }: { crumbs: string[]; children: ReactNode }) {
  const now = new Date();
  const date = `${WEEK[now.getDay()]} · ${now.getFullYear()}.${String(now.getMonth() + 1).padStart(2, '0')}.${String(now.getDate()).padStart(2, '0')}`;
  const last = crumbs[crumbs.length - 1];
  return (
    <>
      <header className="topbar">
        <div className="crumbs">
          {crumbs.slice(0, -1).join(' / ')} /<b>{last}</b>
        </div>
        <span className="topbar-date">{date}</span>
      </header>
      <main className="page">{children}</main>
    </>
  );
}
