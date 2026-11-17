import type { PeriodSummary, ReportDetail, ReportRow } from './types';

/**
 * 리포트 화면은 이 인터페이스로만 서버와 이야기한다 (api/client.ts 와 같은 방식).
 * 본부 대시보드·실시간 탐지 API 와 파일을 나눠서, C 화면 작업과 겹치지 않게 했다.
 */
export interface ReportApi {
  listReports(): Promise<ReportRow[]>;
  getReport(reportId: string): Promise<ReportDetail>;
  /** 교시가 끝났을 때의 요약 (D-01) */
  getPeriodSummary(periodNo: number): Promise<PeriodSummary>;
  /** 최신 기록으로 리포트를 다시 만든다. 기록이 같으면 created:false 로 기존 판을 돌려준다. 목업은 없음 */
  regenerateReport?(sessionId: string): Promise<{ reportId: string; created: boolean }>;
}
