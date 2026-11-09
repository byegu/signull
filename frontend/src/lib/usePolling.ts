import { useEffect, useRef, useState } from 'react';
import { pollLatest } from './pollLatest';
import { ApiError } from '../api/types';

/** key가 바뀌면 이전 기관/시험/고사실 데이터는 렌더링 단계부터 숨긴다. */
export function usePolling<T>(key: string, load: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<{ key: string; data: T | null; error: string | null; updatedAt: number | null }>({ key, data: null, error: null, updatedAt: null });
  const loader = useRef(load); loader.current = load;
  const control = useRef<{ refresh: () => void; stop: () => void } | null>(null);
  useEffect(() => {
    const polling = pollLatest(s => loader.current(s), data => setState({ key, data, error: null, updatedAt: Date.now() }), error => {
      setState(previous => ({ key, data: error instanceof ApiError && [401, 403].includes(error.status) ? null : previous.key === key ? previous.data : null,
        error: error instanceof Error ? error.message : '서버 연결을 확인해 주세요', updatedAt: previous.key === key ? previous.updatedAt : null }));
    }, { visible: () => document.visibilityState !== 'hidden' });
    control.current = polling;
    const resume = () => { if (document.visibilityState !== 'hidden') polling.refresh(); };
    document.addEventListener('visibilitychange', resume);
    return () => { polling.stop(); document.removeEventListener('visibilitychange', resume); };
  }, [key]);
  return { ...(state.key === key ? state : { data: null, error: null, updatedAt: null }), refresh: () => control.current?.refresh() };
}
