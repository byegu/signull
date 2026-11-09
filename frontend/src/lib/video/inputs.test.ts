import { describe, expect, it } from 'vitest';
import { ROOM_MAX_M, ROOM_MIN_M, roomSizeError } from './inputs';

describe('roomSizeError', () => {
  it('비우면 영상으로 추정하므로 통과', () => {
    expect(roomSizeError(null, null)).toBeNull();
  });

  it('3~30 m 안이면 통과 (경계 포함)', () => {
    expect(roomSizeError(ROOM_MIN_M, ROOM_MAX_M)).toBeNull();
    expect(roomSizeError(9.5, 7.2)).toBeNull();
  });

  it('범위를 넘으면 저장 단계와 같은 3~30 m 안내', () => {
    for (const [w, d] of [
      [1000, 1000],
      [2.5, 8],
      [9, 30.5],
    ]) {
      expect(roomSizeError(w, d)).toBe('가로·세로는 3~30 m 로 넣어 주세요');
    }
  });

  it('하나만 넣으면 둘 다 넣으라고 안내', () => {
    expect(roomSizeError(9, null)).toMatch('둘 다');
  });
});
