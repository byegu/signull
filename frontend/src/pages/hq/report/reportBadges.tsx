import type { IncidentKind, IncidentResult } from '../../../api/report';
import { LevelBadge } from '../../../components/ui';

/** 사건 종류 배지. 알림 등급은 공통 LevelBadge, 센서 이상은 주황 */
export function KindBadge({ kind }: { kind: IncidentKind }) {
  return kind === 'sensor' ? <span className="badge kind-sensor">센서</span> : <LevelBadge level={kind} />;
}

const RESULT: Record<IncidentResult, { label: string; cls: string }> = {
  found: { label: '기기 발견', cls: 'badge-red' },
  false_positive: { label: '기기 없음', cls: 'badge-gray' },
  pending: { label: '미처리', cls: 'badge-orange' },
  hold: { label: '판단 보류', cls: 'badge-orange' },
  no_issue: { label: '이상 없음', cls: 'badge-green' },
  unrecovered: { label: '복구 안 됨', cls: 'badge-orange' },
};

export function ResultBadge({ result }: { result: IncidentResult }) {
  const r = RESULT[result];
  return <span className={`badge ${r.cls}`}>{r.label}</span>;
}

export const resultLabel = (result: IncidentResult) => RESULT[result].label;
