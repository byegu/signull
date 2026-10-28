import { USE_MOCK } from '..';
import type { ReportApi } from './client';
import { httpReportApi } from './http';
import { mockReportApi } from './mock';

export const reportApi: ReportApi = USE_MOCK ? mockReportApi : httpReportApi;

export * from './types';
export type { ReportApi } from './client';
