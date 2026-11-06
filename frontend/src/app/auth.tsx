import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, USE_MOCK, type User } from '../api';
import { DEMO_LOGINS } from '../api/mock/db';
import { getToken, setToken } from '../api/token';
import { SERVICE_API, hasServiceToken, isServerProctorCode, serviceLogout, serviceMe, serviceProctorLogin } from '../api/service';
import { AuthContext } from './authContext';

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(() => getToken() !== null || hasServiceToken());

  useEffect(() => {
    // 기관 계정(서버) 접속이면 서버 /me, 아니면 목업
    if (hasServiceToken()) {
      serviceMe()
        .then(setUser)
        .catch(serviceLogout)
        .finally(() => setLoading(false));
      return;
    }
    if (!getToken()) return;
    api
      .me()
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (name: string, code: string) => {
    // 개발 서버 감독관 코드(16진 8자리)는 서버로 로그인한다. 영상 등록 결과가 배정 고사실에 저장된다.
    // ponytail: 감독관의 나머지 화면(홈·센서·기준선)은 아직 목업이라 목업 감독관 세션도 같이 연다. 공통 adapter(109)가 오면 뺀다
    if (SERVICE_API && isServerProctorCode(code)) {
      const serverUser = await serviceProctorLogin(name, code);
      if (USE_MOCK) setToken((await api.login(DEMO_LOGINS.proctor.name, DEMO_LOGINS.proctor.code)).token);
      setUser(serverUser);
      return serverUser;
    }
    const session = await api.login(name, code);
    setToken(session.token);
    setUser(session.user);
    return session.user;
  }, []);

  const logout = useCallback(async () => {
    try {
      if (getToken()) await api.logout();
    } finally {
      serviceLogout();
      setToken(null);
      setUser(null);
    }
  }, []);

  const value = useMemo(() => ({ user, loading, login, logout, setUser }), [user, loading, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
