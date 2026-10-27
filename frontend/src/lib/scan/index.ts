import { isRoomPlanJson, parseRoomPlan } from './roomplan';
import { scanToTwin, type ToTwinOptions, type TwinDraft } from './toTwin';
import { ScanParseError, type ScanResult } from './types';

export * from './types';
export * from './toTwin';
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

/** JSON 텍스트 → 트윈 초안. 업로드 화면에서 쓴다 */
export function scanTextToTwin(text: string, options?: ToTwinOptions): TwinDraft {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new ScanParseError('JSON 파일이 아니거나 내용이 깨졌어요');
  }
  return scanToTwin(parseScan(raw), options);
}
