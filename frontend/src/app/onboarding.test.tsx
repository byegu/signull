import { expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { AuthContext, type AuthValue } from './authContext';
import * as app from '../App';
vi.mock('react-router-dom', async (original) => ({ ...await original<object>(), createBrowserRouter: () => ({}), Navigate: ({ to }: { to: string }) => <span data-redirect={to} /> }));
const auth = (status: 'PENDING' | 'APPROVED'): AuthValue => ({ user: { userId: '21', name: '감독', email: '', organizationName: '기관', role: 'proctor', createdAt: '', enrollmentStatus: status }, loading: false, login: vi.fn(), logout: vi.fn(), setUser: vi.fn(), refreshUser: vi.fn() });
it('승인 대기자는 업무 컴포넌트를 렌더링하지 않고 대기로 보낸다', () => {
  expect(app).toHaveProperty('RequireAuth');
  const html = renderToStaticMarkup(<MemoryRouter initialEntries={['/setup/room']}><AuthContext.Provider value={auth('PENDING')}><app.RequireAuth><b>업무 비밀</b></app.RequireAuth></AuthContext.Provider></MemoryRouter>);
  expect(html).toContain('data-redirect="/waiting"');
  expect(html).not.toContain('업무 비밀');
});
it('승인된 감독관은 업무 화면을 렌더링한다', () => {
  expect(app).toHaveProperty('RequireAuth');
  const html = renderToStaticMarkup(<MemoryRouter><AuthContext.Provider value={auth('APPROVED')}><app.RequireAuth><b>업무 화면</b></app.RequireAuth></AuthContext.Provider></MemoryRouter>);
  expect(html).toContain('업무 화면');
});
