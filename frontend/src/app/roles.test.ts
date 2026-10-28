import { describe, expect, it } from 'vitest';
import { canVisit, homeAfterLogin } from './roles';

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
