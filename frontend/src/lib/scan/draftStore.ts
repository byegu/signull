import { EMPTY_EDITS, type ScanEdits } from './edits';
import type { ScanResult } from './types';

/**
 * 확인 중인 스캔. 원본(scan)과 수정 기록(edits)을 따로 둔다.
 * 원본 파일은 서버에 올리지 않고 이 브라우저에만 저장한다 (서버 저장은 BE 합의 후).
 */
export interface ScanDraft {
  fileName: string;
  /** ZIP 안에서 꺼낸 파일 경로. room.json 을 바로 올렸으면 null */
  entryName: string | null;
  loadedAt: string;
  scan: ScanResult;
  edits: ScanEdits;
}

const KEY = 'signull.scanDraft.v1';

export function loadDraft(): ScanDraft | null {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const d = JSON.parse(raw) as ScanDraft;
    return { ...d, edits: { ...EMPTY_EDITS, ...d.edits } };
  } catch {
    return null;
  }
}

export function saveDraft(d: ScanDraft | null) {
  try {
    if (d) localStorage.setItem(KEY, JSON.stringify(d));
    else localStorage.removeItem(KEY);
  } catch {
    // 저장 공간이 없거나 막혀 있으면 이번 화면에서만 쓴다
  }
}
