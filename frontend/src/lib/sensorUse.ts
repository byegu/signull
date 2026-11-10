import type { RoomLayout, SensorNode, SensorPlacement } from '../api/types';
import { defaultSensorPlacements } from './grid';

/**
 * 위치 추정에 필요한 최소 센서 수. 평면 위치를 거리로 풀려면 센서 3개가 있어야 한다.
 * 최종 기준은 정책 결정(S15P31B104-107)을 따른다.
 */
export const MIN_USED_SENSORS = 3;

/**
 * 이 고사실에서 쓰는 센서. 배치(layout.sensors)에 등록한 센서만 쓴다.
 * 배치가 없거나 배치에 센서가 하나도 없으면(실서버 초안) 모든 센서를 쓴다.
 */
export function usedSensors<T extends Pick<SensorNode, 'sensorNodeId'>>(nodes: T[], layout: Pick<RoomLayout, 'sensors'> | null | undefined): T[] {
  if (!layout || layout.sensors.length === 0) return nodes;
  const ids = new Set(layout.sensors.map((s) => s.sensorNodeId));
  return nodes.filter((n) => ids.has(n.sensorNodeId));
}

/** 센서를 하나 더 뺄 수 있는지 (최소 센서 수를 남긴다) */
export const canRemoveSensor = (placed: SensorPlacement[]) => placed.length > MIN_USED_SENSORS;

/** 배치에 없는 센서 (센서·구역 지정에서 다시 추가할 수 있는 센서) */
export function unplacedSensors<T extends Pick<SensorNode, 'sensorNodeId'>>(nodes: T[], placed: SensorPlacement[]): T[] {
  const ids = new Set(placed.map((s) => s.sensorNodeId));
  return nodes.filter((n) => !ids.has(n.sensorNodeId));
}

/**
 * 뺀 센서를 다시 넣는다. 그 센서의 기본 위치(전체 센서 순서 기준 모서리·벽 가운데)에 둔다.
 * 이미 있거나 기본 위치가 없는 센서면 그대로 돌려준다.
 */
export function addSensorPlacement(placed: SensorPlacement[], id: number, allNodeIds: number[], widthM: number, depthM: number): SensorPlacement[] {
  if (placed.some((s) => s.sensorNodeId === id)) return placed;
  const def = defaultSensorPlacements(widthM, depthM, allNodeIds).find((s) => s.sensorNodeId === id);
  if (!def) return placed;
  return [...placed, def].sort((a, b) => a.anchorNo - b.anchorNo);
}

/** 센서를 뺀다. 최소 센서 수 밑으로는 빼지 않는다 */
export function removeSensorPlacement(placed: SensorPlacement[], id: number): SensorPlacement[] {
  if (!canRemoveSensor(placed)) return placed;
  return placed.filter((s) => s.sensorNodeId !== id);
}
