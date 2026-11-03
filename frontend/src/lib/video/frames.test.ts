import { describe, expect, it } from 'vitest';
import { checkDuration, fitSize, frameTimes, pickKeyframes, sharpness } from './frames';

describe('frameTimes', () => {
  it('짧은 영상은 초당 4장', () => {
    const t = frameTimes(30);
    expect(t).toHaveLength(120);
    expect(t[1] - t[0]).toBeCloseTo(0.25);
    expect(t.at(-1)!).toBeLessThan(30);
  });

  it('긴 영상은 최대 장 수를 넘지 않게 간격을 넓힌다', () => {
    const t = frameTimes(120, 4, 240);
    expect(t.length).toBeLessThanOrEqual(240);
    expect(t.length).toBeGreaterThan(235);
    expect(t[1] - t[0]).toBeCloseTo(0.5);
  });

  it('길이를 모르면 빈 목록', () => {
    expect(frameTimes(NaN)).toEqual([]);
    expect(frameTimes(0)).toEqual([]);
  });
});

describe('fitSize', () => {
  it('긴 변을 768 로 줄이고 짝수로 맞춘다', () => {
    expect(fitSize(1920, 1080)).toEqual([768, 432]);
    expect(fitSize(1080, 1920)).toEqual([432, 768]);
  });

  it('작은 영상은 늘리지 않는다', () => {
    expect(fitSize(640, 360)).toEqual([640, 360]);
  });
});

describe('sharpness', () => {
  it('무늬가 뚜렷할수록 크고, 평평하면 0', () => {
    const w = 16;
    const flat = new Array(w * w).fill(128);
    const checker = Array.from({ length: w * w }, (_, i) => ((i % w) + Math.floor(i / w)) % 2 ? 255 : 0);
    const soft = Array.from({ length: w * w }, (_, i) => 128 + ((i % w) - 8) * 4);
    expect(sharpness(flat, w, w)).toBe(0);
    expect(sharpness(checker, w, w)).toBeGreaterThan(sharpness(soft, w, w));
  });
});

describe('pickKeyframes', () => {
  it('구간마다 가장 선명한 프레임을 시간 순으로 고른다', () => {
    const scores = [1, 5, 2, 0, 9, 3, 4, 1, 2, 8, 1, 1];
    expect(pickKeyframes(scores, 4)).toEqual([1, 4, 6, 9]);
  });

  it('프레임이 키프레임 수보다 적으면 모두', () => {
    expect(pickKeyframes([1, 2, 3], 5)).toEqual([0, 1, 2]);
  });

  it('흐린 구간에서도 하나씩은 고른다 (고르게 퍼짐)', () => {
    const scores = Array.from({ length: 100 }, (_, i) => (i < 50 ? 100 : 1));
    const k = pickKeyframes(scores, 10);
    expect(k).toHaveLength(10);
    expect(k.filter((i) => i >= 50)).toHaveLength(5);
  });
});

describe('checkDuration', () => {
  it('15초 미만·3분 초과는 안내', () => {
    expect(checkDuration(8)).toMatch('짧아요');
    expect(checkDuration(200)).toMatch('길어요');
    expect(checkDuration(45)).toBeNull();
    expect(checkDuration(NaN)).toMatch('읽지 못했어요');
  });
});
