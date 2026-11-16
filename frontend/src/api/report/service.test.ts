import { afterEach, expect, it, vi } from 'vitest';
import { serviceReportApi, toIncidents, toReportRow, type ServerReportDetail, type ServerReportRow } from './service';

afterEach(() => vi.unstubAllGlobals());

const summary = { incidentCount: 2, bySeverity: { INFO: 1, SUSPICIOUS: 0, HIGH: 1 }, deviceFoundCount: 0, noDeviceCount: 1, inconclusiveCount: 0, pendingCount: 1, otherResultCount: 0, sensorFaultCount: 1, unrecoveredSensorFaultCount: 1 };
const row: ServerReportRow = { reportId: '501', sessionId: '101', revisionNo: 1, status: 'COMPLETED', generatedAt: '2026-11-10T01:05:00Z', closedAt: '2026-11-10T01:00:00Z', examId: '1', examName: '2027학년도 대학수학능력시험', examDate: '2026-11-19', periodId: '7', periodNo: 1, periodName: '1교시 국어', roomId: '3', roomName: '101호', summary };
const detail: ServerReportDetail = {
  ...row, laterRecordsExist: true,
  conditions: { dataKind: 'SYNTHETIC', startedAt: '2026-11-10T00:00:00Z', endedAt: '2026-11-10T01:00:00Z', layoutVersion: 3, policyVersion: 'control-mvp-v1' },
  events: [
    { eventId: '1', severity: 'HIGH', status: 'OPEN', fieldResult: null, firstObservedAt: '2026-11-10T00:10:00Z' },
    { eventId: '2', severity: 'INFO', status: 'CLOSED', fieldResult: 'NO_DEVICE', firstObservedAt: '2026-11-10T00:20:00Z' },
  ],
  actions: [{ actionId: '9', eventId: '1', actionType: 'HQ_ACK', resultValue: null, note: '확인함', recorderRole: 'HQ', actedAt: '2026-11-10T00:13:00Z' }],
  sensorFaults: [{ faultId: '4', nodeId: '1', faultType: 'HEARTBEAT_LOST', startedAt: '2026-11-10T00:40:00Z', recoveredAt: null }],
};

it('목록 행은 교시 이름에서 과목만 남기고 가장 높은 등급을 고른다', () => {
  expect(toReportRow(row)).toEqual({ reportId: '501', examName: '2027학년도 대학수학능력시험', examDate: '2026-11-19', periodNo: 1, subject: '국어', roomName: '101호', incidentCount: 2, topKind: 'high' });
});

it('사건·조치·센서 장애를 한국 시각 사건 목록으로 옮기고 없는 값은 만들지 않는다', () => {
  const incidents = toIncidents(detail);
  expect(incidents.map((i) => [i.no, i.kind, i.detectedAt, i.result])).toEqual([
    [1, 'high', '09:10:00', 'pending'],
    [2, 'info', '09:20:00', 'false_positive'],
    [3, 'sensor', '09:40:00', 'unrecovered'],
  ]);
  expect(incidents[0].steps).toEqual([{ at: '09:10:00', title: '감지', detail: '' }, { at: '09:13:00', title: '시험장 본부 확인', detail: '시험장 본부' }]);
  expect(incidents[0].memo).toEqual({ at: '09:13:00', text: '확인함' });
  expect(incidents.every((i) => i.candidates.length === 0 && i.signal === null)).toBe(true);
});

it('상세는 보고서와 현재 고사실 배치를 읽어 화면 타입으로 만든다', async () => {
  const urls: string[] = [];
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  vi.stubGlobal('fetch', async (url: string) => {
    urls.push(url);
    const data = url.includes('/rooms/')
      ? { roomId: '3', name: '101호', layoutVersion: 4, layout: { schemaVersion: 1, unit: 'm', origin: 'FRONT_LEFT', width: 8, depth: 10, height: 3, boundary: [], objects: [], seats: [], zones: [] } }
      : url.includes('/sensors')
        ? { items: [{ nodeId: '9', label: 'S1', roomId: '3', status: 'UNKNOWN', heartbeatAt: null, observedAt: null, placement: { x: 1, y: 2 } }, { nodeId: '8', label: 'S2', roomId: '4', status: 'UNKNOWN', heartbeatAt: null, observedAt: null, placement: { x: 3, y: 3 } }], nextCursor: null }
        : detail;
    return new Response(JSON.stringify({ data }));
  });
  const report = await serviceReportApi.getReport('501');
  expect(urls).toEqual(['/api/v1/reports/501', '/api/v1/rooms/3', '/api/v1/sensors?limit=100']);
  expect(report).toMatchObject({ status: 'draft', subject: '국어', startAt: '09:00', endAt: '10:00', laterRecords: true, sensorUptime: [], room: { name: '101호', widthM: 8, depthM: 10 } });
  expect(report.conditions.envSignals).toBe('합성 데이터');
  // 다른 고사실 센서는 빼고, 보고서(v3) 뒤 배치(v4)가 바뀌었다고 알린다
  expect(report.layout.sensors).toEqual([{ sensorNodeId: 1, anchorNo: 1, posXM: 1, posYM: 2, heightM: 1.2 }]);
  expect(report.layoutNote).toContain('v3 → v4');
  expect(report.authorName).toBe('');
});

it('교시 요약은 그 교시의 고사실 보고서를 모으고 없으면 404로 알린다', async () => {
  vi.stubGlobal('sessionStorage', { getItem: () => 'token', setItem: vi.fn(), removeItem: vi.fn() });
  vi.stubGlobal('fetch', async (url: string) => new Response(JSON.stringify({ data: url.includes('/reports?') ? { items: [row, { ...row, reportId: '502', roomName: '102호', periodNo: 2, periodId: '8' }], nextCursor: null } : detail })));
  const summaryView = await serviceReportApi.getPeriodSummary(1);
  expect(summaryView.rooms).toEqual([{ reportId: '501', roomName: '101호', incidents: 2, kinds: '높음 1, 참고 1 · 센서 이상 1', found: 0, falsePositive: 1, pending: 1 }]);
  await expect(serviceReportApi.getPeriodSummary(3)).rejects.toMatchObject({ status: 404 });
});
