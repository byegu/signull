import { describe, expect, it } from 'vitest';
import { canVisit, homeAfterLogin, shellClassesFor, shellClassFor } from './roles';

describe('shellClassFor', () => {
  it('두 역할의 내 정보·수정 경로에만 계정 화면 틀을 적용한다', () => {
    for (const role of ['proctor', 'hq_admin'] as const) {
      expect(shellClassFor(role, '/account')).toBe('account-shell');
      expect(shellClassFor(role, '/account/edit/')).toBe('account-shell');
      expect(shellClassFor(role, '/account/unknown')).toBeUndefined();
      expect(shellClassFor(role, '/account/edit/extra')).toBeUndefined();
    }
  });
  it('피그마 시안을 적용한 감독관 화면만 새 사이드바 클래스를 쓴다', () => {
    expect(shellClassFor('proctor', '/')).toBe('proctor-home-shell');
    expect(shellClassFor('proctor', '/setup/room')).toBe('proctor-home-shell video-import-shell');
    expect(shellClassFor('proctor', '/setup/layout')).toBe('proctor-home-shell layout-editor-shell');
    expect(shellClassFor('proctor', '/setup/sensors')).toBe('proctor-home-shell sensor-connect-shell');
    expect(shellClassFor('proctor', '/setup/placement')).toBe('proctor-home-shell placement-shell');
    expect(shellClassFor('proctor', '/setup/baseline')).toBe('proctor-home-shell baseline-shell');
    expect(shellClassFor('proctor', '/setup/detect-test')).toBe('proctor-home-shell detection-shell');
  });

  it('끝 슬래시는 같은 화면으로 본다', () => {
    expect(shellClassFor('proctor', '/setup/layout/')).toBe('proctor-home-shell layout-editor-shell');
    expect(shellClassFor('proctor', '/setup/placement//')).toBe('proctor-home-shell placement-shell');
    expect(shellClassFor('proctor', '/setup/baseline/')).toBe('proctor-home-shell baseline-shell');
    expect(shellClassFor('proctor', '/setup/detect-test/')).toBe('proctor-home-shell detection-shell');
  });

  it('LiDAR 로 등록은 영상 등록과 같은 화면 틀·사이드바를 쓴다', () => {
    expect(shellClassFor('proctor', '/setup/room/lidar')).toBe('proctor-home-shell video-import-shell');
    expect(shellClassesFor('proctor', '/setup/room/lidar/')).toContain('proctor-flow-shell');
  });

  it('사이드바 "고사실" 입구(/setup)도 홈·준비 화면과 같은 사이드바를 쓴다', () => {
    expect(shellClassFor('proctor', '/setup')).toBe('proctor-home-shell');
    expect(shellClassFor('proctor', '/setup/')).toBe('proctor-home-shell');
    expect(shellClassesFor('proctor', '/setup')).toContain('proctor-flow-shell');
  });

  it('하위 화면·다른 화면은 기존 사이드바 그대로', () => {
    expect(shellClassFor('proctor', '/setup/baseline/unknown')).toBeUndefined();
    expect(shellClassFor('proctor', '/account/unknown')).toBeUndefined();
  });

  it('객체에서 상속된 키 이름의 경로에 걸리지 않는다', () => {
    expect(shellClassFor('proctor', 'constructor')).toBeUndefined();
    expect(shellClassFor('proctor', '/__proto__')).toBeUndefined();
    expect(shellClassFor('proctor', 'toString')).toBeUndefined();
  });

  it('본부 대시보드·실시간에 각 화면 틀을 쓴다', () => {
    expect(shellClassFor('hq_admin', '/hq')).toBe('hq-dashboard-shell');
    expect(shellClassFor('hq_admin', '/hq/')).toBe('hq-dashboard-shell');
    expect(shellClassFor('hq_admin', '/hq/live')).toBe('hq-live-shell');
    expect(shellClassFor('hq_admin', '/hq/live/')).toBe('hq-live-shell');
    expect(shellClassFor('hq_admin', '/hq/live/unknown')).toBeUndefined();
    expect(shellClassFor('hq_admin', '/')).toBeUndefined();
    expect(shellClassFor('hq_admin', '/setup/layout')).toBeUndefined();
  });

  it('리포트 목록에는 목록 화면 틀을 적용한다', () => {
    expect(shellClassFor('hq_admin', '/hq/reports')).toBe('hq-report-list-shell');
    expect(shellClassFor('hq_admin', '/hq/reports/')).toBe('hq-report-list-shell');
    expect(shellClassFor('proctor', '/hq/reports')).toBeUndefined();
  });

  it('리포트 상세는 한 개의 ID 경로에만 전용 화면 틀을 적용한다', () => {
    expect(shellClassFor('hq_admin', '/hq/reports/r-2-B')).toBe('hq-report-detail-shell');
    expect(shellClassFor('hq_admin', '/hq/reports/r-1-A/')).toBe('hq-report-detail-shell');
    expect(shellClassFor('hq_admin', '/hq/reports/unknown')).toBe('hq-report-detail-shell');
    expect(shellClassFor('hq_admin', '/hq/reports/r-2-B/extra')).toBeUndefined();
    expect(shellClassFor('proctor', '/hq/reports/r-2-B')).toBeUndefined();
  });

  it('본부 종료 요약의 교시 경로만 전용 화면 틀을 적용한다', () => {
    expect(shellClassFor('hq_admin', '/hq/summary/1')).toBe('hq-summary-shell');
    expect(shellClassFor('hq_admin', '/hq/summary/2/')).toBe('hq-summary-shell');
    for (const path of ['/hq/summary', '/hq/summary/0', '/hq/summary/2/unknown', '/hq/summary/abc']) {
      expect(shellClassFor('hq_admin', path)).toBeUndefined();
    }
    expect(shellClassFor('proctor', '/hq/summary/2')).toBeUndefined();
  });
});

describe('shellClassesFor', () => {
  // 감독관 계정의 내 정보도 홈과 같은 사이드바를 쓴다
  it('감독관 내 정보는 홈 사이드바 틀을 함께 붙이고 compact는 쓰지 않는다', () => {
    expect(shellClassesFor('proctor', '/account')).toBe('design-shell proctor-home-shell proctor-flow-shell account-shell');
    expect(shellClassesFor('proctor', '/account/edit/')).toBe('design-shell proctor-home-shell proctor-flow-shell account-shell');
  });

  // 본부 계정의 내 정보는 다른 본부 화면과 같은 사이드바를 쓴다 (S15P31B104-200)
  it('본부 내 정보는 대시보드 틀을 함께 붙이고 compact는 쓰지 않는다', () => {
    expect(shellClassesFor('hq_admin', '/account')).toBe('design-shell hq-dashboard-shell account-shell');
    expect(shellClassesFor('hq_admin', '/account/edit/')).toBe('design-shell hq-dashboard-shell account-shell');
  });

  // 본부 화면은 모두 대시보드와 같은 사이드바·위쪽 바(hq-dashboard-shell)를 함께 쓴다 (S15P31B104-194)
  it('본부 화면은 모두 대시보드 틀을 함께 붙이고 compact는 쓰지 않는다', () => {
    expect(shellClassesFor('hq_admin', '/hq')).toBe('design-shell hq-dashboard-shell');
    expect(shellClassesFor('hq_admin', '/hq/live')).toBe('design-shell hq-dashboard-shell hq-live-shell');
    expect(shellClassesFor('hq_admin', '/hq/proctors')).toBe('design-shell hq-dashboard-shell hq-proctors-shell');
    expect(shellClassesFor('hq_admin', '/hq/summary/2')).toBe('design-shell hq-dashboard-shell hq-summary-shell');
    expect(shellClassesFor('hq_admin', '/hq/reports')).toBe('design-shell hq-dashboard-shell hq-report-list-shell');
    expect(shellClassesFor('hq_admin', '/hq/reports/r-2-B')).toBe('design-shell hq-dashboard-shell hq-report-detail-shell');
  });

  it('감독관 탐지 시험에는 공통 틀과 공통 사이드바를 붙이고 compact는 제외한다', () => {
    expect(shellClassesFor('proctor', '/setup/detect-test')).toBe('design-shell proctor-home-shell detection-shell proctor-flow-shell');
  });

  // 사진 등록·탐지 시험도 다른 준비 화면과 같은 사이드바 (S15P31B104-215)
  it('감독관 사진 등록도 홈·준비 화면과 같은 사이드바를 쓴다', () => {
    expect(shellClassFor('proctor', '/setup/room/photo')).toBe('proctor-home-shell photo-import-shell');
    expect(shellClassesFor('proctor', '/setup/room/photo/')).toBe('design-shell proctor-home-shell photo-import-shell proctor-flow-shell');
  });

  it('감독관 홈과 01~05 준비 화면에만 공통 사이드바를 붙인다', () => {
    expect(shellClassesFor('proctor', '/')).toBe('design-shell proctor-home-shell proctor-flow-shell');
    expect(shellClassesFor('proctor', '/setup/room')).toBe('design-shell proctor-home-shell video-import-shell proctor-flow-shell');
    expect(shellClassesFor('proctor', '/setup/layout/')).toBe('design-shell proctor-home-shell layout-editor-shell proctor-flow-shell');
    expect(shellClassesFor('proctor', '/setup/sensors')).toBe('design-shell proctor-home-shell sensor-connect-shell proctor-flow-shell');
    expect(shellClassesFor('proctor', '/setup/placement')).toBe('design-shell proctor-home-shell placement-shell proctor-flow-shell');
    expect(shellClassesFor('proctor', '/setup/baseline')).toBe('design-shell proctor-home-shell baseline-shell proctor-flow-shell');
    for (const [role, path] of [
      ['hq_admin', '/hq'],
      ['hq_admin', '/hq/live'],
      ['hq_admin', '/hq/reports'],
      ['hq_admin', '/account'],
    ] as const) {
      expect(shellClassesFor(role, path)).not.toContain('proctor-flow-shell');
    }
  });

  it('시안 미적용 경로에는 화면 틀 클래스를 붙이지 않는다', () => {
    for (const [role, path] of [
      ['proctor', '/account/unknown'],
      ['proctor', '/hq/reports'],
      ['hq_admin', '/hq/summary/0'],
      ['hq_admin', '/hq/reports/r-2-B/extra'],
    ] as const) {
      expect(shellClassesFor(role, path)).toBeUndefined();
    }
  });
});

describe('canVisit', () => {
  it('감독관은 본부 화면에 못 들어간다', () => {
    expect(canVisit('proctor', '/')).toBe(true);
    expect(canVisit('proctor', '/setup/room')).toBe(true);
    expect(canVisit('proctor', '/hq')).toBe(false);
    expect(canVisit('proctor', '/hq/live')).toBe(false);
  });

  it('본부는 감독관 화면에 못 들어간다', () => {
    expect(canVisit('hq_admin', '/hq')).toBe(true);
    expect(canVisit('hq_admin', '/hq/reports')).toBe(true);
    expect(canVisit('hq_admin', '/')).toBe(false);
    expect(canVisit('hq_admin', '/setup/layout')).toBe(false);
  });

  it('마이페이지는 두 역할 공통', () => {
    expect(canVisit('proctor', '/account')).toBe(true);
    expect(canVisit('hq_admin', '/account/edit')).toBe(true);
  });

  it('/hqx 같은 경로는 본부 화면이 아니다', () => {
    expect(canVisit('hq_admin', '/hqx')).toBe(false);
  });
});

describe('homeAfterLogin', () => {
  it('가려던 경로가 없으면 역할의 시작 화면', () => {
    expect(homeAfterLogin('proctor', undefined)).toBe('/');
    expect(homeAfterLogin('hq_admin', undefined)).toBe('/hq');
  });

  it('가려던 경로가 내 역할 화면이면 그리로', () => {
    expect(homeAfterLogin('proctor', '/setup/sensors')).toBe('/setup/sensors');
    expect(homeAfterLogin('hq_admin', '/hq/live')).toBe('/hq/live');
  });

  it('다른 역할 화면이나 로그인 화면이면 시작 화면', () => {
    expect(homeAfterLogin('hq_admin', '/setup/room')).toBe('/hq');
    expect(homeAfterLogin('proctor', '/hq')).toBe('/');
    expect(homeAfterLogin('proctor', '/login')).toBe('/');
  });
});
