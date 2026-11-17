// S15P31B104-219 리포트 목록·상세 화면의 작은 동작 규칙. 컴포넌트 파일은 컴포넌트만 내보내야 해서(빠른 새로고침) 따로 둔다
import type { ReportIncident } from '../../../api/report';

/** 행 안의 링크·버튼·입력을 누른 것이면 행 전체 열기를 하지 않는다(그 요소의 동작만 한다) */
export const ROW_OWN_CONTROLS = 'a, button, input, select, textarea, label';

export function opensReportRow(target: EventTarget | null) {
  const el = target as { closest?: (selector: string) => unknown } | null;
  return !el?.closest?.(ROW_OWN_CONTROLS);
}

/** 고른 사건. 고른 것이 없거나 목록에 없으면(다시 불러온 뒤 등) 첫 사건 */
export function pickIncident(incidents: ReportIncident[], selectedId: string | null) {
  return incidents.find((i) => i.incidentId === selectedId) ?? incidents[0] ?? null;
}
