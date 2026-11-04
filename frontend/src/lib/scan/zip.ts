import { ScanParseError } from './types';

/**
 * 브라우저에서 ZIP 목차(central directory)만 읽고 필요한 파일 하나만 꺼낸다.
 * File.slice 로 필요한 부분만 읽어서 300MB 넘는 ZIP 도 통째로 메모리에 올리지 않는다.
 * 압축 안 함(stored)과 deflate 를 지원한다. ZIP64 는 지원하지 않는다.
 */

export interface ZipEntry {
  name: string;
  method: number;
  compressedSize: number;
  size: number;
  localHeaderOffset: number;
}

const EOCD_SIG = 0x06054b50;
const CEN_SIG = 0x02014b50;
const LOC_SIG = 0x04034b50;

async function bytes(blob: Blob, start: number, end: number): Promise<DataView> {
  return new DataView(await blob.slice(start, end).arrayBuffer());
}

export async function isZip(blob: Blob): Promise<boolean> {
  if (blob.size < 4) return false;
  return (await bytes(blob, 0, 4)).getUint32(0, true) === LOC_SIG;
}

export async function listZip(blob: Blob): Promise<ZipEntry[]> {
  // 끝 부분에서 End of Central Directory 를 찾는다 (뒤에 주석이 최대 64KB 붙을 수 있다)
  const tailStart = Math.max(0, blob.size - 22 - 0xffff);
  const tail = await bytes(blob, tailStart, blob.size);
  let eocd = -1;
  for (let i = tail.byteLength - 22; i >= 0; i--) {
    if (tail.getUint32(i, true) === EOCD_SIG) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new ScanParseError('ZIP 파일이 손상됐어요. 다시 내보내 주세요');
  const count = tail.getUint16(eocd + 10, true);
  const cdSize = tail.getUint32(eocd + 12, true);
  const cdOffset = tail.getUint32(eocd + 16, true);
  if (count === 0xffff || cdOffset === 0xffffffff) throw new ScanParseError('4GB 넘는 ZIP은 지원하지 않아요. room.json만 따로 올려 주세요');

  const cd = await bytes(blob, cdOffset, cdOffset + cdSize);
  const decoder = new TextDecoder();
  const entries: ZipEntry[] = [];
  let p = 0;
  for (let i = 0; i < count; i++) {
    if (cd.getUint32(p, true) !== CEN_SIG) throw new ScanParseError('ZIP 목차를 읽지 못했어요. 다시 내보내 주세요');
    const nameLen = cd.getUint16(p + 28, true);
    const extraLen = cd.getUint16(p + 30, true);
    const commentLen = cd.getUint16(p + 32, true);
    entries.push({
      method: cd.getUint16(p + 10, true),
      compressedSize: cd.getUint32(p + 20, true),
      size: cd.getUint32(p + 24, true),
      localHeaderOffset: cd.getUint32(p + 42, true),
      name: decoder.decode(new Uint8Array(cd.buffer, cd.byteOffset + p + 46, nameLen)),
    });
    p += 46 + nameLen + extraLen + commentLen;
  }
  return entries;
}

/** ZIP 안 파일 하나를 Blob 으로. 압축 안 한 파일은 복사 없이 원본을 잘라 쓴다 */
export async function readZipBlob(blob: Blob, entry: ZipEntry): Promise<Blob> {
  const loc = await bytes(blob, entry.localHeaderOffset, entry.localHeaderOffset + 30);
  if (loc.getUint32(0, true) !== LOC_SIG) throw new ScanParseError('ZIP 파일이 손상됐어요. 다시 내보내 주세요');
  const start = entry.localHeaderOffset + 30 + loc.getUint16(26, true) + loc.getUint16(28, true);
  const data = blob.slice(start, start + entry.compressedSize);
  if (entry.method === 0) return data;
  if (entry.method === 8) return new Response(data.stream().pipeThrough(new DecompressionStream('deflate-raw'))).blob();
  throw new ScanParseError(`지원하지 않는 압축 방식이에요 (${entry.method}). room.json만 따로 올려 주세요`);
}

export async function readZipText(blob: Blob, entry: ZipEntry): Promise<string> {
  return (await readZipBlob(blob, entry)).text();
}

/** OpenPlan3D Full Dataset: manifest.json 의 role 로 room.json 위치를 찾는다 */
const ROOM_JSON_ROLE = 'original-geometry-json';
/** room.json 후보로 열어볼 JSON 최대 개수 (manifest 가 없을 때) */
const MAX_CANDIDATES = 4;

/**
 * 스캔 ZIP 에서 room.json 후보 텍스트를 순서대로 돌려준다.
 * manifest 가 가리키는 파일을 먼저, 없으면 큰 JSON 부터 몇 개만.
 */
export async function* roomJsonCandidates(blob: Blob): AsyncGenerator<{ name: string; text: string }> {
  const entries = await listZip(blob);
  const byName = new Map(entries.map((e) => [e.name, e]));
  const tried = new Set<string>();

  const manifest = entries.find((e) => e.name.split('/').pop() === 'manifest.json');
  if (manifest) {
    try {
      const m = JSON.parse(await readZipText(blob, manifest)) as { files?: { archivePath?: string; role?: string }[] };
      const path = m.files?.find((f) => f.role === ROOM_JSON_ROLE)?.archivePath;
      const entry = path ? byName.get(path) : undefined;
      if (entry) {
        tried.add(entry.name);
        yield { name: entry.name, text: await readZipText(blob, entry) };
      }
    } catch {
      // manifest 를 못 읽으면 아래 후보 탐색으로 넘어간다
    }
  }

  const jsons = entries
    .filter((e) => e.name.toLowerCase().endsWith('.json') && !tried.has(e.name) && e !== manifest)
    .sort((a, b) => b.size - a.size)
    .slice(0, MAX_CANDIDATES);
  for (const e of jsons) yield { name: e.name, text: await readZipText(blob, e) };
}
