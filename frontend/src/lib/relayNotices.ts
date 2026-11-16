import { FIELD_RESULTS, isRelay, relayText, type FieldResult } from '../api/hq';
import type { User } from '../api';
import type { ToastLevel } from '../app/toastContext';
import type { ActionNotice } from './signalAlerts';

/** 감독관 알림 종의 목록을 열라는 window 이벤트. 본부 전달 알림을 누르면 보낸다 */
export const OPEN_RELAYS = 'signull:open-relays';

const ROLE_NAME: Record<string, string> = { PROCTOR: '감독관', HALLWAY: '복도 감독관' };

/**
 * 조치 기록 알림 문구. 감독관은 본부 전달을, 본부는 현장 감독관의 확인·현장 결과를 받는다. 자기 화면과 상관없는 기록이면 null
 */
export function actionToast(notice: ActionNotice, role: User['role']): { title: string; description: string; level: ToastLevel; sound: boolean } | null {
  const room = notice.roomName ? `${notice.roomName} · ` : '';
  if (role === 'proctor') {
    if (!isRelay(notice)) return null;
    return { title: '본부 전달', description: `${relayText(notice.note) || '현장 확인을 요청했어요'} — 눌러서 현장 결과를 보내 주세요`, level: 'suspect', sound: true };
  }
  const who = [ROLE_NAME[notice.actorRole ?? ''], notice.actorName].filter(Boolean).join(' ');
  if (!who) return null; // 본부 자신의 기록
  if (notice.actionType === 'FIELD_RESULT') {
    const result = FIELD_RESULTS[notice.result as FieldResult] ?? notice.result ?? '결과';
    return { title: `현장 응답 · ${result}`, description: `${room}${who}${notice.note ? ` · ${notice.note}` : ''}`, level: notice.result === 'DEVICE_FOUND' ? 'high' : 'info', sound: true };
  }
  // 본부 전달을 받은 감독관이 "확인했어요"를 누르면 초록색으로 알리고 한 번 울린다 (S15P31B104-220)
  if (notice.actionType === 'PROCTOR_ACK') return { title: '감독관 확인', description: `${room}${who}이(가) 확인하고 현장을 보고 있어요`, level: 'ok', sound: true };
  return null;
}
