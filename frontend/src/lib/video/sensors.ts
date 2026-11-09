import type { VideoLayoutResult } from '../../api/layout';
import type { MarkerSensor, SensorNode, SensorPlacement } from '../../api/types';

/**
 * 영상의 센서 받침 시트 → 센서 위치 (스캔 등록과 같이 마커 번호 = 센서 번호).
 * 확정할 때 importScanLayout 의 sensors 로 넘기면 못 찾은 센서는 기본 위치(네 모서리, 5·6번은 좌우 벽 가운데)로 들어간다.
 */
export function videoSensors(result: Pick<VideoLayoutResult, 'sensors'>): MarkerSensor[] {
  return (result.sensors ?? []).map((s) => ({ sensorNodeId: s.id, posXM: s.x, posYM: s.y, heightM: s.h }));
}

/** 결과 평면도에 그릴 센서: 찾은 센서만. 번호(anchorNo)는 센서 목록 순서, 목록에 없는 마커는 뺀다 */
export function foundPlacements(found: MarkerSensor[], nodes: SensorNode[]): SensorPlacement[] {
  return nodes.flatMap((n, i) => {
    const f = found.find((s) => s.sensorNodeId === n.sensorNodeId);
    return f ? [{ ...f, anchorNo: i + 1 }] : [];
  });
}
