import { describe, expect, it } from 'vitest';
import type { SensorPlacement, Zone } from '../api/types';
import { badHeightSensors, heightErrorText, isBadHeight, isPlacementChanged } from './placement';

const sensor = (id: number, over: Partial<SensorPlacement> = {}): SensorPlacement => ({ sensorNodeId: id, anchorNo: id, posXM: id, posYM: 1, heightM: 2, ...over });
const zone = (id: string, over: Partial<Zone> = {}): Zone => ({ zoneId: id, zoneType: 'fixed', label: null, xM: 1, yM: 1, wM: 1, hM: 1, ...over });

const saved = {
  sensors: [sensor(1), sensor(2)],
  zones: [zone('z-collection', { zoneType: 'collection', label: '수거함' }), zone('z-proctor', { zoneType: 'proctor', label: '감독관' }), zone('door-1', { zoneType: 'door' })],
};

describe('센서·구역 배치 변경 판정', () => {
  it('값이 같으면 배열 순서가 달라도 변경이 아니다 (초기화하면 스캔 구역이 앞으로 온다)', () => {
    const reordered = { sensors: [saved.sensors[1], saved.sensors[0]], zones: [saved.zones[2], saved.zones[0], saved.zones[1]] };
    expect(isPlacementChanged(saved, reordered)).toBe(false);
  });

  it('객체 키 순서가 달라도 변경이 아니다 (서버 응답 순서)', () => {
    const s = saved.sensors[0];
    const keysReversed = { heightM: s.heightM, posYM: s.posYM, posXM: s.posXM, anchorNo: s.anchorNo, sensorNodeId: s.sensorNodeId };
    expect(isPlacementChanged(saved, { ...saved, sensors: [keysReversed, saved.sensors[1]] })).toBe(false);
  });

  it('값이 undefined 인 키는 없는 키와 같게 본다', () => {
    const withUndefined = saved.zones.map((z) => ({ ...z, zM: undefined }));
    expect(isPlacementChanged(saved, { ...saved, zones: withUndefined })).toBe(false);
  });

  it('위치·높이·구역 크기가 바뀌면 변경이다', () => {
    expect(isPlacementChanged(saved, { ...saved, sensors: [sensor(1, { posXM: 1.5 }), sensor(2)] })).toBe(true);
    expect(isPlacementChanged(saved, { ...saved, sensors: [sensor(1, { heightM: 2.4 }), sensor(2)] })).toBe(true);
    expect(isPlacementChanged(saved, { ...saved, zones: [saved.zones[0], { ...saved.zones[1], wM: 2 }, saved.zones[2]] })).toBe(true);
  });

  it('센서·구역이 추가되거나 빠지면 변경이다', () => {
    expect(isPlacementChanged(saved, { ...saved, sensors: [...saved.sensors, sensor(3)] })).toBe(true);
    expect(isPlacementChanged(saved, { ...saved, sensors: [saved.sensors[0]] })).toBe(true);
    expect(isPlacementChanged(saved, { ...saved, zones: saved.zones.slice(1) })).toBe(true);
  });

  it('개수가 같아도 다른 센서로 바뀌면 변경이다', () => {
    expect(isPlacementChanged(saved, { ...saved, sensors: [sensor(1), sensor(3)] })).toBe(true);
  });
});

describe('설치 높이 검사', () => {
  it('0~5 m 경계는 허용하고 범위 밖·숫자가 아닌 값은 막는다', () => {
    expect(isBadHeight({ heightM: 0 })).toBe(false);
    expect(isBadHeight({ heightM: 5 })).toBe(false);
    expect(isBadHeight({ heightM: -0.1 })).toBe(true);
    expect(isBadHeight({ heightM: 5.1 })).toBe(true);
    expect(isBadHeight({ heightM: Number.NaN })).toBe(true);
  });

  it('잘못된 센서만 골라 이름을 오류 문구에 적고, 모두 맞으면 문구가 없다', () => {
    const list = [sensor(1, { heightM: 9 }), sensor(2), sensor(3, { heightM: 7 })];
    expect(badHeightSensors(list).map((s) => s.sensorNodeId)).toEqual([1, 3]);
    expect(heightErrorText(['S1', 'S3'])).toBe('S1·S3 설치 높이는 0~5 m 사이로 적어 주세요');
    expect(heightErrorText([])).toBeNull();
  });
});
