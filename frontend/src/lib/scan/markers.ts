import type { MarkerFrame, MarkerObservation } from '../../api/layout';
import type { ScanMarker } from './types';
import { listZip, readZipBlob, readZipText, type ZipEntry } from './zip';

/**
 * 스캔 사진(OpenPlan3D Full Dataset)에서 센서 받침 시트 마커 찾기.
 * 사진을 고르게 골라 분석 서버(ai/layout-api, POST /markers)로 나눠 보내고, 돌아온 검출을 마커별 중앙값으로 모은다.
 * 사진의 카메라 자세는 room.json 과 같은 좌표계라 결과는 스캔 물체와 같은 좌표다.
 */

/**
 * 보낼 사진 최대 수. test_3(1,414장)에서 4장에 1장(353장)이면 센서마다 사용 검출 5~6건, 실험값과 0.5 cm 이내.
 * 8장에 1장이면 2~4건으로 줄어 여유가 없다
 */
export const MAX_FRAMES = 360;
/** 한 번에 보낼 사진 수 (HEIC 한 장 약 0.3 MB) */
export const BATCH = 20;
/** 품질 필터 (marker_check 실험 기준): 재투영 오차, 마커 한 변 픽셀, 정면에서 벗어난 각도 */
const MAX_REPROJ_PX = 2;
const MIN_SIDE_PX = 40;
const MAX_VIEW_DEG = 60;
/** 필터를 통과한 검출이 이보다 적으면 전체 검출로 중앙값을 낸다 */
const MIN_GOOD = 3;

export interface ScanFrame {
  index: number;
  image: ZipEntry;
  meta: ZipEntry;
}

interface ManifestFrame {
  index?: number;
  imageFile?: string;
  metadataFile?: string;
}

/** manifest.json 의 사진 목록. 사진이 없는 ZIP(room.json 만)이면 빈 배열 */
export async function listScanFrames(blob: Blob): Promise<ScanFrame[]> {
  const entries = await listZip(blob);
  const byName = new Map(entries.map((e) => [e.name, e]));
  const manifest = entries.find((e) => e.name.split('/').pop() === 'manifest.json');
  if (!manifest) return [];
  let frames: ManifestFrame[] = [];
  try {
    frames = (JSON.parse(await readZipText(blob, manifest)) as { frames?: ManifestFrame[] }).frames ?? [];
  } catch {
    return [];
  }
  return frames.flatMap((f, i) => {
    const image = byName.get(f.imageFile ?? '');
    const meta = byName.get(f.metadataFile ?? '');
    return image && meta ? [{ index: f.index ?? i, image, meta }] : [];
  });
}

/** 전체에서 고르게 n 장 */
export function pickEvenly<T>(items: T[], n: number): T[] {
  if (items.length <= n) return items;
  return Array.from({ length: n }, (_, k) => items[Math.floor(((k + 0.5) * items.length) / n)]);
}

interface FrameMeta {
  trackingQuality?: string;
  intrinsics?: number[];
  cameraPoseARFrame?: number[];
  cameraMetadata?: { intrinsicsImageWidthPixels?: number; intrinsicsImageHeightPixels?: number };
}

/** 프레임 메타를 읽어 보낼 사진으로. 추적이 불안정했거나 카메라 정보가 없으면 null */
export async function readMarkerFrame(blob: Blob, f: ScanFrame): Promise<MarkerFrame | null> {
  let m: FrameMeta;
  try {
    m = JSON.parse(await readZipText(blob, f.meta)) as FrameMeta;
  } catch {
    return null;
  }
  if (m.trackingQuality !== 'normal' || m.intrinsics?.length !== 9 || m.cameraPoseARFrame?.length !== 16) return null;
  const w = m.cameraMetadata?.intrinsicsImageWidthPixels;
  const h = m.cameraMetadata?.intrinsicsImageHeightPixels;
  return {
    index: f.index,
    image: await readZipBlob(blob, f.image),
    intrinsics: m.intrinsics,
    intrinsicsSize: w && h ? [w, h] : null,
    pose: m.cameraPoseARFrame,
  };
}

const median = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  const mid = s.length >> 1;
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
};

/** 검출을 마커별로 모아 품질 필터 → 좌표축별 중앙값 */
export function aggregateMarkers(obs: MarkerObservation[]): ScanMarker[] {
  const ids = [...new Set(obs.map((o) => o.id))].sort((a, b) => a - b);
  return ids.map((id) => {
    const all = obs.filter((o) => o.id === id);
    const good = all.filter((o) => o.reproj_px < MAX_REPROJ_PX && o.side_px > MIN_SIDE_PX && o.view_deg < MAX_VIEW_DEG);
    const use = good.length >= MIN_GOOD ? good : all;
    const [x, y, z] = [0, 1, 2].map((k) => median(use.map((o) => o.sensor[k])));
    const spread = median(use.map((o) => Math.hypot(o.sensor[0] - x, o.sensor[1] - y, o.sensor[2] - z)));
    const r = (v: number) => Math.round(v * 1e4) / 1e4;
    return { id, x: r(x), y: r(y), z: r(z), used: use.length, detections: all.length, spreadCm: Math.round(spread * 1000) / 10 };
  });
}

export interface FindMarkersOptions {
  /** 사진 묶음 하나를 서버로 보내 검출을 받는다 (api/layout 의 detectMarkers) */
  detect: (frames: MarkerFrame[], signal?: AbortSignal) => Promise<{ observations: MarkerObservation[] }>;
  signal?: AbortSignal;
  /** 보낸 사진 수 / 고른 사진 수 */
  onProgress?: (done: number, total: number) => void;
  maxFrames?: number;
}

/** 스캔 ZIP 에서 마커 찾기. 사진이 없는 ZIP 이면 null */
export async function findMarkers(blob: Blob, opts: FindMarkersOptions): Promise<ScanMarker[] | null> {
  const frames = pickEvenly(await listScanFrames(blob), opts.maxFrames ?? MAX_FRAMES);
  if (frames.length === 0) return null;
  const obs: MarkerObservation[] = [];
  opts.onProgress?.(0, frames.length);
  for (let i = 0; i < frames.length; i += BATCH) {
    opts.signal?.throwIfAborted();
    const batch = (await Promise.all(frames.slice(i, i + BATCH).map((f) => readMarkerFrame(blob, f)))).filter((f) => f !== null);
    if (batch.length) obs.push(...(await opts.detect(batch, opts.signal)).observations);
    opts.onProgress?.(Math.min(i + BATCH, frames.length), frames.length);
  }
  return aggregateMarkers(obs);
}
