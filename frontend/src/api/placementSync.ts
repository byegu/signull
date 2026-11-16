import { db, save } from './mock/db';
import { displayNumbers, sensorStatus, serviceRequest, type Room04 } from './service';
import type { SensorNode, SensorPlacement, Zone } from './types';

/**
 * 센서·구역 지정(03)에서 고친 센서를 서버 고사실 센서에 저장하고, 센서 연결(04)이 같은 센서만 보게 한다 (S15P31B104-199).
 * - 남은 센서: 설치 위치·높이를 PUT /sensors/{id}/placement (enabled: true)
 * - 지운 센서: 같은 API 로 enabled: false. 센서 연결 화면의 목록·연결 조건에서 빠진다
 * 구역은 고사실 배치(PUT /rooms/{id}/layout)에 저장한다 (service.ts saveRoomZones).
 * service.ts 의 listRoomSensors 와 같은 목록을 읽고, 화면 번호(sensorNodeId)도 같은 displayNumbers 로 매긴다.
 */

interface RawSensor {
  nodeId: string;
  nodeUid?: string;
  label: string;
  status: string;
  roomId: string | null;
  observedAt: string | null;
  placement: { x?: number; y?: number; z?: number; enabled?: boolean } | null;
}

async function listRaw(roomId: string, signal?: AbortSignal): Promise<RawSensor[]> {
  const items: RawSensor[] = [];
  let cursor: string | null = null;
  do {
    const query: string = `/sensors?roomId=${encodeURIComponent(roomId)}&limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`;
    const page: { items: RawSensor[]; nextCursor: string | null } = await serviceRequest('GET', query, undefined, signal);
    items.push(...page.items);
    cursor = page.nextCursor;
  } while (cursor);
  return items;
}

/** 센서 목록 + 화면 번호. roomSensors 와 같은 번호 매기기 */
async function numbered(roomId: string, signal?: AbortSignal) {
  const items = await listRaw(roomId, signal);
  const ids = displayNumbers(items.map((s) => s.label));
  return items.map((s, i) => ({ raw: s, id: ids[i].id }));
}

const clamp = (v: number, min: number, max: number) => Math.min(Math.max(v, min), max);
const r3 = (v: number) => Math.round(v * 1000) / 1000;

/** 서버가 경계 위 점을 거절할 수 있어 벽·천장에서 1 cm 안쪽으로 둔다 (saveSensorPlacements 와 같다) */
const inside = (v: number, max: number) => r3(clamp(v, 0.01, max - 0.01));

/**
 * 센서·구역 지정에서 저장한 센서를 서버에 맞춘다. 바뀐 센서만 보낸다.
 * 화면에 남은 센서는 위치·높이와 함께 사용, 화면에서 지운 센서는 사용 안 함으로 둔다
 */
export async function saveRoomSensorPlacements(roomId: string, room: Pick<Room04, 'width' | 'depth' | 'height'>, sensors: SensorPlacement[], signal?: AbortSignal) {
  const list = await numbered(roomId, signal);
  for (const { raw, id } of list) {
    const p = sensors.find((s) => s.sensorNodeId === id);
    const old = raw.placement;
    let placement: { x: number; y: number; z: number; enabled: boolean; reason?: string };
    if (p) {
      placement = { x: inside(p.posXM, room.width), y: inside(p.posYM, room.depth), z: inside(p.heightM, room.height), enabled: true };
      if (old?.enabled !== false && old?.x === placement.x && old?.y === placement.y && old?.z === placement.z) continue;
    } else {
      if (old?.enabled === false) continue;
      // 좌표가 없던 센서는 방 가운데에 둔 채로 뺀다 (화면에는 안 그려진다)
      placement = {
        x: inside(old?.x ?? room.width / 2, room.width),
        y: inside(old?.y ?? room.depth / 2, room.depth),
        z: inside(old?.z ?? room.height / 2, room.height),
        enabled: false,
        reason: '센서·구역 지정에서 뺌',
      };
    }
    signal?.throwIfAborted();
    await serviceRequest('PUT', `/sensors/${encodeURIComponent(raw.nodeId)}/placement`, { roomId, label: raw.label, placement }, signal);
  }
}

/**
 * 서버 센서를 쓰는 감독관의 저장을 목업 세션에도 남긴다. 센서·구역 화면이 고사실 평면을 목업 세션에서 읽기 때문이다.
 * 목업 savePlacement 는 목업 센서(S1~S6)만 받아 서버 센서 번호(101 등)를 거절하므로 여기서 직접 쓴다
 */
export function mirrorPlacementToMock(sensors: SensorPlacement[], zones: Zone[]) {
  const d = db();
  if (!d.layout) return;
  d.layout = { ...d.layout, sensors, zones, versionNo: d.layout.versionNo + 1 };
  d.placementSaved = true;
  save();
}

/**
 * 센서 연결(04)이 읽는 고사실 센서. 센서·구역 지정에서 뺀(사용 안 함) 센서는 목록과 연결 조건에서 뺀다.
 * pollRoomSensors 와 같은 간격·화면 번호로 읽는다
 */
export function pollUsedRoomSensors(roomId: string, onChange: (nodes: SensorNode[]) => void, onError: (err: unknown) => void, intervalMs = 1000): () => void {
  const abort = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = async () => {
    try {
      const list = await numbered(roomId, abort.signal);
      onChange(
        list
          .filter(({ raw }) => raw.placement?.enabled !== false)
          .map(({ raw, id }) => ({
            sensorNodeId: id,
            name: raw.label,
            positionHint: '',
            macSuffix: '',
            status: sensorStatus(raw.status),
            lastRssi: null,
            lastSeenAt: raw.observedAt,
            serverNodeId: raw.nodeId,
            nodeUid: raw.nodeUid,
          })),
      );
    } catch (err) {
      if (abort.signal.aborted) return;
      onError(err);
    }
    if (!abort.signal.aborted) timer = setTimeout(tick, intervalMs);
  };
  void tick();
  return () => {
    abort.abort();
    clearTimeout(timer);
  };
}
