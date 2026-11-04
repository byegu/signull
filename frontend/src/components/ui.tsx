import { useEffect, useId, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';

/** 알림 등급 (Figma "등급별 알림 규칙"). 참고 → 의심 → 높음 순으로 화면 반응이 커진다 */
export type AlertLevel = 'info' | 'suspect' | 'high';

const LEVEL_LABEL: Record<AlertLevel, string> = { info: '참고', suspect: '의심', high: '높음' };

export function LevelBadge({ level }: { level: AlertLevel }) {
  return <span className={`badge level-${level}`}>{LEVEL_LABEL[level]}</span>;
}

export type StatusTone = 'ok' | 'warn' | 'danger' | 'idle';

/** 고사실·센서 상태 앞의 점. 예) ● 정상 */
export function StatusDot({ tone, children }: { tone: StatusTone; children?: ReactNode }) {
  return <span className={`status-dot ${tone}`}>{children}</span>;
}

export function EmptyState({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return (
    <div className="state-box">
      <b>{title}</b>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state-box error" role="alert">
      <b>불러오지 못했어요</b>
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="btn btn-sm" onClick={onRetry}>
          다시 시도
        </button>
      )}
    </div>
  );
}

/**
 * 확인 창. 배경을 누르거나 Esc 로 닫힌다.
 * 버튼은 actions 로 넘긴다 — 오른쪽 끝이 주 동작 (예: C-03 "미처리 건 처리 / 2교시 수학 종료").
 */
export function Modal({
  open,
  className,
  title,
  children,
  actions,
  onClose,
}: {
  open: boolean;
  className?: string;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
  onClose: () => void;
}) {
  const titleId = useId();
  const boxRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (!open) return;
    const prevFocus = document.activeElement as HTMLElement | null;
    boxRef.current?.querySelector<HTMLElement>('button, [href], input, select, textarea')?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onCloseRef.current();
      if (e.key === 'Tab' && boxRef.current) {
        const items = Array.from(boxRef.current.querySelectorAll<HTMLElement>('button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'));
        if (!items.length) { e.preventDefault(); boxRef.current.focus(); return; }
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && (document.activeElement === first || !boxRef.current.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && (document.activeElement === last || !boxRef.current.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      prevFocus?.focus();
    };
  }, [open]);

  if (!open) return null;
  return createPortal(
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={boxRef} className={`modal ${className ?? ''}`} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <h2 id={titleId}>{title}</h2>
        {children && <div className="modal-body">{children}</div>}
        {actions && <div className="modal-actions">{actions}</div>}
      </div>
    </div>,
    document.body,
  );
}
