import { describe, expect, it } from 'vitest';
import { toScanLayoutInput } from '../lib/photo/toLayout';
import { videoSensors } from '../lib/video/sensors';
import type { LayoutResult, VideoLayoutResult } from './layout';
import result from './mock/fixtures/room103.json';
import { fromRoom04, toRoom04 } from './service';

describe('ROOM-04 변환 (103호 영상 결과)', () => {
  const r = result as unknown as LayoutResult & Pick<VideoLayoutResult, 'sensors'>;
  const input = toScanLayoutInput(r, '103호', videoSensors(r));
  const room = toRoom04(input);

  it('책상은 교실 안, 좌석은 자기 책상을 가리킨다', () => {
    for (const o of room.objects) {
      const rad = ((o.rotation ?? 0) * Math.PI) / 180;
      const [cx, cy] = [o.x + o.width / 2, o.y + o.depth / 2];
      for (const [dx, dy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
        const [ox, oy] = [(dx * o.width) / 2, (dy * o.depth) / 2];
        const [x, y] = [cx + ox * Math.cos(rad) - oy * Math.sin(rad), cy + ox * Math.sin(rad) + oy * Math.cos(rad)];
        expect(x).toBeGreaterThanOrEqual(-1e-9);
        expect(x).toBeLessThanOrEqual(room.width + 1e-9);
        expect(y).toBeGreaterThanOrEqual(-1e-9);
        expect(y).toBeLessThanOrEqual(room.depth + 1e-9);
      }
    }
    const ids = new Set(room.objects.map((o) => o.id));
    expect(room.seats.every((s) => ids.has(s.deskId!))).toBe(true);
  });

  it('구역은 방 안 사각형 다각형이 되고, 두께 없는 문은 안쪽으로 두께를 준 뒤 종류·높이를 되살린다', () => {
    const zoned = toRoom04({
      ...input,
      zones: [
        { zoneId: 'door-1', zoneType: 'door', label: null, xM: 0, yM: 2, wM: 0, hM: 0.9, zM: 0, heightM: 2.1 },
        { zoneId: 'cab-1', zoneType: 'obstacle', label: '사물함', xM: 7, yM: 8.5, wM: 1, hM: 1 },
      ],
    });
    expect(zoned.zones.map((z) => [z.type, z.label, z.polygon])).toEqual([
      ['DOOR', '문', [[0, 2], [0.05, 2], [0.05, 2.9], [0, 2.9]]],
      ['OBSTACLE', '사물함', [[7, 8.5], [7.41, 8.5], [7.41, 9.04], [7, 9.04]]],
    ]);
    const [door] = fromRoom04(zoned, 1, []).zones;
    expect(door).toMatchObject({ zoneId: 'door-1', zoneType: 'door', xM: 0, yM: 2, wM: 0.05, hM: 0.9, zM: 0, heightM: 2.1 });
  });

  it('다시 화면 배치로 풀면 좌석 위치·회전이 같다', () => {
    const back = fromRoom04(room, 1, []);
    expect(back.seats.map((s) => [s.label, s.posXM, s.posYM, s.rotDeg])).toEqual(
      input.seats.map((s) => [s.label, s.posXM, s.posYM, ((((s.rotDeg + 180) % 360) + 360) % 360) - 180]),
    );
  });
});
