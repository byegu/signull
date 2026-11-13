import { inflateRawSync } from 'node:zlib';
import { describe, expect, it } from 'vitest';
import { crc32, sensorAgentZip } from '../../sensor-agent-zip';

describe('센서 연결 프로그램 zip (S15P31B104-197)', () => {
  it('crc32 표준 값', () => {
    expect(crc32(new TextEncoder().encode('123456789'))).toBe(0xcbf43926);
  });

  it('설치에 필요한 파일을 폴더 하나에 담고 내용이 원본과 같다', () => {
    const zip = sensorAgentZip();
    const names: string[] = [];
    let p = 0;
    while (zip.readUInt32LE(p) === 0x04034b50) {
      const size = zip.readUInt32LE(p + 18);
      const nameLen = zip.readUInt16LE(p + 26);
      const name = zip.subarray(p + 30, p + 30 + nameLen).toString('ascii');
      const data = inflateRawSync(zip.subarray(p + 30 + nameLen, p + 30 + nameLen + size));
      expect(crc32(data)).toBe(zip.readUInt32LE(p + 14));
      expect(data.length).toBe(zip.readUInt32LE(p + 22));
      names.push(name);
      p += 30 + nameLen + size;
    }
    expect(names).toContain('signull-sensor/install.cmd');
    expect(names).toContain('signull-sensor/signull_sensor.pyw');
    expect(names.every((n) => n.startsWith('signull-sensor/'))).toBe(true);
  });
});
