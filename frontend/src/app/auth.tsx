import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, ApiError, USE_MOCK, type User } from '../api';
import { DEMO_LOGINS } from '../api/mock/db';
import { getToken, setToken } from '../api/token';
import { SERVICE_API, hasServiceToken, isPersonalCode, isServerProctorCode, serviceLogout, serviceMe, serviceProctorLogin } from '../api/service';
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
    if (/^\s*[pi]-/i.test(code) && !isPersonalCode(code)) throw new ApiError(400, '개인 접속 코드 형식을 확인해 주세요. 초대 코드는 감독관 등록 화면에서 사용합니다.');
    if ((isPersonalCode(code) || (SERVICE_API && isServerProctorCode(code))) && name.trim().length > 60) throw new ApiError(400, '이름을 60자 이내로 입력해 주세요.');
    // 서버 감독관 코드(16진 8자리, 이전 P-+32자리)는 서버로 로그인한다.
    // ponytail: 초대 등록 없이 만든 개발 계정은 나머지 화면(홈·센서·기준선)이 아직 목업이라 목업 감독관 세션도 같이 연다. 공통 adapter(109)가 오면 뺀다
    if (isPersonalCode(code) || (SERVICE_API && isServerProctorCode(code))) {
      const serverUser = await serviceProctorLogin(name, code);
      if (serverUser.enrollmentStatus) setToken(null);
      else if (USE_MOCK) setToken((await api.login(DEMO_LOGINS.proctor.name, DEMO_LOGINS.proctor.code)).token);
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

  const refreshUser = useCallback(async () => {
    const current = hasServiceToken() ? await serviceMe() : await api.me();
    setUser(current);
    return current;
  }, []);
  const value = useMemo(() => ({ user, loading, login, logout, setUser, refreshUser }), [user, loading, login, logout, refreshUser]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
