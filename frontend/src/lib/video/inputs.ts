/** 영상 등록 입력값 검사 (VideoImportPage) */

/** 교실 가로·세로 입력 범위 (m). 저장 단계(importScanLayout)·분석 서버(parse_meta)와 같다 */
export const ROOM_MIN_M = 3;
export const ROOM_MAX_M = 30;

/**
 * 교실 가로·세로 검사. 비우면(null) 영상으로 추정하므로 통과.
 * 범위를 넘으면 서버 평면도 그림(교실 × 60px)이 폭증하고, 저장 단계에서도 거절된다.
 */
export function roomSizeError(w: number | null, d: number | null): string | null {
  if (w === null && d === null) return null;
  if (w === null || d === null) return '가로·세로는 둘 다 넣거나 둘 다 비워 주세요';
  const ok = (v: number) => v >= ROOM_MIN_M && v <= ROOM_MAX_M;
  return ok(w) && ok(d) ? null : `가로·세로는 ${ROOM_MIN_M}~${ROOM_MAX_M} m 로 넣어 주세요`;
}
