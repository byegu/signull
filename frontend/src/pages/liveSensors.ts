import type { ProctorLiveRoom } from '../api/proctorHome';
import { roomSensors } from '../api/service';
import type { SensorNode, SensorPlacement } from '../api/types';
import { usePolling } from '../lib/usePolling';

export type LiveSensors = { nodes: SensorNode[]; placements: SensorPlacement[] };

/** roomId 고사실 센서를 읽는 폴링 loader. roomId 가 없으면 서버에 묻지 않는다 */
export const liveSensorsLoader = (roomId: string | null) => (signal: AbortSignal): Promise<LiveSensors | null> =>
  roomId ? roomSensors(roomId, signal) : Promise.resolve(null);

/**
 * 실시간 탐지 화면의 센서 상태를 사건 목록처럼 5초마다 다시 읽는다 (LR-12).
 * 처음 화면 자료(proctorLiveRoom)는 한 번만 읽어서, 이것이 없으면 센서가 끊겨도 SilentSensorBanner 가 바뀌지 않는다.
 * usePolling 이라 화면을 떠나거나 고사실이 바뀌면 멈추고, 탭이 숨겨져 있으면 쉬었다가 돌아오면 바로 읽는다.
 */
export function useLiveSensors(roomId: string | null) {
  return usePolling(`sensors:${roomId}`, liveSensorsLoader(roomId));
}

/**
 * 다시 읽은 센서 연결 상태·배치를 화면 자료에 덮어쓴다. 아직 못 읽었거나 읽기에 실패해 값이 없으면 처음 자료를 그대로 쓴다.
 * 배치가 없는 고사실(layout null)은 센서 위치도 그리지 않으므로 그대로 둔다.
 */
export function withLiveSensors(room: ProctorLiveRoom, live: LiveSensors | null): ProctorLiveRoom {
  if (!live) return room;
  return { ...room, sensors: live.nodes, layout: room.layout ? { ...room.layout, sensors: live.placements } : null };
}
