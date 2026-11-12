import { useEffect, useRef } from 'react';
import { useBlocker } from 'react-router-dom';
import { Modal } from './ui';
import { useEditProtection } from '../app/editProtection';
import { shouldBlockLeave } from '../lib/unsavedChanges';
import './UnsavedChangesGuard.css';

/** 두 편집 화면의 버튼·링크·브라우저 기록 이동을 같은 확인 절차로 처리한다. */
export function useUnsavedChangesGuard(dirty: boolean, busy: boolean, className: string, onSave?: () => Promise<boolean>) {
  // onSave 가 있으면 "저장하고 이동"을 기본 버튼으로 두고, 저장이 끝나면 막아 둔 이동을 이어 간다 (S15P31B104-194)
  const savingToLeave = useRef(false);
  const { set } = useEditProtection();
  useEffect(() => {
    set({ dirty, busy });
    return () => set({ dirty: false, busy: false });
  }, [dirty, busy, set]);
  const blocker = useBlocker(shouldBlockLeave({ dirty, busy }));
  useEffect(() => {
    if (!shouldBlockLeave({ dirty, busy })) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty, busy]);

  // 저장이 끝나거나 원래 값으로 돌아오면 남아 있는 이동 요청을 취소한다.
  // 저장 후 이동은 각 화면의 기존 저장 성공 흐름이 결정한다.
  useEffect(() => {
    // "저장하고 이동" 중에는 저장으로 변경이 없어져도 이동 요청을 취소하지 않는다
    if (savingToLeave.current) return;
    if (blocker.state === 'blocked' && !shouldBlockLeave({ dirty, busy })) blocker.reset();
  }, [dirty, busy, blocker]);

  const saveAndLeave = async () => {
    if (!onSave || busy || blocker.state !== 'blocked') return;
    savingToLeave.current = true;
    try {
      // 저장에 실패하면 이동하지 않고 창을 닫아 화면의 오류 문구를 보여 준다
      if (await onSave()) blocker.proceed();
      else blocker.reset();
    } finally {
      savingToLeave.current = false;
    }
  };

  return {
    blocked: blocker.state === 'blocked',
    dialog: (
      <Modal
        open={blocker.state === 'blocked'}
        className={`${className} unsaved-changes-confirm`}
        title={busy ? '저장 중이에요' : '저장하지 않은 변경이 있어요'}
        onClose={() => blocker.state === 'blocked' && blocker.reset()}
        actions={
          onSave ? (
            <>
              <button type="button" className="btn" disabled={busy} onClick={() => blocker.state === 'blocked' && blocker.proceed()}>
                저장하지 않고 이동
              </button>
              <button type="button" className="btn" disabled={busy} onClick={() => blocker.state === 'blocked' && blocker.reset()}>
                계속 편집
              </button>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void saveAndLeave()}>
                {busy ? '저장 중…' : '저장하고 이동'}
              </button>
            </>
          ) :
          <>
            <button type="button" className="btn" onClick={() => blocker.state === 'blocked' && blocker.reset()}>
              계속 편집
            </button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => blocker.state === 'blocked' && blocker.proceed()}>
              변경 취소하고 이동
            </button>
          </>
        }
      >
        <p>{busy ? '저장이 끝날 때까지 잠시 기다려 주세요.' : '이동하면 현재 편집한 내용은 저장되지 않아요.'}</p>
      </Modal>
    ),
  };
}
