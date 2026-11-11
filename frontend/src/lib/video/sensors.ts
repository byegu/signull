import type { VideoLayoutResult } from '../../api/layout';
import type { MarkerSensor, SensorNode, SensorPlacement } from '../../api/types';

/**
 * 영상의 센서 받침 시트 → 센서 위치 (스캔 등록과 같이 마커 번호 = 센서 번호).
 * 확정할 때 importScanLayout 의 sensors 로 넘기면 못 찾은 센서는 기본 위치(네 모서리, 5·6번은 좌우 벽 가운데)로 들어간다.
 */
export function videoSensors(result: Pick<VideoLayoutResult, 'sensors'>): MarkerSensor[] {
  return (result.sensors ?? []).map((s) => ({ sensorNodeId: s.id, posXM: s.x, posYM: s.y, heightM: s.h }));
}

export { installNo } from '../../api/service';

/**
 * 결과 평면도에 그릴 센서: 찾은 시트는 등록 센서와 관계없이 모두 그린다. 번호(anchorNo)는 시트 번호.
 * 등록 센서의 sensorNodeId도 설치 번호라 같은 번호면 그 센서 이름으로, 아니면 "S{번호}"로 표시된다
 */
export function foundPlacements(found: MarkerSensor[]): SensorPlacement[] {
  return found.map((f) => ({ ...f, anchorNo: f.sensorNodeId }));
}

/** 찾은 시트마다 연결할 등록 센서. 같은 설치 번호의 센서가 없으면 node가 null(저장 때 "센서 연결 필요") */
export function matchSheets(found: MarkerSensor[], nodes: SensorNode[]): { sheet: MarkerSensor; node: SensorNode | null }[] {
  return found.map((sheet) => ({ sheet, node: nodes.find((n) => n.sensorNodeId === sheet.sensorNodeId) ?? null }));
}
