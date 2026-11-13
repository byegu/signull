import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { VideoWorkflow } from '../lib/video/workflow';

const Context = createContext<VideoWorkflow | null>(null);

/** Shell과 같은 수명: 앱 안의 메뉴 이동은 유지하고 로그아웃/역할 변경 시 정리한다. */
export function VideoWorkflowProvider({ children }: { children: ReactNode }) {
  const [workflow] = useState(() => new VideoWorkflow());
  // 인증과 작업 수명은 현재 탭에 귀속된다. 로그아웃으로 화면이 닫힐 때 작업을 정리한다.
  useEffect(() => () => workflow.dispose(), [workflow]);
  return <Context.Provider value={workflow}>{children}</Context.Provider>;
}

export function useVideoWorkflow() {
  const workflow = useContext(Context);
  if (!workflow) throw new Error('VideoWorkflowProvider 밖에서 영상 작업 사용');
  const state = useSyncExternalStore(workflow.subscribe, workflow.getSnapshot);
  return { workflow, state };
}
