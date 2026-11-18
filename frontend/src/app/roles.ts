import type { Role } from '../api/types';

/**
 * 역할별 시작 화면과 사이드바 메뉴.
 * 감독관은 고사실 사전 세팅만, 시험장 본부는 시험 진행(대시보드·실시간 탐지)과 리포트를 본다.
 */
export const ROLE_HOME: Record<Role, string> = {
  proctor: '/',
  hq_admin: '/hq',
};

export const ROLE_LABEL: Record<Role, string> = {
  proctor: '감독관',
  hq_admin: '본부 관리자',
};

export type NavIcon = 'home' | 'room' | 'dashboard' | 'live' | 'report' | 'calendar';

export interface NavItem {
  to: string;
  label: string;
  icon: NavIcon;
  /** 이 경로로 시작하는 하위 화면에서도 메뉴를 켠다 */
  matchPrefix?: string;
}

export const ROLE_NAV: Record<Role, NavItem[]> = {
  proctor: [
    { to: '/', label: '홈', icon: 'home' },
    // 고사실은 아직 안 끝난 다음 사전 세팅 단계로 보낸다 (pages/setup/SetupEntry)
    { to: '/setup', label: '고사실', icon: 'room', matchPrefix: '/setup' },
    { to: '/live', label: '실시간 탐지', icon: 'live' },
  ],
  hq_admin: [
    { to: '/hq', label: '대시보드', icon: 'dashboard' },
    { to: '/hq/exams/new', label: '시험 만들기', icon: 'calendar' },
    { to: '/hq/proctors', label: '감독관 관리', icon: 'room' },
    { to: '/hq/live', label: '실시간 탐지', icon: 'live' },
    { to: '/hq/reports', label: '리포트', icon: 'report' },
  ],
};

/** 로그인 전에 가려던 경로가 있으면 그리로, 없으면 역할의 시작 화면으로 */
export function homeAfterLogin(role: Role, from: string | undefined) {
  if (from && from !== '/login' && canVisit(role, from)) return from;
  return ROLE_HOME[role];
}

/**
 * 감독관 화면별 사이드바 모양. 감독관 홈 모양(proctor-home-shell)을 같이 쓴다.
 * 화면별 클래스(video-import-shell 등)는 화면별 예외를 붙이는 자리다.
 * 여기에 없는 경로(하위 화면 포함)는 기존 사이드바·로고 그대로. Map 이라 'constructor' 같은 상속 키에 걸리지 않는다
 */
const PROCTOR_SHELL = new Map<string, string>([
  ['/', 'proctor-home-shell'],
  ['/setup/room', 'proctor-home-shell video-import-shell'],
  // LiDAR 로 등록은 영상 등록의 다른 방법이라 같은 화면 틀을 쓴다 (S15P31B104-112)
  ['/setup/room/lidar', 'proctor-home-shell video-import-shell'],
  // 사진으로 등록도 다른 등록 방법이라 같은 사이드바를 쓴다 (S15P31B104-215)
  ['/setup/room/photo', 'proctor-home-shell photo-import-shell'],
  ['/setup/layout', 'proctor-home-shell layout-editor-shell'],
  ['/setup/sensors', 'proctor-home-shell sensor-connect-shell'],
  ['/setup/placement', 'proctor-home-shell placement-shell'],
  ['/setup/detect-test', 'proctor-home-shell detection-shell'],
  // 사이드바 "고사실" 입구. 다음 화면으로 넘어가기 전 잠깐 보이는 동안에도 홈·준비 화면과 같은 사이드바를 쓴다
  ['/setup', 'proctor-home-shell'],
  ['/live', 'proctor-home-shell'],
]);

/** 이 역할·경로에 쓸 사이드바 클래스. 끝 슬래시(/setup/layout/)는 같은 화면으로 본다. 없으면 undefined */
export function shellClassFor(role: Role, pathname: string) {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, '') || '/' : pathname;
  if ((role === 'proctor' || role === 'hq_admin') && (path === '/account' || path === '/account/edit')) return 'account-shell';
  if (role === 'hq_admin') {
    if (path === '/hq') return 'hq-dashboard-shell';
    if (path === '/hq/live') return 'hq-live-shell';
    if (path === '/hq/reports') return 'hq-report-list-shell';
    if (/^\/hq\/reports\/[^/]+$/.test(path)) return 'hq-report-detail-shell';
    if (/^\/hq\/summary\/[1-9]\d*$/.test(path)) return 'hq-summary-shell';
    // 감독관 관리도 대시보드와 같은 새 틀을 쓴다 (예전 사이드바·로고가 남아 있던 화면, S15P31B104-194)
    if (path === '/hq/proctors') return 'hq-proctors-shell';
    // 시험 만들기도 같은 새 틀 (S15P31B104-234)
    if (path === '/hq/exams/new') return 'hq-exam-create-shell';
    return undefined;
  }
  if (role !== 'proctor') return undefined;
  return PROCTOR_SHELL.get(path);
}

/** 감독관 홈과 준비 화면. 같은 사이드바 폭·로고·메뉴 크기(proctor-flow-shell)를 쓴다. 본부·계정은 제외 */
// 사진 등록·탐지 시험도 같은 사이드바를 쓴다 — 화면마다 로고·메뉴 크기가 바뀌지 않게 (S15P31B104-215)
const PROCTOR_FLOW_PATHS = ['/', '/setup/room', '/setup/layout', '/setup/sensors', '/setup/placement', '/setup/room/photo', '/setup/detect-test'];
const PROCTOR_FLOW_SHELLS = new Set(PROCTOR_FLOW_PATHS.map((path) => PROCTOR_SHELL.get(path)));

/** 내 정보·종료 요약·리포트 목록/상세처럼 같은 간결한 화면 틀(design-shell--compact)을 쓰는 클래스 */
const COMPACT_SHELLS = new Set(['account-shell', 'hq-summary-shell', 'hq-report-list-shell', 'hq-report-detail-shell']);

/**
 * 셸에 붙일 화면 틀 클래스 전체. 시안 화면이면 공통 design-shell(필요하면 compact)과 화면 클래스를 함께 반환한다.
 * 감독관 홈과 01~05 준비 화면에는 공통 사이드바(proctor-flow-shell)를 덧붙인다.
 * 시안 미적용 경로는 undefined로, 기존 사이드바·로고를 그대로 쓴다.
 */
export function shellClassesFor(role: Role, pathname: string) {
  const shellClass = shellClassFor(role, pathname);
  if (!shellClass) return undefined;
  // 본부 화면은 모두 대시보드와 같은 사이드바(메뉴·고사실 목록)와 위쪽 바 모양(hq-dashboard-shell)을 함께 쓴다 (S15P31B104-194)
  if (role === 'hq_admin' && shellClass.startsWith('hq-')) return shellClass === 'hq-dashboard-shell' ? `design-shell ${shellClass}` : `design-shell hq-dashboard-shell ${shellClass}`;
  // 본부 계정의 내 정보도 다른 본부 화면과 같은 사이드바(메뉴·고사실 목록)를 쓴다. compact 틀은 고사실 목록을 숨겨 사이드바가 달라진다 (S15P31B104-200)
  if (role === 'hq_admin' && shellClass === 'account-shell') return `design-shell hq-dashboard-shell ${shellClass}`;
  // 감독관 계정의 내 정보도 홈·준비 화면과 같은 사이드바(proctor-home-shell·proctor-flow-shell)를 쓴다. compact 틀이면 로고·메뉴 크기가 달라진다
  if (role === 'proctor' && shellClass === 'account-shell') return `design-shell proctor-home-shell proctor-flow-shell ${shellClass}`;
  if (COMPACT_SHELLS.has(shellClass)) return `design-shell design-shell--compact ${shellClass}`;
  return PROCTOR_FLOW_SHELLS.has(shellClass) ? `design-shell ${shellClass} proctor-flow-shell` : `design-shell ${shellClass}`;
}

/** 경로가 이 역할의 화면인지. 마이페이지는 두 역할 공통 */
export function canVisit(role: Role, path: string) {
  if (path.startsWith('/account')) return true;
  const isHq = path === '/hq' || path.startsWith('/hq/');
  return role === 'hq_admin' ? isHq : !isHq;
}
