import { afterEach, expect, it, vi } from 'vitest';
import { detailExtras, rowExtras, serviceReportApi, type ServerReportDetail, type ServerReportRow } from './service';

afterEach(() => vi.unstubAllGlobals());

const summary = { incidentCount: 3, bySeverity: { INFO: 1, SUSPICIOUS: 1, HIGH: 1 }, deviceFoundCount: 1, noDeviceCount: 0, inconclusiveCount: 0, pendingCount: 2, otherResultCount: 0, sensorFaultCount: 2, unrecoveredSensorFaultCount: 1 };
const row: ServerReportRow = { reportId: '501', sessionId: '101', revisionNo: 2, status: 'COMPLETED', generatedAt: '2026-11-19T01:05:00Z', closedAt: '2026-11-19T01:00:00Z', examId: '1', examName: '2027학년도 대학수학능력시험', examDate: '2026-11-19', periodId: '7', periodNo: 1, periodName: '1교시 국어', roomId: '3', roomName: '101호', summary };
const detail = {
  ...row, laterRecordsExist: true,
  conditions: { dataKind: 'LIVE', startedAt: null, endedAt: null, layoutVersion: 3, policyVersion: 'v1', limitations: ['관측이 없다는 것은 기기가 없다는 뜻이 아닙니다.'] },
  events: [], actions: [], sensorFaults: [],
} satisfies ServerReportDetail & { conditions: { limitations: string[] } };

it('목록 행에 미처리·센서 이상 수를 싣는다', () => {
  expect(rowExtras(row)).toEqual({ pendingCount: 2, sensorFaultCount: 2 });
});

it('상세에 개정판(한국 시각)·한계 문구·센서 이상 수를 싣는다', () => {
  expect(detailExtras(detail)).toEqual({
    revision: { sessionId: '101', revisionNo: 2, generatedAt: '11.19 10:05' },
    limitations: ['관측이 없다는 것은 기기가 없다는 뜻이 아닙니다.'],
    sensorFaults: { total: 2, unrecovered: 1 },
    notRealData: undefined,
  });
  expect(detailExtras({ ...detail, conditions: { ...detail.conditions, limitations: undefined } }).limitations).toEqual([]);
});

it('실측이 아닌 리포트는 데이터 종류를 경고용으로 싣는다', () => {
  expect(detailExtras({ ...detail, conditions: { ...detail.conditions, dataKind: 'SYNTHETIC' } }).notRealData).toBe('합성 데이터');
  expect(detailExtras({ ...detail, conditions: { ...detail.conditions, dataKind: 'REPLAY' } }).notRealData).toBe('재생');
  expect(detailExtras({ ...detail, conditions: { ...detail.conditions, dataKind: null } }).notRealData).toBeUndefined();
});

it('다시 만들기는 교시 세션에 POST 하고 새 리포트 ID를 돌려준다', async () => {
  const calls: [string, string | undefined][] = [];
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    calls.push([url, init?.method]);
    return new Response(JSON.stringify({ data: { reportId: '502', sessionId: '101', revisionNo: 3, status: 'COMPLETED', created: true } }), { status: 202 });
  });
  await expect(serviceReportApi.regenerateReport!('101')).resolves.toMatchObject({ reportId: '502', created: true });
  expect(calls).toEqual([['/api/v1/sessions/101/reports', 'POST']]);
});
