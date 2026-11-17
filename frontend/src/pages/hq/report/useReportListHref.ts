import { useLocation } from 'react-router-dom';

/** 상세에서 목록으로 돌아갈 때 목록에서 고른 필터·정렬을 되살린다 */
export function useReportListHref() {
  const search = (useLocation().state as { listSearch?: string } | null)?.listSearch;
  return search ? `/hq/reports?${search}` : '/hq/reports';
}
