import { createContext, useContext } from 'react';
import type { AlertLevel } from '../components/ui';

/** 알림 단계에 더해 ok(초록, 확인·완료 소식)를 쓴다 */
export type ToastLevel = AlertLevel | 'ok';

export interface ToastInput {
  title: string;
  description?: string;
  level?: ToastLevel;
  /** 자동으로 닫히는 시간. 기본 6초 (Figma 의심 알림 기준) */
  durationMs?: number;
  /** 누르면 할 일 (예: 사건 화면으로 이동). 하고 나서 닫힌다 */
  onClick?: () => void;
}

export interface ToastValue {
  show(toast: ToastInput): void;
}

/** authContext 와 같은 이유로 Provider 와 다른 파일에 둔다 */
export const ToastContext = createContext<ToastValue | null>(null);

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('ToastProvider 밖에서 useToast 사용');
  return ctx;
}
