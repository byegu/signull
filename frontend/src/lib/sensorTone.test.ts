import { describe, expect, it } from 'vitest';
import { sensorStateText, sensorTone } from './sensorTone';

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
