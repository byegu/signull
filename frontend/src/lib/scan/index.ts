import { expandAutoSeats } from './autoSeats';
import { applyEdits, type ScanEdits } from './edits';
import { isRoomPlanJson, parseRoomPlan } from './roomplan';
import { scanToTwin, type ToTwinOptions, type TwinDraft } from './toTwin';
import { ScanParseError, type ScanResult } from './types';
import { isZip, roomJsonCandidates } from './zip';

export * from './types';
export * from './toTwin';
export * from './edits';
export { chairForward, deskStats, expandAutoSeats, type DeskStats } from './autoSeats';
export { isRoomPlanJson, parseRoomPlan };

/**
 * 스캐너 어댑터 목록. 다른 LiDAR 스캐너를 붙일 때는 어댑터를 여기 추가한다.
 * detect 는 파일 이름이 아니라 내용으로 판별한다.
 */
const ADAPTERS: { name: string; detect: (raw: unknown) => boolean; parse: (raw: unknown) => ScanResult }[] = [
  { name: 'RoomPlan', detect: isRoomPlanJson, parse: parseRoomPlan },
];

export function parseScan(raw: unknown): ScanResult {
  const adapter = ADAPTERS.find((a) => a.detect(raw));
  if (!adapter) {
    throw new ScanParseError(`지원하는 스캔 파일이 아니에요. 지원 형식: ${ADAPTERS.map((a) => a.name).join(', ')} (room.json)`);
  }
  return adapter.parse(raw);
}

function parseJsonText(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    throw new ScanParseError('JSON 파일이 아니거나 내용이 깨졌어요');
  }
}

/** JSON 텍스트 → 트윈 초안 */
export function scanTextToTwin(text: string, options?: ToTwinOptions): TwinDraft {
  return scanToTwin(parseScan(parseJsonText(text)), options);
}

/**
 * 업로드한 파일 → 공통 스캔 결과.
 * ZIP 이면 브라우저에서 room.json 만 꺼내고, 아니면 JSON 으로 읽는다. 파일 이름은 보지 않는다.
 */
export async function loadScanFile(file: Blob): Promise<{ scan: ScanResult; entryName: string | null }> {
  if (await isZip(file)) {
    for await (const c of roomJsonCandidates(file)) {
      let raw: unknown;
      try {
        raw = JSON.parse(c.text);
      } catch {
        continue;
      }
      if (ADAPTERS.some((a) => a.detect(raw))) return { scan: parseScan(raw), entryName: c.name };
    }
    throw new ScanParseError('ZIP 안에서 스캔 결과(room.json)를 찾지 못했어요. OpenPlan3D에서 Full Dataset으로 내보냈는지 확인해 주세요');
  }
  return { scan: parseScan(parseJsonText(await file.text())), entryName: null };
}

/**
 * 원본 스캔 + 수정 기록 → 트윈 초안.
 * 자동 나누기·책상 만들기를 먼저 하고 수정 기록을 얹는다. 그래야 자동으로 만든 조각도 지우거나 역할을 바꿀 수 있다.
 * 자동 나누기를 끈 테이블과 직접 나누기한 테이블은 자동으로 나누지 않는다.
 */
export function buildTwin(scan: ScanResult, edits: ScanEdits): TwinDraft {
  const expanded = edits.seatBasis === 'auto' ? expandAutoSeats(scan, { skip: [...edits.noAutoSplit, ...Object.keys(edits.splits)] }) : scan;
  const applied = applyEdits(expanded, edits);
  return scanToTwin(applied.scan, { front: edits.front, seatBasis: edits.seatBasis, roles: applied.roles, autoSeats: false });
}
