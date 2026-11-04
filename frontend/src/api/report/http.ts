import { request } from '../http';
import type { ReportApi } from './client';

/** 실제 백엔드용. 경로는 BE 와 합의 전 초안이다 */
export const httpReportApi: ReportApi = {
  listReports: () => request('GET', '/hq/reports'),
  getReport: (reportId) => request('GET', `/hq/reports/${encodeURIComponent(reportId)}`),
  getPeriodSummary: (periodNo) => request('GET', `/hq/periods/${periodNo}/summary`),
};
