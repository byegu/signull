// 현장 노트북용 센서 연결 프로그램(infra/sensor-forwarder)을 빌드 때 zip 으로 묶어 /downloads 에 싣는다 (S15P31B104-197).
// 감독관이 웹 화면(센서 연결)에서 바로 받게 하려는 것. 소스는 저장소의 파일 그대로라 따로 커밋한 zip 과 어긋날 일이 없다.
// 접속 키 같은 비밀값은 넣지 않는다 — 프로그램을 처음 열 때 입력한다.
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { deflateRawSync } from 'node:zlib';
import type { Plugin } from 'vite';

export const SENSOR_AGENT_ZIP = 'downloads/signull-sensor.zip';
const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '../infra/sensor-forwarder');
// 압축을 풀면 signull-sensor 폴더 하나가 생긴다. install.cmd 를 더블클릭하면 install.ps1 이 설치한다
const FILES = [
  'install.cmd', 'install.ps1', 'agent.py', 'forward.py', 'signull_sensor.pyw', 'signull.ico', 'README.md',
  'mqtt_lite.py', 'net_decode.py', 'gateway_publish.py', // MQTT 관측 전송(S15P31B104-110). 설정이 없으면 불러오지 않는다
];
const FOLDER = 'signull-sensor/';

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

export function crc32(data: Uint8Array): number {
  let c = 0xffffffff;
  for (const b of data) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** 파일 이름·내용 목록으로 deflate zip 을 만든다. 이름은 ASCII 만 쓴다(Windows 탐색기 호환). */
export function buildZip(entries: { name: string; data: Uint8Array }[], date = new Date(2026, 10, 12)): Buffer {
  const dosTime = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1);
  const dosDate = ((date.getFullYear() - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const e of entries) {
    const name = Buffer.from(e.name, 'ascii');
    const packed = deflateRawSync(e.data);
    const crc = crc32(e.data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0, 6);
    local.writeUInt16LE(8, 8);
    local.writeUInt16LE(dosTime, 10);
    local.writeUInt16LE(dosDate, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(packed.length, 18);
    local.writeUInt32LE(e.data.length, 22);
    local.writeUInt16LE(name.length, 26);
    local.writeUInt16LE(0, 28);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0, 8);
    central.writeUInt16LE(8, 10);
    central.writeUInt16LE(dosTime, 12);
    central.writeUInt16LE(dosDate, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(packed.length, 20);
    central.writeUInt32LE(e.data.length, 24);
    central.writeUInt16LE(name.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, name, packed);
    centrals.push(central, name);
    offset += local.length + name.length + packed.length;
  }
  const dir = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(dir.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, dir, end]);
}

export function sensorAgentZip(): Buffer {
  return buildZip(FILES.map((f) => ({ name: FOLDER + f, data: readFileSync(resolve(SOURCE, f)) })));
}

/** 빌드 결과(dist/downloads)에 zip 을 싣고, 개발 서버에서도 같은 주소로 내려 준다. */
export function sensorAgentZipPlugin(): Plugin {
  return {
    name: 'signull-sensor-agent-zip',
    configureServer(server) {
      server.middlewares.use('/' + SENSOR_AGENT_ZIP, (_req, res) => {
        res.setHeader('Content-Type', 'application/zip');
        res.end(sensorAgentZip());
      });
    },
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: SENSOR_AGENT_ZIP, source: sensorAgentZip() });
    },
  };
}
