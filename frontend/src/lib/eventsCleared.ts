import { shortcutKey } from './shortcut';

/**
 * 탐지 사건 표시 초기화(S15P31B104-243). 실측·시연 때 시행 사이에 감독관 화면의 사건 목록·평면도 표시를 비우는 숨김 단축키.
 * 이 브라우저 화면에서만 숨긴다. 서버 사건·조치 기록·리포트는 그대로다.
 * - Ctrl(⌘)+Shift+X: 지금 시각 이후 처음 관측된 사건만 보이게 한다.
 * - Ctrl(⌘)+Shift+Alt+X: 숨긴 사건을 다시 보인다.
 */
const KEY = 'signull.eventsClearedAt:';
/** 같은 화면의 다른 useRoomEvents 에 바뀐 기준을 알린다 */
export const EVENTS_CLEARED = 'signull:events-cleared';

export function readClearedAt(roomId: string | null): string | null {
  if (!roomId) return null;
  try {
    return localStorage.getItem(KEY + roomId);
  } catch {
    return null;
  }
}

/** at 이 null 이면 기준을 지운다(다시 모두 보임). 저장이 막힌 브라우저에서도 이 화면에서는 알림으로 반영된다 */
export function writeClearedAt(roomId: string, at: string | null) {
  try {
    if (at) localStorage.setItem(KEY + roomId, at);
    else localStorage.removeItem(KEY + roomId);
  } catch {
    // 사생활 보호 창 등. 아래 알림으로 지금 화면에는 반영한다
  }
  window.dispatchEvent(new CustomEvent(EVENTS_CLEARED, { detail: { roomId, at } }));
}

/** 'clear' 숨김, 'restore' 되돌림, null 해당 없음 */
export function clearShortcut(e: Pick<KeyboardEvent, 'key' | 'code' | 'ctrlKey' | 'metaKey' | 'shiftKey' | 'altKey'>): 'clear' | 'restore' | null {
  if (!(e.ctrlKey || e.metaKey) || !e.shiftKey || shortcutKey(e) !== 'x') return null;
  return e.altKey ? 'restore' : 'clear';
}

/** 기준 시각 뒤에 처음 관측된 사건만 남긴다. 기준이 없으면 그대로 */
export function afterCleared<T extends { firstObservedAt: string }>(events: T[], clearedAt: string | null): T[] {
  if (!clearedAt) return events;
  const t = Date.parse(clearedAt);
  if (Number.isNaN(t)) return events;
  return events.filter((e) => Date.parse(e.firstObservedAt) > t);
}
