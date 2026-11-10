import { useEffect } from 'react';
import { USE_MOCK, type User } from '../api';
import { InMemorySignalSource, ProctorAlertCenter, alertText, isNewOrEscalated } from '../lib/signalAlerts';
import { useToast } from './toastContext';

/**
 * 감독관 화면이 신호를 받는 길. 실제 경로(27 실시간 전달)가 정해지면 이 한 줄만 그 SignalSource 로 바꾼다.
 * 지금은 코드에서 밀어 넣는 InMemorySignalSource 이고, 개발·목업에서는 브라우저 콘솔에서
 * window.signullSignal({...SignalInput}) 으로 알림을 띄워 볼 수 있다.
 */
export const proctorSignalSource = new InMemorySignalSource();

declare global {
  interface Window {
    signullSignal?: (raw: unknown) => void;
  }
}
if (typeof window !== 'undefined' && (import.meta.env.DEV || USE_MOCK)) window.signullSignal = (raw) => proctorSignalSource.emit(raw);

/** 감독관으로 로그인해 있는 동안 신호를 받아 오른쪽 위 알림으로 띄운다. 화면에는 아무것도 그리지 않는다 */
export function ProctorAlertListener({ user }: { user: User }) {
  const toast = useToast();
  // 배정 고사실은 로그인 응답에 있다. 목업 감독관은 배정 정보가 없어 모든 고사실을 받는다
  const rooms = user.roomIds?.join(',') ?? null;
  useEffect(() => {
    const center = new ProctorAlertCenter(proctorSignalSource, undefined, rooms === null ? null : rooms.split(',').filter(Boolean));
    const unsubscribe = center.subscribe((alert, previous) => {
      if (!isNewOrEscalated(alert, previous)) return;
      // 높음은 감독관이 놓치지 않게 더 오래 둔다 (누르면 바로 닫힌다)
      toast.show({ ...alertText(alert), level: alert.level, durationMs: alert.level === 'high' ? 20000 : undefined });
    });
    center.start();
    return () => {
      center.stop();
      unsubscribe();
    };
  }, [rooms, toast]);
  return null;
}
