import { useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import type { Exam, User } from '../api';
import { useAuth } from '../app/authContext';
import { useEditProtection } from '../app/editProtection';
import { ROLE_HOME, ROLE_LABEL, ROLE_NAV, shellClassFor, shellClassesFor, type NavIcon } from '../app/roles';
import { Logo } from './Logo';
import { Modal } from './ui';
import { isOpen } from '../pages/hq/hqModel';
import { useHqView } from '../pages/hq/hqView';
import { SERVICE_API, hasServiceToken } from '../api/service';
import { proctorHome } from '../api/proctorHome';
import { useVideoWorkflow } from '../app/videoWorkflow';
import { AlertSoundToggle, ProctorAlertListener } from '../app/proctorAlerts';
import { ProctorRelayBell } from './ProctorRelayBell';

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
  calendar: CalendarIcon,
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
        {/* 본부 계정은 내 정보에서도 다른 본부 화면과 같은 "메뉴" 제목을 쓴다 */}
        <p className="side-label">{user.role === 'hq_admin' && shellClass ? '메뉴' : 'MENU'}</p>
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
                <Icon /> {item.label}
              </NavLink>
            );
          })}
        </nav>
        {user.role === 'proctor' && (video.extracting || video.analyzing || video.result || video.error) && (
          // 메뉴와 구분되는 작은 카드: 상태 점(진행 파랑·완료 초록·확인 필요 빨강) + 분석 중이면 진행 막대. 카드 전체가 영상 등록으로 가는 링크
          <Link
            className={`video-workflow-link video-workflow--${video.error && !video.analyzing && !video.extracting ? 'error' : video.extracting || video.analyzing ? 'busy' : 'done'}`}
            to={video.roomScope?.startsWith('server:') ? `/setup/room?room=${encodeURIComponent(video.roomScope.slice(7))}` : '/setup/room'}
            aria-live="polite"
          >
            <span>{video.extracting ? '영상 준비 중' : video.analyzing ? '영상 배치 분석 중' : video.error ? '영상 등록 확인 필요' : '영상 분석 완료'}</span>
            {video.analyzing && (
              <i className="video-workflow-bar" aria-hidden="true">
                <b style={{ width: `${Math.round(Math.min(1, Math.max(0, video.job?.progress ?? 0)) * 100)}%` }} />
              </i>
            )}
            <small>{video.analyzing ? `${Math.round((video.job?.progress ?? 0) * 100)}% · 진행 보기 →` : video.extracting ? '진행 보기 →' : video.error ? '다시 확인 →' : '결과 확인 →'}</small>
          </Link>
        )}
        <hr className="side-sep" />
        {user.role === 'proctor' ? <ProctorSide /> : <HqSide />}
        <SideUser user={user} />
      </aside>
      <div className="main">
        <Outlet />
      </div>
    </div>
  );
}

/** 감독관: 다가오는 시험 */
function ProctorSide() {
  const [exam, setExam] = useState<Exam | null>(null);

  useEffect(() => {
    proctorHome().then((h) => setExam(h.exam)).catch(() => setExam(null));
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
  const view = useHqView();
  // 실시간 탐지에서 지금 보고 있는 고사실을 표시한다
  const location = useLocation();
  const currentRoom = location.pathname === '/hq/live' ? new URLSearchParams(location.search).get('room') : null;
  // 미처리 사건 중 위험이 있으면 빨강·확인 필요, 의심만 있으면 주황·의심 (S15P31B104-224)
  // 고사실이 많아도 확인할 곳이 위에 오도록 위험 → 의심 → 정상 순, 같은 단계는 원래(이름) 순서 (S15P31B104-225)
  const rows = view.rooms.map((room, index) => {
    const open = view.incidents.filter((incident) => incident.roomId === room.roomId && isOpen(incident));
    const high = open.some((incident) => incident.kind === 'high');
    return { room, open, high, rank: high ? 0 : open.length ? 1 : 2, index };
  }).sort((a, b) => a.rank - b.rank || a.index - b.index);
  const attention = rows.filter((row) => row.open.length).length;
  return (
    <>
      <p className="side-label">고사실 {view.rooms.length}{attention > 0 && <b className="hq-side-attention"> · 미처리 {attention}곳</b>}</p>
      {/* 메뉴·계정은 제자리에 두고 고사실 목록만 사이드바 안에서 스크롤 (hq.css) */}
      <div className="hq-side-rooms">
        {rows.map(({ room, open, high }) => (
          <Link key={room.roomId} className="hq-side-room" to={`/hq/live?room=${encodeURIComponent(room.roomId)}`} aria-current={room.roomId === currentRoom ? 'page' : undefined}>
            <span>{high ? '🔴' : open.length ? '🟠' : '🟢'}　{room.label}</span>
            {/* 미처리가 있으면 상태 글자를 색으로, 건수를 배지로 (넓은 화면에서 고사실 탭 줄 대신 눈에 띄게) */}
            <small className={high ? 'danger' : open.length ? 'warn' : undefined}>{high ? '확인 필요' : open.length ? '의심' : '정상'}{open.length > 0 && <b className="hq-side-count">{open.length}</b>}</small>
          </Link>
        ))}
      </div>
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
        {/* 문 밖으로 나가는 화살표. 글자만 있던 로그아웃을 알림음 줄과 같은 모양으로 맞춘다 (S15P31B104-112) */}
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d="M6.5 2.5H3.5v11h3M10 5l3 3-3 3M13 8H6.5" />
        </svg>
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
  const { user } = useAuth();
  // 서버 계정 감독관에게만 본부 전달 알림 종을 둔다
  const bell = user?.role === 'proctor' && SERVICE_API && hasServiceToken() && user.subjectId ? <ProctorRelayBell operatorId={user.subjectId} roomIds={user.roomIds ?? []} /> : null;
  const now = new Date();
  const date = `${WEEK[now.getDay()]} · ${now.getFullYear()}.${String(now.getMonth() + 1).padStart(2, '0')}.${String(now.getDate()).padStart(2, '0')}`;
  const last = crumbs[crumbs.length - 1];
  return (
    <>
      <header className="topbar">
        <div className="crumbs">
          {crumbs.slice(0, -1).join(' / ')} /<b>{last}</b>
        </div>
        <div className="topbar-right">
          <span className="topbar-date">{date}</span>
          {bell}
        </div>
      </header>
      <main className={`page ${className}`}>{children}</main>
    </>
  );
}
