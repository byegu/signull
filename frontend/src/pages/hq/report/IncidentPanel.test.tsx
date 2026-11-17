import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { room103 } from '../../../api/mock/room103';
import type { ReportDetail, ReportIncident } from '../../../api/report';
import { IncidentPanel } from './ReportDetailPage';

const room = room103();
const seatLabel = room.layout.seats[0].label;

const incident = (over: Partial<ReportIncident> = {}): ReportIncident => ({
  incidentId: 'e1', no: 1, kind: 'high', detectedAt: '11:40:19', title: '높은 의심 신호', result: 'pending',
  candidates: [], signal: null, steps: [{ at: '11:40:19', title: '감지', detail: '시스템' }], memo: null,
  ...over,
});

const report: ReportDetail = {
  reportId: 'r1', status: 'draft', examName: '시험', examDate: '2026-11-16', periodNo: 1, subject: '국어', startAt: '10:30', endAt: '11:40',
  room: { examRoomId: 1, name: '103호', building: '', widthM: room.widthM, depthM: room.depthM },
  layout: room.layout, proctorName: '', authorName: '', incidents: [],
  conditions: { proctor: '', baseline: '', envSignals: '', collection: '' }, sensorUptime: [],
};

const render = (i: ReportIncident) => renderToStaticMarkup(<IncidentPanel report={report} incident={i} />);

describe('리포트 상세 사건 칸 (S15P31B104-219)', () => {
  it('후보 좌석이 없으면 빈 평면도와 "없어요" 칸을 그리지 않는다', () => {
    const html = render(incident());
    expect(html).not.toContain('<figure');
    expect(html).not.toContain('후보 좌석');
    expect(html).toContain('처리 기록');
  });

  it('후보 좌석이 있으면 평면도와 후보 막대를 함께 그린다', () => {
    const html = render(incident({ candidates: [{ seatLabel, pct: 62 }] }));
    expect(html).toContain('<figure');
    expect(html).toContain(`${seatLabel}번`);
    expect(html).toContain('62%');
  });

  it('신호만 있으면 평면도 없이 신호만 보여 준다', () => {
    const html = render(incident({ signal: { type: 'BLE', vendor: '미확인', rssi: -61, durationSec: 40 } }));
    expect(html).not.toContain('<figure');
    expect(html).toContain('-61 dBm');
    expect(html).toContain('is-single-col');
  });

  it('메모가 없으면 메모 상자를 그리지 않는다', () => {
    expect(render(incident())).not.toContain('감독관 메모');
    expect(render(incident({ memo: { at: '11:41:00', text: '소지품 확인' } }))).toContain('소지품 확인');
  });
});
