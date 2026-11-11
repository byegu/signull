import { useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api, USE_MOCK, type Exam, type User } from '../api';
import { resetMockDb } from '../api/mock/db';
import { setToken } from '../api/token';
import { saveDraft } from '../lib/scan/draftStore';
import { useAuth } from '../app/authContext';
import { useEditProtection } from '../app/editProtection';
import { ROLE_HOME, ROLE_LABEL, ROLE_NAV, shellClassFor, shellClassesFor, type NavIcon } from '../app/roles';
import { Logo } from './Logo';
import { Modal } from './ui';
import { HQ_ROOMS, isOpen, resetHqState } from '../pages/hq/hqMock';
import { useHq } from '../pages/hq/HqState';
import { SERVICE_API, hasServiceToken, isServerProctor } from '../api/service';
import { useVideoWorkflow } from '../app/videoWorkflow';
import { AlertSoundToggle, ProctorAlertListener } from '../app/proctorAlerts';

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
function DashboardIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden>
      <rect x="2" y="2" width="5" height="5" rx="1" />
      <rect x="9" y="2" width="5" height="5" rx="1" />
      <rect x="2" y="9" width="5" height="5" rx="1" />
      <rect x="9" y="9" width="5" height="5" rx="1" />
    </svg>
  );
}
function LiveIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" aria-hidden>
      <circle cx="8" cy="8" r="1.3" />
      <path d="M5.2 5.2a4 4 0 0 0 0 5.6M10.8 5.2a4 4 0 0 1 0 5.6M3.1 3.1a7 7 0 0 0 0 9.8M12.9 3.1a7 7 0 0 1 0 9.8" />
    </svg>
  );
}
function ReportIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" aria-hidden>
      <path d="M2 14h12M4.5 11.5V8M8 11.5V4M11.5 11.5V6.5" />
    </svg>
  );
}

const NAV_ICON: Record<NavIcon, () => ReactNode> = {
  home: HomeIcon,
  room: RoomIcon,
  dashboard: DashboardIcon,
  live: LiveIcon,
  report: ReportIcon,
};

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
  const { state: video } = useVideoWorkflow();
  const { pathname } = useLocation();
  if (!user) return null;
  const home = ROLE_HOME[user.role];
  // 피그마 시안을 적용한 화면만 새 사이드바 모양·로고를 쓴다 (app/roles.ts 의 경로 표)
  const shellClass = shellClassFor(user.role, pathname);

  return (
    <div className={`shell ${shellClassesFor(user.role, pathname) ?? ''}`}>
      {liveAlerts(user) && <ProctorAlertListener user={user} />}
      <aside className="sidebar">
        <Link to={home} aria-label="홈">
          {shellClass ? <img className="home-logo" src="/images/signull-logo.png" width="82" height="48" alt="Signull" /> : <Logo />}
        </Link>
        <p className="side-label">{shellClass === 'hq-dashboard-shell' ? '메뉴' : 'MENU'}</p>
        <nav className="side-nav">
          {ROLE_NAV[user.role].map((item) => {
            const Icon = NAV_ICON[item.icon];
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={!item.matchPrefix}
                className={item.matchPrefix ? () => (pathname.startsWith(item.matchPrefix!) ? 'active' : '') : undefined}
              >
                <Icon /> {user.role === 'hq_admin' && SERVICE_API && hasServiceToken() && item.to === '/hq/live' ? '고사실 상세' : item.label}
              </NavLink>
            );
          })}
        </nav>
        {user.role === 'proctor' && (video.extracting || video.analyzing || video.result || video.error) && (
          <Link className="video-workflow-link" to={video.roomScope?.startsWith('server:') ? `/setup/room?room=${encodeURIComponent(video.roomScope.slice(7))}` : '/setup/room'} aria-live="polite">
            <span>{video.extracting ? '영상 준비 중' : video.analyzing ? '영상 배치 분석 중' : video.error ? '영상 등록 확인 필요' : '영상 분석 완료'}</span>
            <small>{video.analyzing ? `${Math.round((video.job?.progress ?? 0) * 100)}% · 진행 확인` : '영상 등록으로 돌아가기'}</small>
          </Link>
        )}
        <hr className="side-sep" />
        {user.role === 'proctor' ? isServerProctor(user) ? <div className="upcoming">{user.examName}</div> : <ProctorSide /> : <HqSide />}
        <SideUser user={user} />
      </aside>
      <div className="main">
        <Outlet />
      </div>
      {USE_MOCK && !hasServiceToken() && (
        <button
          className="mock-tag"
          title="목업 데이터를 처음 상태로 되돌립니다"
          onClick={() => {
            if (confirm('목업 데이터를 초기화할까요? (로그아웃됩니다)')) {
              resetMockDb();
              resetHqState();
              saveDraft(null);
              setToken(null);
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

/** 감독관: 다가오는 시험 */
function ProctorSide() {
  const [exam, setExam] = useState<Exam | null>(null);

  useEffect(() => {
    api.getHome().then((h) => setExam(h.exam)).catch(() => setExam(null));
  }, []);

  return (
    <>
      <p className="side-label">UPCOMING</p>
      {exam && (
        <div className="upcoming">
          <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <CalendarIcon /> {shortExamName(exam.name)}
          </span>
          <span>{exam.examDate.slice(5).replace('-', '.')}</span>
        </div>
      )}
    </>
  );
}

/** 시험장 본부: 고사실 목록과 상태가 들어갈 자리. 본부 API 계약(교시·고사실 상태)이 정해지면 채운다 */
function HqSide() {
  const { state } = useHq();
  if (SERVICE_API && hasServiceToken()) return <><p className="side-label">서버 데이터</p><Link className="hq-side-room" to="/hq"><span>기관 고사실 현황</span><small>저장 정보 자동 갱신</small></Link></>;
  if (!USE_MOCK) return null;
  return (
    <>
      <p className="side-label">고사실 · {HQ_ROOMS.length}</p>
      {HQ_ROOMS.map((room) => {
        const warning = state.incidents.some((incident) => incident.roomId === room.roomId && isOpen(incident));
        return (
          <Link key={room.roomId} className="hq-side-room" to={`/hq/live?room=${room.roomId}`}>
            <span>{warning ? '🔴' : '🟢'}　{room.label}</span>
            <small>{warning ? '확인 필요' : '정상'}</small>
          </Link>
        );
      })}
    </>
  );
}

/** 실시간 알림을 받는 계정: 감독관(목업 포함)과 서버 계정 본부·기관. 알림을 받으면 알림음 끄기도 보여 준다 */
const liveAlerts = (user: User) => user.role === 'proctor' || (SERVICE_API && hasServiceToken());

function SideUser({ user }: { user: User }) {
  const [confirmLogout, setConfirmLogout] = useState(false);
  return (
    <div className="side-user">
      <Link to="/account">
        <b>{user.name}</b>
        <span>
          {[ROLE_LABEL[user.role], user.organizationName].filter(Boolean).join(' · ')}
        </span>
      </Link>
      {liveAlerts(user) && <AlertSoundToggle />}
      <button
        type="button"
        className="link side-logout"
        onClick={() => setConfirmLogout(true)}
      >
        로그아웃
      </button>
      <LogoutDialog open={confirmLogout} onClose={() => setConfirmLogout(false)} />
    </div>
  );
}

/** 로그아웃 확인 창. 사이드바와 내 정보 화면이 같은 확인 절차를 쓴다. */
export function LogoutDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { logout } = useAuth();
  const protection = useEditProtection();
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  return (
    <Modal open={open} title="로그아웃하시겠어요?" className="logout-modal" onClose={() => !busy && onClose()} actions={<>
      <button type="button" className="btn" disabled={busy} onClick={onClose}>취소</button>
      <button type="button" className="btn btn-primary" disabled={busy || protection.busy} onClick={async () => {
        setBusy(true);
        try {
          await logout();
        } catch {
          // AuthProvider가 서버 오류에도 로컬 인증 정보를 정리한다.
        } finally {
          navigate('/login', { replace: true });
        }
      }}>{busy ? '로그아웃 중…' : '로그아웃'}</button>
    </>}>
      <p>현재 계정에서 로그아웃하고 접속 화면으로 이동합니다.</p>
      {protection.dirty && <p>저장하지 않은 편집 내용은 사라져요. 내용을 유지하려면 취소하고 먼저 저장해 주세요.</p>}
      {protection.busy && <p role="status">저장 중이에요. 저장이 끝난 뒤 로그아웃해 주세요.</p>}
    </Modal>
  );
}

const WEEK = ['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'];

export function Page({ crumbs, children, className = '' }: { crumbs: string[]; children: ReactNode; className?: string }) {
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
      <main className={`page ${className}`}>{children}</main>
    </>
  );
}
