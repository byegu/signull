import { describe, expect, it } from 'vitest';
import { groupByStand } from './sensorStands';

describe('groupByStand', () => {
  it('받침 번호별로 B → W 순서로 묶고 번호 없는 센서는 마지막', () => {
    const names = ['W2', 'B1', '창가', 'W1', 'B2', 'S3'].map((name) => ({ name }));
    expect(groupByStand(names).map((g) => [g.stand, g.nodes.map((n) => n.name)])).toEqual([
      [1, ['B1', 'W1']],
      [2, ['B2', 'W2']],
      [3, ['S3']],
      [null, ['창가']],
    ]);
  });
});
