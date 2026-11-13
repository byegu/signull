import type { SensorNode } from '../api/types';

/**
 * 평면도·3D 에서 센서를 칠하는 단계 (S15P31B104-206).
 * 빨강은 신호(사건)에만 쓰고, 센서 연결 상태는 파랑·주황·회색으로만 나눈다.
 */
export type SensorTone = 'online' | 'waiting' | 'offline' | 'excluded';

/** 상태를 모르면(센서 목록을 안 넘긴 화면) null — 예전처럼 파란색으로 둔다 */
export function sensorTone(node: Pick<SensorNode, 'status' | 'excluded'> | null | undefined): SensorTone | null {
  if (!node) return null;
  if (node.status === 'online') return 'online';
  if (node.excluded) return 'excluded';
  if (node.status === 'connecting' || node.status === 'delayed') return 'waiting';
  return 'offline';
}

/** 평면도 센서 이름 옆에 붙이는 짧은 상태 (연결됨은 붙이지 않는다). 문구는 센서 연결 화면과 같게 */
export function sensorStateText(node: Pick<SensorNode, 'status' | 'excluded'> | null | undefined): string | null {
  const tone = sensorTone(node);
  if (!node || !tone || tone === 'online') return null;
  if (tone === 'excluded') return '제외';
  return node.status === 'connecting' ? '연결 중' : node.status === 'delayed' ? '응답 지연' : '응답 없음';
}

/** 3D 처럼 CSS 를 못 쓰는 곳의 색. index.css 의 --blue · --sensor-wait · --soft 와 같다 */
export const SENSOR_TONE_COLOR: Record<SensorTone, string> = {
  online: '#3b6fd8',
  waiting: '#d48a00',
  offline: '#9a9ea8',
  excluded: '#9a9ea8',
};

/** 범례 항목 (센서 상태 + 신호) */
export const SENSOR_LEGEND: { tone: SensorTone | 'hit'; label: string }[] = [
  { tone: 'online', label: '센서 연결됨' },
  { tone: 'waiting', label: '연결 중·응답 지연' },
  { tone: 'offline', label: '응답 없음·제외' },
  { tone: 'hit', label: '신호 감지' },
];
