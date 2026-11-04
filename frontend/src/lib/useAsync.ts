import { useCallback, useEffect, useRef, useState } from 'react';

/** 화면 진입 시 한 번 불러오고, reload 로 다시 불러온다 */
export function useAsync<T>(load: () => Promise<T>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;

  const reload = useCallback(() => {
    setLoading(true);
    setError(null);
    return loadRef
      .current()
      .then((v) => {
        setData(v);
        return v;
      })
      .catch((e: unknown) => {
        setError(errorMessage(e));
        return null;
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  return { data, setData, error, loading, reload };
}

export function errorMessage(e: unknown) {
  return e instanceof Error ? e.message : '알 수 없는 오류가 발생했어요';
}
