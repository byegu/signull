import { describe, expect, it } from 'vitest';
import { decodeCloud } from '../../lib/video/cloud';
import { room103, room103Cloud } from './room103';

describe('room103 (실제 103호 영상 모델링)', () => {
  it('영상 등록과 같은 변환으로 교실 안에 좌석 16개를 만든다', () => {
    const { widthM, depthM, layout } = room103();
    expect([widthM, depthM]).toEqual([7.41, 9.04]);
    expect(layout.seats.map((s) => s.label).sort()).toEqual(['A3', 'B1', 'B2', 'B3', 'B4', 'B5', 'C1', 'C2', 'C3', 'C4', 'C5', 'D1', 'D2', 'D3', 'D4', 'D5']);
    for (const s of [...layout.seats, ...layout.sensors]) {
      expect(s.posXM).toBeGreaterThanOrEqual(0);
      expect(s.posXM).toBeLessThanOrEqual(widthM);
      expect(s.posYM).toBeGreaterThanOrEqual(0);
      expect(s.posYM).toBeLessThanOrEqual(depthM);
    }
  });

  it('점군은 바이트 길이가 점 수와 맞고 풀 수 있다', async () => {
    const cloud = await room103Cloud();
    expect(cloud.count).toBe(80000);
    expect(decodeCloud(cloud, 7.41, 9.04).count).toBe(80000);
  });
});
