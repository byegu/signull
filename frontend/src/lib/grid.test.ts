import { describe, expect, it } from 'vitest';
import classroom from './scan/samples/classroom-3x3.json';
import { buildTwin, EMPTY_EDITS, parseScan } from './scan';
import { defaultSensorPlacements, defaultZones, renumberSeats, seatConflicts, withMarkerSensors } from './grid';

// 스캔된 책상만 좌석으로 쓴 배치. 자동 좌석은 붙은 테이블의 마주 보는 의자까지 좌석이 돼서 겹침 경고가 난다 (autoSeats.test.ts)
const twin = buildTwin(parseScan(classroom), { ...EMPTY_EDITS, seatBasis: 'desk' });
const { wM, dM } = twin.desk;

describe('배치 도우미', () => {
  it('수거함·감독관 기본 위치는 좌석·고정 구역·장애물·문과 겹치지 않는다', () => {
    const zones = defaultZones(twin.room.widthM, twin.room.depthM, twin.seats, twin.zones, wM, dM);
    expect(zones.map((z) => z.zoneType)).toEqual(['collection', 'proctor']);
    // 스캔 그대로의 배치에는 겹침 경고가 없어야 한다
    expect(seatConflicts(twin.seats, [...twin.zones, ...zones], wM, dM).size).toBe(0);
    for (const z of zones) {
      for (const b of twin.zones) {
        const hit = z.xM < b.xM + b.wM && b.xM < z.xM + z.wM && z.yM < b.yM + b.hM && b.yM < z.yM + z.hM;
        expect(hit, `${z.zoneType} ↔ ${b.zoneType}`).toBe(false);
      }
    }
  });

  it('고정 구역에 놓인 좌석과 겹친 좌석을 찾는다', () => {
    const fixed = twin.zones.find((z) => z.zoneType === 'fixed')!;
    const [a, b] = twin.seats;
    const seats = [
      ...twin.seats,
      { ...a, seatId: 'on-fixed', posXM: fixed.xM + fixed.wM / 2, posYM: fixed.yM + fixed.hM / 2 },
      { ...b, seatId: 'on-desk', posXM: b.posXM + 0.1 },
    ];
    const bad = seatConflicts(seats, twin.zones, wM, dM);
    expect(bad.has('on-fixed')).toBe(true);
    expect(bad.has('on-desk')).toBe(true);
    expect(bad.has(b.seatId)).toBe(true);
    expect(bad.has(a.seatId)).toBe(false);
  });

  it('책상이 앞뒤로 조금씩 엇갈려도 같은 행으로 묶는다', () => {
    const at = (id: string, x: number, y: number) => ({ seatId: id, label: '?', posXM: x, posYM: y, rowNo: null, colNo: null, rotDeg: 0 });
    // 가운데 줄: 오른쪽 책상이 0.4m 앞으로 나와 있다. 첫 좌석 기준으로 묶으면 가운데 책상이 다음 행으로 밀린다
    const seats = [at('l1', 1, 1.0), at('m1', 3, 1.05), at('r1', 5, 0.95), at('l2', 1, 2.9), at('m2', 3, 3.1), at('r2', 5, 2.7), at('l3', 1, 4.6), at('m3', 3, 4.6), at('r3', 5, 4.6)];
    const labels = Object.fromEntries(renumberSeats(seats, 0.8).map((s) => [s.seatId, s.label]));
    expect(labels).toMatchObject({ l2: 'B1', m2: 'B2', r2: 'B3', l3: 'C1', m3: 'C2', r3: 'C3' });
  });

  it('번호 정렬은 스캔 변환과 같은 행 기준을 쓴다', () => {
    const shuffled = [...twin.seats].reverse().map((s) => ({ ...s, label: '?' }));
    expect(renumberSeats(shuffled, dM).map((s) => s.label).sort()).toEqual(twin.seats.map((s) => s.label).sort());
  });

  it('마커로 찾은 센서만 기본 위치를 덮어쓰고 번호는 그대로 둔다', () => {
    const base = defaultSensorPlacements(8, 9, [1, 2, 3, 4]);
    const merged = withMarkerSensors(base, [{ sensorNodeId: 3, posXM: 2.5, posYM: 5.4, heightM: 0.03 }]);
    expect(merged[2]).toEqual({ sensorNodeId: 3, anchorNo: 3, posXM: 2.5, posYM: 5.4, heightM: 0.03 });
    expect(merged.filter((_, i) => i !== 2)).toEqual(base.filter((_, i) => i !== 2));
    expect(withMarkerSensors(base)).toEqual(base);
  });

  it('센서가 5·6개면 5번은 왼벽 가운데, 6번은 오른벽 가운데에 두고 영상에서 찾은 위치로 덮어쓴다', () => {
    const base = defaultSensorPlacements(8, 9, [1, 2, 3, 4, 5, 6]);
    expect(base.map((s) => s.anchorNo)).toEqual([1, 2, 3, 4, 5, 6]);
    expect(base.slice(4).map((s) => [s.posXM, s.posYM])).toEqual([[0.3, 4.5], [7.7, 4.5]]);
    const merged = withMarkerSensors(base, [{ sensorNodeId: 6, posXM: 7.1, posYM: 5.2, heightM: 0 }]);
    expect(merged[5]).toEqual({ sensorNodeId: 6, anchorNo: 6, posXM: 7.1, posYM: 5.2, heightM: 0 });
  });
});
