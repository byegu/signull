import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { api, type User } from '../api';
import { getToken, setToken } from '../api/token';
import { hasServiceToken, serviceLogout, serviceMe } from '../api/service';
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
