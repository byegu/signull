import { describe, expect, it } from 'vitest';
import { sensorStateText, sensorTone, silentSensorCount } from './sensorTone';

describe('sensorTone', () => {
  it('상태를 모르면 null (예전처럼 파란색)', () => {
    expect(sensorTone(undefined)).toBeNull();
    expect(sensorStateText(undefined)).toBeNull();
  });

  it('연결됨은 문구 없이 online', () => {
    expect(sensorTone({ status: 'online' })).toBe('online');
    expect(sensorStateText({ status: 'online' })).toBeNull();
  });

  it('연결 중·응답 지연은 waiting', () => {
    expect(sensorTone({ status: 'connecting' })).toBe('waiting');
    expect(sensorStateText({ status: 'connecting' })).toBe('연결 중');
    expect(sensorTone({ status: 'delayed' })).toBe('waiting');
    expect(sensorStateText({ status: 'delayed' })).toBe('응답 지연');
  });

  it('응답 없음은 offline, 뺀 센서는 excluded', () => {
    expect(sensorTone({ status: 'offline' })).toBe('offline');
    expect(sensorStateText({ status: 'offline' })).toBe('응답 없음');
    const excluded = { status: 'offline' as const, excluded: { reason: 'power' as const, excludedAt: '' } };
    expect(sensorTone(excluded)).toBe('excluded');
    expect(sensorStateText(excluded)).toBe('제외');
  });
});

describe('silentSensorCount', () => {
  const place = (...ids: number[]) => ids.map((sensorNodeId) => ({ sensorNodeId }));
  const node = (sensorNodeId: number, status: 'online' | 'offline' | 'delayed', excluded = false) =>
    ({ sensorNodeId, status, excluded: excluded ? { reason: 'power' as const, excludedAt: '' } : null });

  it('배치한 센서가 모두 응답 없으면 그 수', () => {
    expect(silentSensorCount(place(1, 2, 3), [node(1, 'offline'), node(2, 'offline'), node(3, 'offline')])).toBe(3);
  });

  it('제외한 센서는 세지 않는다', () => {
    expect(silentSensorCount(place(1, 2, 3), [node(1, 'offline'), node(2, 'offline'), node(3, 'offline', true)])).toBe(2);
  });

  it('하나라도 연결되거나 지연 중이면 null', () => {
    expect(silentSensorCount(place(1, 2), [node(1, 'offline'), node(2, 'online')])).toBeNull();
    expect(silentSensorCount(place(1, 2), [node(1, 'offline'), node(2, 'delayed')])).toBeNull();
  });

  it('센서가 1개뿐이거나 상태를 모르면 null', () => {
    expect(silentSensorCount(place(1), [node(1, 'offline')])).toBeNull();
    expect(silentSensorCount(place(1, 2), [])).toBeNull();
  });
});
