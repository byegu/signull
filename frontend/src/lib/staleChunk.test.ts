import { describe, expect, it, vi } from 'vitest';
import { isStaleChunkError, reloadOnce } from './staleChunk';

function memory() {
  const data = new Map<string, string>();
  return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) };
}

describe('늦게 불러오는 파일 오류 판별', () => {
  it('브라우저별 문구를 알아본다', () => {
    expect(isStaleChunkError(new TypeError('Failed to fetch dynamically imported module: https://x/assets/Room3D-ab12.js'))).toBe(true);
    expect(isStaleChunkError(new TypeError('Importing a module script failed.'))).toBe(true);
    expect(isStaleChunkError(new TypeError('error loading dynamically imported module: https://x/assets/Room3D-ab12.js'))).toBe(true);
    expect(isStaleChunkError(new Error('Unable to preload CSS for /assets/a.css'))).toBe(true);
  });
  it('다른 오류는 아니다', () => {
    expect(isStaleChunkError(new Error('Cannot read properties of undefined'))).toBe(false);
    expect(isStaleChunkError(null)).toBe(false);
  });
});

describe('한 번만 새로고침', () => {
  it('처음에는 새로고침한다', () => {
    const reload = vi.fn();
    expect(reloadOnce(100_000, memory(), reload)).toBe(true);
    expect(reload).toHaveBeenCalledOnce();
  });
  it('방금 새로고침했는데 또 실패하면 반복하지 않는다', () => {
    const store = memory();
    const reload = vi.fn();
    reloadOnce(100_000, store, reload);
    expect(reloadOnce(105_000, store, reload)).toBe(false);
    expect(reload).toHaveBeenCalledOnce();
  });
  it('시간이 지나 다시 배포되면 또 새로고침한다', () => {
    const store = memory();
    const reload = vi.fn();
    reloadOnce(100_000, store, reload);
    expect(reloadOnce(200_000, store, reload)).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
  });
  it('저장소를 못 쓰면 새로고침하지 않는다 (반복을 막을 수 없어서)', () => {
    const reload = vi.fn();
    expect(reloadOnce(100_000, null, reload)).toBe(false);
    const broken = { getItem: () => { throw new Error('denied'); }, setItem: () => {} };
    expect(reloadOnce(100_000, broken, reload)).toBe(false);
    expect(reload).not.toHaveBeenCalled();
  });
});
