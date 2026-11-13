import type { SensorNode, SensorPlacement } from '../api/types';

/**
 * 평면도·3D 에서 센서를 칠하는 단계 (S15P31B104-206).
 * 빨강은 신호(사건)에만 쓰고, 센서 연결 상태는 파랑·호박색·회청색·흐린 회색으로만 나눈다.
 */
export type SensorTone = 'online' | 'waiting' | 'offline' | 'excluded';

type NodeState = Pick<SensorNode, 'status' | 'excluded'>;

/** 상태를 모르면(센서 목록을 안 넘긴 화면) null — 예전처럼 파란색으로 둔다 */
export function sensorTone(node: NodeState | null | undefined): SensorTone | null {
  if (!node) return null;
  if (node.status === 'online') return 'online';
  if (node.excluded) return 'excluded';
  if (node.status === 'connecting' || node.status === 'delayed') return 'waiting';
  return 'offline';
}

/** 평면도 센서 이름 아래 붙이는 짧은 상태 (연결됨은 붙이지 않는다). 문구는 센서 연결 화면과 같게 */
export function sensorStateText(node: NodeState | null | undefined): string | null {
  const tone = sensorTone(node);
  if (!node || !tone || tone === 'online') return null;
  if (tone === 'excluded') return '제외';
  return node.status === 'connecting' ? '연결 중' : node.status === 'delayed' ? '응답 지연' : '응답 없음';
}

/**
 * 배치한 센서(제외 빼고)가 2개 이상이고 모두 응답 없음이면 그 수. 아니면 null.
 * 이때는 센서마다 "응답 없음"을 붙이지 않고 범례 아래 한 줄로 알린다.
 */
export function silentSensorCount(
  placements: Pick<SensorPlacement, 'sensorNodeId'>[],
  nodes: (NodeState & Pick<SensorNode, 'sensorNodeId'>)[],
): number | null {
  const byId = new Map(nodes.map((n) => [n.sensorNodeId, n]));
  const tones = placements.map((p) => sensorTone(byId.get(p.sensorNodeId))).filter((t) => t !== null && t !== 'excluded');
  return tones.length >= 2 && tones.every((t) => t === 'offline') ? tones.length : null;
}

/** 3D 처럼 CSS 를 못 쓰는 곳의 색. index.css 의 --blue · --sensor-wait · --muted · 흐린 회색과 같다 */
export const SENSOR_TONE_COLOR: Record<SensorTone, string> = {
  online: '#3b6fd8',
  waiting: '#d48a00',
  offline: '#5d6273',
  excluded: '#c3c7cf',
};

/** 범례 항목 (센서 상태 + 신호). 제외는 감독관이 직접 뺀 드문 경우라 범례에 두지 않는다 — 평면도 센서 아래 "제외" 문구로 알 수 있다 */
export const SENSOR_LEGEND: { tone: SensorTone | 'hit'; label: string }[] = [
  { tone: 'online', label: '센서 연결됨' },
  { tone: 'waiting', label: '연결 중·응답 지연' },
  { tone: 'offline', label: '응답 없음' },
  { tone: 'hit', label: '신호 감지' },
];
