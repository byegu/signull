import { describe, expect, it } from 'vitest';
import { shortcutKey } from './shortcut';

describe('단축키 글자 판정', () => {
  it('QWERTY 는 누른 글자 그대로, 대문자(Caps Lock·Shift)는 소문자로', () => {
    expect(shortcutKey({ key: 'v', code: 'KeyV' })).toBe('v');
    expect(shortcutKey({ key: 'R', code: 'KeyR' })).toBe('r');
  });

  it('한글 입력 상태에서는 자판 위치로 찾는다 (ㅍ → v, ㄱ → r)', () => {
    expect(shortcutKey({ key: 'ㅍ', code: 'KeyV' })).toBe('v');
    expect(shortcutKey({ key: 'ㄱ', code: 'KeyR' })).toBe('r');
    expect(shortcutKey({ key: 'Process', code: 'KeyZ' })).toBe('z');
  });

  it('Dvorak 처럼 위치와 글자가 다른 자판은 눈에 보이는 글자를 쓴다', () => {
    // Dvorak 의 QWERTY D 자리는 'e', QWERTY S 자리는 'o'
    expect(shortcutKey({ key: 'e', code: 'KeyD' })).toBe('e');
    expect(shortcutKey({ key: 'o', code: 'KeyS' })).toBe('o');
    // Dvorak 의 'v' 는 QWERTY 의 '.' 자리
    expect(shortcutKey({ key: 'v', code: 'Period' })).toBe('v');
  });

  it('글자가 아닌 키는 이름을 소문자로', () => {
    expect(shortcutKey({ key: 'Backspace', code: 'Backspace' })).toBe('backspace');
    expect(shortcutKey({ key: 'Escape', code: 'Escape' })).toBe('escape');
  });
});
