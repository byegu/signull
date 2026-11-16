import { useCallback, useRef, useState, type ReactNode } from 'react';
import { Modal } from './ui';

export interface ConfirmOptions {
  title: string;
  message?: ReactNode;
  /** 주 동작 버튼 문구. 기본 "확인" */
  confirmLabel?: string;
  cancelLabel?: string;
  /** 되돌리기 어려운 동작(폐기·해제·덮어쓰기)이면 빨간 버튼 */
  danger?: boolean;
}

type Pending = ConfirmOptions & { resolve: (ok: boolean) => void };

/**
 * window.confirm 대신 쓰는 공용 확인 창 (S15P31B104-215).
 * `const { confirm, dialog } = useConfirm()` 로 받고, 화면 어딘가에 `{dialog}` 를 그린다.
 * `if (!(await confirm({ title: '…' }))) return;` 처럼 결과를 기다린다. Esc·배경·취소는 false.
 * 처음 포커스는 "취소"에 간다 — 실수로 Enter 를 눌러도 위험한 동작이 실행되지 않는다.
 */
export function useConfirm() {
  const [pending, setPending] = useState<Pending | null>(null);
  const pendingRef = useRef<Pending | null>(null);

  const settle = useCallback((ok: boolean) => {
    const current = pendingRef.current;
    pendingRef.current = null;
    setPending(null);
    current?.resolve(ok);
  }, []);

  const confirm = useCallback((options: ConfirmOptions) => new Promise<boolean>((resolve) => {
    // 이미 열린 창이 있으면 취소로 끝내고 새 창을 연다
    pendingRef.current?.resolve(false);
    const next = { ...options, resolve };
    pendingRef.current = next;
    setPending(next);
  }), []);

  const dialog = (
    <Modal
      open={pending !== null}
      className="confirm-dialog"
      title={pending?.title ?? ''}
      onClose={() => settle(false)}
      actions={(
        <>
          <button type="button" className="btn" onClick={() => settle(false)}>{pending?.cancelLabel ?? '취소'}</button>
          <button type="button" className={`btn ${pending?.danger ? 'btn-danger' : 'btn-primary'}`} onClick={() => settle(true)}>{pending?.confirmLabel ?? '확인'}</button>
        </>
      )}
    >
      {pending?.message}
    </Modal>
  );

  return { confirm, dialog };
}
