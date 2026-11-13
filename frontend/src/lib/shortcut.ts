/** 글자 단축키를 자판 위치로 찾는 표. 한글 2벌식은 QWERTY 와 위치가 같다 */
const KEY_BY_CODE: Record<string, string> = {
  KeyA: 'a', KeyB: 'b', KeyC: 'c', KeyD: 'd', KeyE: 'e', KeyF: 'f', KeyG: 'g', KeyH: 'h', KeyI: 'i', KeyJ: 'j', KeyK: 'k', KeyL: 'l', KeyM: 'm',
  KeyN: 'n', KeyO: 'o', KeyP: 'p', KeyQ: 'q', KeyR: 'r', KeyS: 's', KeyT: 't', KeyU: 'u', KeyV: 'v', KeyW: 'w', KeyX: 'x', KeyY: 'y', KeyZ: 'z',
};

/**
 * 단축키로 볼 글자(소문자). 라틴 글자가 들어오면 그 글자를 쓰고(Dvorak·Colemak 도 눈에 보이는 글자대로),
 * 한글 입력 상태처럼 라틴 글자가 아니면('ㅍ') 자판 위치(e.code)로 찾는다. 그 밖의 키는 e.key 를 소문자로 ('backspace', 'escape').
 */
export function shortcutKey(e: Pick<KeyboardEvent, 'key' | 'code'>): string {
  if (/^[a-z]$/i.test(e.key)) return e.key.toLowerCase();
  return KEY_BY_CODE[e.code] ?? e.key.toLowerCase();
}
