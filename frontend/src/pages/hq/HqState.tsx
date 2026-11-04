import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { readHqState, writeHqState, type HqState } from './hqMock';

interface HqContextValue {
  state: HqState;
  update: React.Dispatch<React.SetStateAction<HqState>>;
}

const HqContext = createContext<HqContextValue | null>(null);

export function HqProvider({ children }: { children: ReactNode }) {
  const [state, update] = useState(readHqState);
  useEffect(() => writeHqState(state), [state]);
  return <HqContext.Provider value={{ state, update }}>{children}</HqContext.Provider>;
}

export function useHq() {
  const value = useContext(HqContext);
  if (!value) throw new Error('HqProvider 밖에서 본부 상태를 사용할 수 없습니다');
  return value;
}
