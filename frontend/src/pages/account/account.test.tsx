import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { AccountPage } from './AccountPage';
import { AccountEditPage } from './AccountEditPage';

const state = vi.hoisted(() => ({
  server: true,
  error: null as string | null,
  user: { userId: 7, name: '감독관A', organizationName: '실제 소속 기관', email: '', role: 'proctor', createdAt: '' },
  me: vi.fn(), history: vi.fn(), code: vi.fn(), update: vi.fn(), reissue: vi.fn(),
}));
vi.mock('../../api/service', () => ({ hasServiceToken: () => state.server, serviceMe: state.me }));
vi.mock('../../api', () => ({ api: { loginHistory: state.history, accessCode: state.code, updateMe: state.update, requestCodeReissue: state.reissue } }));
vi.mock('../../app/authContext', () => ({ useAuth: () => ({ user: state.user, setUser: vi.fn() }) }));
vi.mock('../../components/Shell', () => ({ Page: ({ children }: { children: React.ReactNode }) => <main>{children}</main>, LogoutDialog: () => null }));
vi.mock('../../lib/useAsync', () => ({
  useAsync: (load: () => unknown) => {
    load();
    return { data: state.user, error: state.error, loading: false, reload: vi.fn() };
  },
  errorMessage: String,
}));
beforeEach(() => { vi.clearAllMocks(); state.server = true; state.error = null; });

describe('실제 계정 내 정보 경계', () => {
  it.each([AccountPage, AccountEditPage])('조회와 직접 수정 주소 모두 목업을 호출하거나 수정 폼을 노출하지 않는다', (Component) => {
    const html = renderToStaticMarkup(<MemoryRouter><Component /></MemoryRouter>);
    expect(state.me).toHaveBeenCalledOnce();
    for (const fn of [state.history, state.code, state.update, state.reissue]) expect(fn).not.toHaveBeenCalled();
    expect(html).toContain('실제 소속 기관');
    expect(html).toContain('현재 지원하지 않아요');
    expect(html).not.toContain('<input');
    expect(html).not.toContain('다시 로그인해 주세요');
  });

  it('서버 조회가 실패하면 오래된 프로필을 정상 조회인 것처럼 표시하지 않는다', () => {
    state.error = '서버 요청에 실패했어요 (503)';
    const html = renderToStaticMarkup(<MemoryRouter><AccountPage /></MemoryRouter>);
    expect(html).toContain('503');
    expect(html).not.toContain('실제 소속 기관');
  });

  it('목업 수정 화면은 기존 데모 폼을 유지한다', () => {
    state.server = false;
    const html = renderToStaticMarkup(<MemoryRouter><AccountEditPage /></MemoryRouter>);
    expect(state.me).not.toHaveBeenCalled();
    expect(state.code).toHaveBeenCalledOnce();
    expect(html).toContain('<input');
  });
});
