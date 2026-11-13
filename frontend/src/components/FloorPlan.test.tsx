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

describe('센서 연결 상태 표시 (S15P31B104-206)', () => {
  const sensors = [1, 2, 3, 4].map((id) => ({ sensorNodeId: id, anchorNo: id, posXM: id, posYM: 1, heightM: 1 })) as unknown as RoomLayout['sensors'];
  const node = (id: number, status: 'online' | 'offline' | 'connecting' | 'delayed', excluded = false) =>
    ({ sensorNodeId: id, name: `S${id}`, status, excluded: excluded ? { reason: 'power', excludedAt: '' } : null }) as never;
  const nodes = [node(1, 'online'), node(2, 'delayed'), node(3, 'offline'), node(4, 'offline', true)];

  it('센서마다 상태 단계를 붙이고, 연결 안 된 센서에는 상태 문구를 단다', () => {
    const html = renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} seats={[]} sensors={sensors} sensorNodes={nodes} />);
    expect(html.match(/data-tone="(\w+)"/g)).toEqual(['data-tone="online"', 'data-tone="waiting"', 'data-tone="offline"', 'data-tone="excluded"']);
    expect(html).toContain('응답 지연');
    expect(html).toContain('응답 없음');
    expect(html).toContain('제외');
    expect(html.match(/class="sensor-state"/g)).toHaveLength(3);
  });

  it('센서 목록이 없거나 작은 평면도면 예전 모양 그대로', () => {
    expect(renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} seats={[]} sensors={sensors} />)).not.toContain('data-tone');
    expect(renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} seats={[]} sensors={sensors} sensorNodes={nodes} compact />)).not.toContain('sensor-state');
  });
});

describe('평면도 요소 다듬기 (S15P31B104-206)', () => {
  it('칠판 이름·고정 구역 빗금 무늬를 그린다 (보이는 건 .room-view 화면 CSS 가 정한다)', () => {
    const html = renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} {...layoutPlanProps(layout)} seats={[]} />);
    expect(html).toContain('class="board-label"');
    expect(html).toContain('칠판');
    expect(html).toContain('id="floor-hatch"');
    expect(html).toContain('class="room-floor"');
  });

  it('화면 크기를 재기 전(서버 렌더)에는 --mpp 를 붙이지 않는다', () => {
    const html = renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} seats={[]} />);
    expect(html).not.toContain('--mpp');
  });
});

describe('센서가 모두 응답 없을 때 (S15P31B104-206)', () => {
  const sensors = [1, 2, 3].map((id) => ({ sensorNodeId: id, anchorNo: id, posXM: id, posYM: 1, heightM: 1 })) as unknown as RoomLayout['sensors'];
  const nodes = [1, 2, 3].map((id) => ({ sensorNodeId: id, name: `S${id}`, status: 'offline', excluded: null })) as never;

  it('센서마다 "응답 없음"을 달지 않는다 (범례 아래 한 줄로 알린다)', () => {
    const html = renderToStaticMarkup(<FloorPlan widthM={6} depthM={8} seats={[]} sensors={sensors} sensorNodes={nodes} />);
    expect(html.match(/data-tone="offline"/g)).toHaveLength(3);
    expect(html).not.toContain('응답 없음');
  });
});
