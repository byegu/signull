import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { SensorNode } from '../api';
import { SilentSensorBanner } from './SensorLegend';

const place = (...ids: number[]) => ids.map((sensorNodeId) => ({ sensorNodeId }));
const node = (sensorNodeId: number, status: SensorNode['status']) => ({ sensorNodeId, name: `S${sensorNodeId}`, status, excluded: null }) as unknown as SensorNode;

describe('SilentSensorBanner (S15P31B104-206)', () => {
  it('센서가 모두 응답 없으면 평면도 위 경고 띠를 보인다', () => {
    const html = renderToStaticMarkup(<SilentSensorBanner sensors={place(1, 2, 3, 4)} sensorNodes={[1, 2, 3, 4].map((id) => node(id, 'offline'))} />);
    expect(html).toContain('sensor-silent-banner');
    expect(html).toContain('센서 4개 모두 응답 없음');
  });

  it('하나라도 연결돼 있으면 아무것도 그리지 않는다', () => {
    const html = renderToStaticMarkup(<SilentSensorBanner sensors={place(1, 2)} sensorNodes={[node(1, 'offline'), node(2, 'online')]} />);
    expect(html).toBe('');
  });
});
