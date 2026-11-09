import { useEffect } from 'react';
import { useBlocker } from 'react-router-dom';
import { Modal } from './ui';
import { useEditProtection } from '../app/editProtection';
import { shouldBlockLeave } from '../lib/unsavedChanges';
import './UnsavedChangesGuard.css';

/** 두 편집 화면의 버튼·링크·브라우저 기록 이동을 같은 확인 절차로 처리한다. */
export function useUnsavedChangesGuard(dirty: boolean, busy: boolean, className: string) {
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
    if (blocker.state === 'blocked' && !shouldBlockLeave({ dirty, busy })) blocker.reset();
  }, [dirty, busy, blocker]);

  return {
    blocked: blocker.state === 'blocked',
    dialog: (
      <Modal
        open={blocker.state === 'blocked'}
        className={`${className} unsaved-changes-confirm`}
        title={busy ? '저장 중이에요' : '저장하지 않은 변경이 있어요'}
        onClose={() => blocker.state === 'blocked' && blocker.reset()}
        actions={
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
