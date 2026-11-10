import { expect, it, vi, afterEach } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { AuthProvider } from './auth';
import { useAuth, type AuthValue } from './authContext';
let auth: AuthValue;
function Probe() { auth = useAuth(); return null; }
afterEach(() => vi.unstubAllGlobals());
it('잘못된 P 코드도 목업 로그인을 시도하지 않고 입력 오류로 거부한다', async () => {
  const writes: string[] = [];
  vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: (key: string) => writes.push(key), removeItem: vi.fn() });
  renderToStaticMarkup(<AuthProvider><Probe /></AuthProvider>);
  await expect(auth.login('감독', 'P-1234567')).rejects.toMatchObject({ status: 400 });
  expect(writes).toEqual([]);
});
it('정상 형식 개인 코드의 서버 인증 실패를 목업 성공으로 대체하지 않는다', async () => {
  const writes: string[] = []; const paths: string[] = [];
  vi.stubGlobal('sessionStorage', { getItem: () => null, setItem: (key: string) => writes.push(key), removeItem: vi.fn() });
  vi.stubGlobal('fetch', async (url: string) => { paths.push(url); return new Response(JSON.stringify({ error: { message: '인증 실패' } }), { status: 401 }); });
  renderToStaticMarkup(<AuthProvider><Probe /></AuthProvider>);
  await expect(auth.login('감독', 'P-' + 'a'.repeat(32))).rejects.toMatchObject({ status: 401 });
  expect(paths).toEqual(['/api/v1/auth/proctor/login']);
  expect(writes).toEqual([]);
});
