/** 늦은 응답·취소·겹친 갱신이 최신 선택을 덮어쓰지 않는 REST 폴링. */
export function pollLatest<T>(load: (signal: AbortSignal) => Promise<T>, success: (value: T) => void, failure: (error: unknown) => void,
  options: { intervalMs?: number; visible?: () => boolean } = {}) {
  let stopped = false; let generation = 0; let controller: AbortController;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const interval = options.intervalMs ?? 5000;
  const schedule = () => { timer = setTimeout(() => {
    if (stopped) return;
    if (options.visible && !options.visible()) schedule(); else refresh();
  }, interval); };
  const refresh = () => {
    if (stopped) return;
    clearTimeout(timer); controller?.abort(); controller = new AbortController(); const mine = ++generation;
    void load(controller.signal).then(value => {
      if (!stopped && mine === generation) success(value);
    }, error => {
      if (!stopped && mine === generation) failure(error);
    }).finally(() => { if (!stopped && mine === generation) schedule(); });
  };
  refresh();
  return { refresh, stop: () => { stopped = true; ++generation; controller.abort(); clearTimeout(timer); } };
}
