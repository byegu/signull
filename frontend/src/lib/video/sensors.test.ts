import { describe, expect, it } from 'vitest';
import type { SensorNode } from '../../api/types';
import { foundPlacements, installNo, matchSheets, videoSensors } from './sensors';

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
  it('찾은 시트는 등록 센서가 없어도 모두 그리고, 번호는 시트 번호다', () => {
    const found = [
      { sensorNodeId: 3, posXM: 1, posYM: 2, heightM: 0.7 },
      { sensorNodeId: 6, posXM: 5, posYM: 5, heightM: 0.7 },
    ];
    expect(foundPlacements(found)).toEqual([
      { sensorNodeId: 3, posXM: 1, posYM: 2, heightM: 0.7, anchorNo: 3 },
      { sensorNodeId: 6, posXM: 5, posYM: 5, heightM: 0.7, anchorNo: 6 },
    ]);
  });
});

describe('installNo', () => {
  it('라벨에서 설치 번호를 읽는다', () => {
    expect(['S1', 's01', '6', '센서 2', ' S5 ', 'W3', 'b04'].map(installNo)).toEqual([1, 1, 6, 2, 5, 3, 4]);
    expect(['', 'A실 센서', 'S0', null, undefined, 'S1-2'].map(installNo)).toEqual([null, null, null, null, null, null]);
    // 받침 번호 + 종류(BLE·와이파이) 라벨 (S15P31B104-197)
    expect(['S3-B', 's3-w', 'S03 - B'].map(installNo)).toEqual([3, 3, 3]);
    expect(['S3-X', 'S3-BW', 'S-B'].map(installNo)).toEqual([null, null, null]);
  });
});

describe('matchSheets', () => {
  it('시트 번호와 같은 설치 번호의 등록 센서와 짝짓고, 없으면 null', () => {
    const found = [{ sensorNodeId: 1, posXM: 1, posYM: 1, heightM: 0.7 }, { sensorNodeId: 5, posXM: 2, posYM: 2, heightM: 0.7 }];
    const nodes = [{ ...node(1, 'S1'), serverNodeId: '41' }, { ...node(2, 'S2'), serverNodeId: '42' }];
    expect(matchSheets(found, nodes).map(({ sheet, node: n }) => [sheet.sensorNodeId, n?.serverNodeId ?? null])).toEqual([[1, '41'], [5, null]]);
  });
});
