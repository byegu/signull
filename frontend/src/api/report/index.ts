import { USE_MOCK } from '..';
import { SERVICE_API, hasServiceToken } from '../service';
import type { ReportApi } from './client';
import { mockReportApi } from './mock';
import { serviceReportApi } from './service';

/** 서버 계정으로 접속했으면 서버 종료 보고서를, 아니면 목업을 읽는다. 로그인 상태가 바뀌므로 호출할 때마다 고른다 */
export const reportsFromServer = () => (SERVICE_API && hasServiceToken()) || !USE_MOCK;
const pick = (): ReportApi => (reportsFromServer() ? serviceReportApi : mockReportApi);

export const reportApi: ReportApi = {
  listReports: () => pick().listReports(),
  getReport: (reportId) => pick().getReport(reportId),
  getPeriodSummary: (periodNo) => pick().getPeriodSummary(periodNo),
};

/** 다시 만들기는 서버 보고서만 된다. 목업이면 undefined */
export const regenerateReport = (): ReportApi['regenerateReport'] => pick().regenerateReport;

export * from './types';
export type { ReportApi } from './client';
