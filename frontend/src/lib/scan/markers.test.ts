import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import type { MarkerObservation } from '../../api/layout';
import test3 from './__fixtures__/classroom-test3.json';
import { aggregateMarkers, findMarkers, listScanFrames, pickEvenly, readMarkerFrame } from './markers';
import { buildTwin, EMPTY_EDITS, parseScan, scanToTwin, type ScanMarker } from '.';

const zipBlob = (name: string) => new Blob([readFileSync(new URL(`./__fixtures__/${name}`, import.meta.url))]);
// scan-frames.zip: 사진 4장. 0 정상, 1 추적 불안정(limited), 2 정상, 3 카메라 자세 없음
const frames = zipBlob('scan-frames.zip');

const ob = (id: number, sensor: [number, number, number], q: Partial<MarkerObservation> = {}): MarkerObservation => ({
  frame: 0,
  id,
  sensor,
  center: sensor,
  reproj_px: 0.5,
  side_px: 80,
  view_deg: 20,
  dist_m: 1,
  ...q,
});

// 103_test_3 마커 실험(Claude outputs/marker_check)에서 사진 1,414장으로 구한 센서 위치 (ARKit 월드, m)
const TEST3_MARKERS: ScanMarker[] = [
  { id: 1, x: -1.3515, y: -1.3943, z: -1.8284, used: 20, detections: 24, spreadCm: 0.6 },
  { id: 2, x: -1.5127, y: -1.414, z: 2.5881, used: 22, detections: 50, spreadCm: 0.4 },
  { id: 3, x: -6.5461, y: -1.3955, z: -1.6731, used: 18, detections: 37, spreadCm: 0.4 },
  { id: 4, x: -5.8899, y: -1.401, z: 3.0599, used: 18, detections: 25, spreadCm: 0.5 },
];

describe('스캔 사진 고르기', () => {
  it('manifest 의 사진 목록을 읽는다. 사진이 없는 ZIP 이면 빈 배열', async () => {
    expect((await listScanFrames(frames)).map((f) => f.index)).toEqual([0, 1, 2, 3]);
    expect(await listScanFrames(zipBlob('deflate-no-manifest.zip'))).toEqual([]);
  });

  it('추적이 불안정하거나 카메라 정보가 없는 사진은 보내지 않는다', async () => {
    const list = await listScanFrames(frames);
    const read = await Promise.all(list.map((f) => readMarkerFrame(frames, f)));
    expect(read.map((f) => f?.index ?? null)).toEqual([0, null, 2, null]);
    expect(read[0]).toMatchObject({ intrinsicsSize: [1920, 1440] });
    expect(await read[0]!.image.text()).toBe('image-0');
  });

  it('전체에서 고르게 고른다', () => {
    const items = Array.from({ length: 1414 }, (_, i) => i);
    const picked = pickEvenly(items, 360);
    expect(picked).toHaveLength(360);
    expect(picked[0]).toBeLessThan(4);
    expect(picked[359]).toBeGreaterThan(1410);
    expect(pickEvenly([1, 2], 360)).toEqual([1, 2]);
  });

  it('묶음으로 나눠 보내고 결과를 모은다', async () => {
    const sent: number[][] = [];
    const progress: [number, number][] = [];
    const markers = await findMarkers(frames, {
      detect: async (batch) => {
        sent.push(batch.map((f) => f.index));
        return { observations: batch.map((f) => ob(2, [f.index, 0, 0])) };
      },
      onProgress: (done, total) => progress.push([done, total]),
    });
    expect(sent).toEqual([[0, 2]]);
    expect(progress.at(-1)).toEqual([4, 4]);
    expect(markers).toMatchObject([{ id: 2, x: 1, detections: 2 }]);
    expect(await findMarkers(zipBlob('deflate-no-manifest.zip'), { detect: async () => ({ observations: [] }) })).toBeNull();
  });
});

describe('검출 모으기', () => {
  it('품질 좋은 검출로 좌표축별 중앙값을 낸다', () => {
    const [m] = aggregateMarkers([
      ob(1, [1.0, 0, 2.0]),
      ob(1, [1.02, 0, 2.0]),
      ob(1, [1.01, 0.01, 2.01]),
      // 재투영 오차가 크거나 너무 작게·비스듬히 찍힌 검출은 뺀다
      ob(1, [3, 3, 3], { reproj_px: 5 }),
      ob(1, [3, 3, 3], { side_px: 20 }),
      ob(1, [3, 3, 3], { view_deg: 75 }),
    ]);
    expect(m).toMatchObject({ id: 1, x: 1.01, y: 0, z: 2.0, used: 3, detections: 6 });
    expect(m.spreadCm).toBeLessThan(1.5);
  });

  it('좋은 검출이 3건보다 적으면 전부 쓴다', () => {
    const [m] = aggregateMarkers([ob(4, [1, 0, 0]), ob(4, [2, 0, 0], { side_px: 30 })]);
    expect(m).toMatchObject({ used: 2, x: 1.5 });
  });
});

describe('마커 → 교실 좌표', () => {
  const scan = { ...parseScan(test3), markers: TEST3_MARKERS };

  it('test_3: 센서 4개가 교실 안 바닥에 놓이고, 센서 사이 거리가 실험값과 같다', () => {
    const t = scanToTwin(scan);
    expect(t.sensors.map((s) => s.sensorNodeId)).toEqual([1, 2, 3, 4]);
    for (const s of t.sensors) {
      expect(s.posXM).toBeGreaterThan(0);
      expect(s.posXM).toBeLessThan(t.room.widthM);
      expect(s.posYM).toBeGreaterThan(0);
      expect(s.posYM).toBeLessThan(t.room.depthM);
      // 바닥에 둔 시트 (실험: 바닥 대비 0~3 cm)
      expect(s.heightM).toBeLessThan(0.1);
    }
    const d = (a: number, b: number) => Math.hypot(t.sensors[a].posXM - t.sensors[b].posXM, t.sensors[a].posYM - t.sensors[b].posYM);
    expect(d(0, 1)).toBeCloseTo(4.42, 1);
    expect(d(0, 3)).toBeCloseTo(6.67, 1);
    expect(d(1, 2)).toBeCloseTo(6.6, 1);
  });

  it('칠판 방향을 바꿔도 같은 센서끼리 거리는 그대로다', () => {
    const a = buildTwin(scan, EMPTY_EDITS).sensors;
    const b = buildTwin(scan, { ...EMPTY_EDITS, front: 'bottom' }).sensors;
    const dist = (s: typeof a) => Math.hypot(s[0].posXM - s[3].posXM, s[0].posYM - s[3].posYM);
    // 좌표를 cm 로 반올림해서 1 cm 안쪽 차이는 남는다
    expect(Math.abs(dist(b) - dist(a))).toBeLessThan(0.015);
    expect(b[0].posXM).not.toBeCloseTo(a[0].posXM, 1);
  });

  it('교실 밖 마커는 빼고 알린다', () => {
    const t = scanToTwin({ ...scan, markers: [...TEST3_MARKERS, { ...TEST3_MARKERS[0], id: 6, x: 30 }] });
    expect(t.sensors).toHaveLength(4);
    expect(t.warnings.some((w) => w.includes('마커 6번'))).toBe(true);
  });

  it('마커를 찾지 않았으면 센서가 없다', () => {
    expect(scanToTwin(parseScan(test3)).sensors).toEqual([]);
  });
});
