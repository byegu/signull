import { createContext, useContext, useState, type ReactNode } from 'react';

type Protection = { dirty: boolean; busy: boolean };
const EditProtection = createContext({ dirty: false, busy: false, set: (_value: Protection) => {} });

/** 로그아웃은 라우팅 전에 인증을 지우므로 기존 로그아웃 확인 창에도 편집 상태를 알린다. */
export function EditProtectionProvider({ children }: { children: ReactNode }) {
  const [value, set] = useState<Protection>({ dirty: false, busy: false });
  return <EditProtection.Provider value={{ ...value, set }}>{children}</EditProtection.Provider>;
}

export function useEditProtection() {
  return useContext(EditProtection);
}
