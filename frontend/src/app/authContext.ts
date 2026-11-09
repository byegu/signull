import { createContext, useContext } from 'react';
import type { User } from '../api/types';

export interface AuthValue {
  user: User | null;
  loading: boolean;
  /** 로그인한 사용자를 돌려준다. 역할에 따라 이동할 화면이 다르다 */
  login(name: string, code: string): Promise<User>;
  logout(): Promise<void>;
  refreshUser(): Promise<User>;
  setUser(user: User): void;
}

/**
 * 컨텍스트는 api 를 import 하지 않는 별도 파일에 둔다.
 * api/mock 을 고칠 때 핫 리로드로 컨텍스트가 새로 만들어지면 Provider 와 어긋나 화면이 깨진다.
 */
export const AuthContext = createContext<AuthValue | null>(null);

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('AuthProvider 밖에서 useAuth 사용');
  return ctx;
}
