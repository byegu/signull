import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { RoomLayout } from '../api';
import { HIDDEN_ZONE_TYPES, visibleZones } from '../lib/zones';
import { FloorPlan, layoutPlanProps } from './FloorPlan';

const zone = (zoneId: string, zoneType: RoomLayout['zones'][number]['zoneType']) =>
  ({ zoneId, zoneType, label: zoneId, xM: 1, yM: 1, wM: 1, hM: 0.5 }) as RoomLayout['zones'][number];

const layout = {
  deskWM: 0.6,
  deskDM: 0.4,
  walls: [],
  seats: [],
  sensors: [],
  zones: [zone('z-collection', 'collection'), zone('z-proctor', 'proctor'), zone('z-door', 'door'), zone('z-fixed', 'fixed')],
} as unknown as RoomLayout;

describe('숨기는 구역 (S15P31B104-200)', () => {
  it('수거함·감독관 위치만 빼고 나머지 구역은 그대로 둔다', () => {
    expect([...HIDDEN_ZONE_TYPES].sort()).toEqual(['collection', 'proctor']);
    expect(visibleZones(layout.zones).map((z) => z.zoneId)).toEqual(['z-door', 'z-fixed']);
  });

  it('layoutPlanProps 로 그린 평면도에는 수거함·감독관 위치가 없다', () => {
    const html = renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} {...layoutPlanProps(layout)} seats={[]} />);
    expect(html).not.toContain('class="proctor');
    expect(html).not.toContain('감독관');
    expect(html).not.toContain('z-collection');
  });
});

describe('기준선 기기 목록과 평면도 연결 (focusHitNo)', () => {
  const hits = [{ no: 1, xM: 1, yM: 1 }, { no: 2, xM: 3, yM: 4 }];
  const render = (focusHitNo: number | null) =>
    renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} seats={[]} hits={hits} focusHitNo={focusHitNo} compact />);

  it('고른 번호의 자리에만 둘레를 그린다', () => {
    const html = render(2);
    expect(html.match(/class="hit-focus"/g)).toHaveLength(1);
    expect(html).toMatch(/class="hit-focus" cx="3" cy="4"/);
  });

  it('고른 번호가 없으면 둘레를 그리지 않는다', () => {
    expect(render(null)).not.toContain('hit-focus');
    expect(render(9)).not.toContain('hit-focus');
  });
});
