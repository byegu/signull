import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react';
import { ToastContext, type ToastInput } from './toastContext';

interface ToastItem extends ToastInput {
  id: number;
}

/** 오른쪽 위에 쌓이는 짧은 알림 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => setItems((list) => list.filter((t) => t.id !== id)), []);

  const show = useCallback(
    (toast: ToastInput) => {
      const id = nextId.current++;
      setItems((list) => [...list, { ...toast, id }]);
      setTimeout(() => dismiss(id), toast.durationMs ?? 6000);
    },
    [dismiss],
  );

  const value = useMemo(() => ({ show }), [show]);
  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => (
          <button key={t.id} type="button" className={`toast ${t.level ?? 'info'}`} onClick={() => { t.onClick?.(); dismiss(t.id); }}>
            {t.level === 'suspect' || t.level === 'high' || t.level === 'ok' ? <small>{t.level === 'high' ? '높음' : t.level === 'ok' ? '확인' : '의심'}</small> : null}
            <b>{t.title}</b>
            {t.description && <span>{t.description}</span>}
          </button>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
