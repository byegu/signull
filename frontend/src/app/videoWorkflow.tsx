import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { VideoWorkflow } from '../lib/video/workflow';

const Context = createContext<VideoWorkflow | null>(null);

/** Shell과 같은 수명: 앱 안의 메뉴 이동은 유지하고 로그아웃/역할 변경 시 정리한다. */
export function VideoWorkflowProvider({ children }: { children: ReactNode }) {
  const [workflow] = useState(() => new VideoWorkflow());
  useEffect(() => {
    // 다른 브라우저 탭에서 로그인/로그아웃하면 메모리의 이전 인증 정보와 작업을 재사용하지 않는다.
    const sessionChanged = (event: StorageEvent) => {
      if (event.key === null || event.key === 'signull.token' || event.key === 'signull.serviceToken') {
        workflow.dispose();
        window.location.reload();
      }
    };
    window.addEventListener('storage', sessionChanged);
    return () => {
      window.removeEventListener('storage', sessionChanged);
      workflow.dispose();
    };
  }, [workflow]);
  return <Context.Provider value={workflow}>{children}</Context.Provider>;
}

export function useVideoWorkflow() {
  const workflow = useContext(Context);
  if (!workflow) throw new Error('VideoWorkflowProvider 밖에서 영상 작업 사용');
  const state = useSyncExternalStore(workflow.subscribe, workflow.getSnapshot);
  return { workflow, state };
}
