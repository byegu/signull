import { describe, expect, it } from 'vitest';
import { decodeCloud, sortByHeight } from './cloud';

const b64 = (u8: Uint8Array) => btoa(String.fromCharCode(...u8));

describe('decodeCloud', () => {
  it('교실 좌표 mm → 장면 좌표 m (교실 가운데 원점, 높이는 y), 색은 0~1', () => {
    // 점 두 개: 앞-왼쪽 바닥 (0, 0, 0), 뒤-오른쪽 위 (8000, 9000, 2800) mm
    const pos = new Int16Array([0, 0, 0, 8000, 9000, 2800]);
    const rgb = new Uint8Array([255, 0, 0, 0, 128, 255]);
    const c = decodeCloud({ count: 2, positions: b64(new Uint8Array(pos.buffer)), colors: b64(rgb), path: [], board: null }, 8, 9);
    expect(c.count).toBe(2);
    expect(Array.from(c.positions)).toEqual([-4, 0, -4.5, 4, 2.8, 4.5].map((v) => expect.closeTo(v, 5)));
    expect(c.colors[0]).toBe(1);
    expect(c.colors[4]).toBeCloseTo(128 / 255);
  });

  it('음수 좌표(교실 밖 0.5 m 안)도 그대로', () => {
    const pos = new Int16Array([-300, -200, 50]);
    const c = decodeCloud({ count: 1, positions: b64(new Uint8Array(pos.buffer)), colors: b64(new Uint8Array([1, 2, 3])), path: [], board: null }, 2, 2);
    expect(c.positions[0]).toBeCloseTo(-1.3);
    expect(c.positions[2]).toBeCloseTo(-1.2);
  });
});

describe('sortByHeight', () => {
  it('높이 낮은 순으로 늘어놓고, 높이 아래 점 수를 센다 (색도 같이 옮긴다)', () => {
    const c = sortByHeight({
      positions: new Float32Array([0, 2.0, 0, 1, 0.1, 1, 2, 1.2, 2]),
      colors: new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1]),
      count: 3,
    });
    expect(Array.from(c.positions.filter((_, i) => i % 3 === 1))).toEqual([0.1, 1.2, 2.0].map((v) => expect.closeTo(v, 5)));
    expect(Array.from(c.colors.subarray(0, 3))).toEqual([0, 1, 0]);
    expect(c.below(1.3)).toBe(2);
    expect(c.below(0)).toBe(0);
    expect(c.below(5)).toBe(3);
  });
});
