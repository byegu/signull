import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { EVENTS_CLEARED, afterCleared, clearShortcut, readClearedAt, writeClearedAt } from './eventsCleared';

const key = (over: Partial<KeyboardEvent>) => ({ key: 'X', code: 'KeyX', ctrlKey: true, metaKey: false, shiftKey: true, altKey: false, ...over }) as KeyboardEvent;

describe('clearShortcut', () => {
  it('Ctrl+Shift+X 는 숨김, Alt 를 더하면 되돌림', () => {
    expect(clearShortcut(key({}))).toBe('clear');
    expect(clearShortcut(key({ altKey: true }))).toBe('restore');
    expect(clearShortcut(key({ ctrlKey: false, metaKey: true }))).toBe('clear');
  });
  it('한글 입력 상태(ㅌ)도 자판 위치로 받는다', () => {
    expect(clearShortcut(key({ key: 'ㅌ' }))).toBe('clear');
  });
  it('수정키가 빠지거나 다른 글자면 무시', () => {
    expect(clearShortcut(key({ shiftKey: false }))).toBeNull();
    expect(clearShortcut(key({ ctrlKey: false }))).toBeNull();
    expect(clearShortcut(key({ key: 'c', code: 'KeyC' }))).toBeNull();
  });
});

describe('afterCleared', () => {
  const events = [{ id: 1, firstObservedAt: '2026-11-20T05:00:00Z' }, { id: 2, firstObservedAt: '2026-11-20T05:10:00Z' }];
  it('기준 뒤에 처음 관측된 사건만 남긴다(계속 갱신 중인 이전 사건도 숨김)', () => {
    expect(afterCleared(events, '2026-11-20T05:05:00Z').map((e) => e.id)).toEqual([2]);
  });
  it('기준이 없거나 잘못되면 그대로', () => {
    expect(afterCleared(events, null)).toHaveLength(2);
    expect(afterCleared(events, 'bad')).toHaveLength(2);
  });
});

describe('readClearedAt / writeClearedAt', () => {
  beforeEach(() => {
    const m = new Map<string, string>();
    vi.stubGlobal('localStorage', { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) });
    vi.stubGlobal('window', new EventTarget());
  });
  afterEach(() => vi.unstubAllGlobals());
  it('고사실별로 저장·삭제하고 같은 화면에 알린다', () => {
    const seen = vi.fn();
    window.addEventListener(EVENTS_CLEARED, seen);
    writeClearedAt('21', '2026-11-20T05:05:00.000Z');
    expect(readClearedAt('21')).toBe('2026-11-20T05:05:00.000Z');
    expect(readClearedAt('22')).toBeNull();
    writeClearedAt('21', null);
    expect(readClearedAt('21')).toBeNull();
    expect(seen).toHaveBeenCalledTimes(2);
    window.removeEventListener(EVENTS_CLEARED, seen);
  });
  it('roomId 가 없으면 null', () => {
    expect(readClearedAt(null)).toBeNull();
  });
});
