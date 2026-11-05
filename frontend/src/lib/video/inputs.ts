/** 영상 등록 입력값 검사와 미리보기 주소 관리 (VideoImportPage) */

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

/**
 * 미리보기용 object URL 묶음. 영상을 바꾸거나 지우면 이전 영상·썸네일 주소를 바로 놓고(revoke),
 * 화면을 떠날 때 남은 것을 모두 놓는다. 영상 주소 하나가 원본 파일(최대 1 GB)을 붙잡고 있다.
 */
export class ObjectUrls {
  private readonly urls = new Set<string>();

  constructor(
    private readonly create: (b: Blob) => string = (b) => URL.createObjectURL(b),
    private readonly revokeUrl: (u: string) => void = (u) => URL.revokeObjectURL(u),
  ) {}

  add(b: Blob): string {
    const u = this.create(b);
    this.urls.add(u);
    return u;
  }

  /** 넘긴 주소만 놓는다 (이 묶음에서 만든 것만). undefined 는 건너뛴다 */
  revoke(...us: (string | undefined)[]) {
    for (const u of us) {
      if (u && this.urls.delete(u)) this.revokeUrl(u);
    }
  }

  revokeAll() {
    this.revoke(...this.urls);
  }

  get size() {
    return this.urls.size;
  }
}
