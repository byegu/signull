import { describe, expect, it } from 'vitest';
import type { SensorPlacement } from '../api/types';
import { defaultSensorPlacements } from './grid';
import { addSensorPlacement, canRemoveSensor, MIN_USED_SENSORS, removeSensorPlacement, unplacedSensors, usedSensors } from './sensorUse';

const ids = [1, 2, 3, 4, 5, 6];
const nodes = ids.map((id) => ({ sensorNodeId: id, name: `S${id}` }));
const placed = (list: number[]): SensorPlacement[] => defaultSensorPlacements(8, 6, ids).filter((s) => list.includes(s.sensorNodeId));

describe('쓰는 센서 (배치에 등록한 센서)', () => {
  it('배치에 있는 센서만 쓴다', () => {
    expect(usedSensors(nodes, { sensors: placed([1, 3, 4]) }).map((n) => n.name)).toEqual(['S1', 'S3', 'S4']);
  });

  it('배치가 없거나 배치에 센서가 없으면 모든 센서를 쓴다', () => {
    expect(usedSensors(nodes, null)).toHaveLength(6);
    expect(usedSensors(nodes, { sensors: [] })).toHaveLength(6);
  });

  it('배치에 없는 센서는 다시 추가할 후보다', () => {
    expect(unplacedSensors(nodes, placed([1, 2, 3, 4])).map((n) => n.sensorNodeId)).toEqual([5, 6]);
  });
});

describe('센서 삭제·추가', () => {
  it('센서를 빼면 배치에서 사라진다', () => {
    expect(removeSensorPlacement(placed(ids), 2).map((s) => s.sensorNodeId)).toEqual([1, 3, 4, 5, 6]);
  });

  it(`최소 ${MIN_USED_SENSORS}개 밑으로는 빼지 않는다`, () => {
    const three = placed([1, 2, 3]);
    expect(canRemoveSensor(three)).toBe(false);
    expect(removeSensorPlacement(three, 1)).toBe(three);
    expect(canRemoveSensor(placed([1, 2, 3, 4]))).toBe(true);
  });

  it('다시 넣은 센서는 원래 기본 위치·번호로 돌아오고 번호 순으로 놓인다', () => {
    const back = addSensorPlacement(placed([1, 3, 4]), 2, ids, 8, 6);
    expect(back.map((s) => s.sensorNodeId)).toEqual([1, 2, 3, 4]);
    expect(back[1]).toEqual(defaultSensorPlacements(8, 6, ids)[1]);
  });

  it('이미 있는 센서나 모르는 센서는 넣지 않는다', () => {
    const list = placed([1, 2, 3]);
    expect(addSensorPlacement(list, 1, ids, 8, 6)).toBe(list);
    expect(addSensorPlacement(list, 99, ids, 8, 6)).toBe(list);
  });
});
