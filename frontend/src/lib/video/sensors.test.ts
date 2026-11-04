import { describe, expect, it } from 'vitest';
import type { SensorNode } from '../../api/types';
import { foundPlacements, videoSensors } from './sensors';

const node = (id: number, name: string): SensorNode => ({
  sensorNodeId: id,
  name,
  positionHint: '',
  macSuffix: '',
  status: 'online',
  lastRssi: null,
  lastSeenAt: null,
});

describe('videoSensors', () => {
  it('마커 번호 = 센서 번호, 교실 좌표·높이 그대로', () => {
    const r = { sensors: [{ id: 3, x: 1.33, y: 2.0, h: 0.72, detections: 2, spread_cm: 1.5 }] };
    expect(videoSensors(r)).toEqual([{ sensorNodeId: 3, posXM: 1.33, posYM: 2.0, heightM: 0.72 }]);
  });

  it('시트가 없거나 이전 분석 서버 결과면 빈 배열', () => {
    expect(videoSensors({ sensors: [] })).toEqual([]);
    expect(videoSensors({})).toEqual([]);
  });
});

describe('foundPlacements', () => {
  it('찾은 센서만 목록 순서 번호로, 목록에 없는 마커는 뺀다', () => {
    const found = [
      { sensorNodeId: 3, posXM: 1, posYM: 2, heightM: 0.7 },
      { sensorNodeId: 99, posXM: 5, posYM: 5, heightM: 0.7 },
    ];
    const nodes = [node(1, 'S1'), node(2, 'S2'), node(3, 'S3'), node(4, 'S4')];
    expect(foundPlacements(found, nodes)).toEqual([{ sensorNodeId: 3, posXM: 1, posYM: 2, heightM: 0.7, anchorNo: 3 }]);
  });
});
