import { db } from '../mock/db';
import { getToken } from '../token';
import { room103 } from '../mock/room103';
import { ApiError, type ExamRoom } from '../types';
import type { ReportApi } from './client';
import type { IncidentKind, PeriodSummary, ReportDetail, ReportIncident, ReportRow } from './types';

/** 네트워크처럼 보이게 약간 늦게 응답 */
const delay = <T,>(value: T, ms = 250) => new Promise<T>((resolve) => setTimeout(() => resolve(structuredClone(value)), ms));

/** 리포트는 시험장 본부만 본다 */
function requireHq() {
  const d = db();
  const token = getToken();
  const user = d.users.find((u) => u.userId === (token ? d.sessions[token] : undefined));
  if (!user) throw new ApiError(401, '다시 로그인해 주세요');
  if (user.role !== 'hq_admin') throw new ApiError(403, '시험장 본부만 볼 수 있어요');
}

// ---------- 목업 데이터: 2026 수능 1·2교시, 교육장 A·B ----------

/** 실제 103호 영상으로 모델링한 고사실 (교육장 A·B 모두 같은 배치로 보여 준다) */
const ROOM103 = room103();

const ROOMS: Record<'A' | 'B', ExamRoom & { proctor: string; extension: string }> = {
  A: { examRoomId: 1, name: '교육장 A', building: '내선 201', widthM: ROOM103.widthM, depthM: ROOM103.depthM, proctor: '홍길동', extension: '내선 201' },
  B: { examRoomId: 2, name: '교육장 B', building: '내선 202', widthM: ROOM103.widthM, depthM: ROOM103.depthM, proctor: '김감독', extension: '내선 202' },
};

const EXAM = { name: '2026 대학수학능력시험', date: '2026-11-19' };
const PERIODS: Record<number, { subject: string; startAt: string; endAt: string }> = {
  1: { subject: '국어', startAt: '08:40', endAt: '10:00' },
  2: { subject: '수학', startAt: '10:30', endAt: '12:10' },
};

const deviceFound: ReportIncident = {
  incidentId: 'inc-001',
  no: 1,
  kind: 'suspect',
  detectedAt: '10:54:30',
  title: 'C3번 좌석 주변 미등록 무선 기기',
  result: 'found',
  candidates: [
    { seatLabel: 'C3', pct: 62 },
    { seatLabel: 'C2', pct: 21 },
    { seatLabel: 'B3', pct: 11 },
  ],
  signal: { type: 'BLE', vendor: '미확인', rssi: -61, durationSec: 40 },
  steps: [
    { at: '10:54:30', title: '탐지', detail: '시스템 · 등급 의심' },
    { at: '10:54:41', title: '시험장 본부 확인', detail: '이본부 · 고사실 보기' },
    { at: '10:55:02', title: '복도감독관 전달', detail: '무전 3채널 · 김감독' },
    { at: '10:57:15', title: '결과 기록', detail: '기기 발견 · C3번 소지품' },
  ],
  memo: { at: '10:57:15', text: 'C3번 응시자 소지품에서 안경형 기기 확인. 시험 종료 후 본부에 인계, 무효 처리 검토 요청.' },
};

const sensorWeak = (no: number, at: string, result: ReportIncident['result']): ReportIncident => ({
  incidentId: `inc-s${no}`,
  no,
  kind: 'sensor',
  detectedAt: at,
  title: 'S4 신호 약함',
  result,
  candidates: [],
  signal: { type: '센서', vendor: 'S4 · 우측 뒤', rssi: -84, durationSec: 95 },
  steps: [{ at, title: '탐지', detail: '시스템 · 센서 응답 지연' }],
  memo: null,
});

const bleIncrease: ReportIncident = {
  incidentId: 'inc-i1',
  no: 1,
  kind: 'info',
  detectedAt: '10:42:05',
  title: '미확인 BLE 증가',
  result: 'false_positive',
  candidates: [{ seatLabel: 'D1', pct: 34 }],
  signal: { type: 'BLE', vendor: '미확인', rssi: -78, durationSec: 12 },
  steps: [
    { at: '10:42:05', title: '탐지', detail: '시스템 · 등급 참고' },
    { at: '10:43:10', title: '결과 기록', detail: '기기 없음 · 복도 신호' },
  ],
  memo: null,
};

const morningSuspect: ReportIncident = {
  ...deviceFound,
  incidentId: 'inc-m1',
  detectedAt: '09:12:40',
  title: 'B4번 좌석 주변 Wi-Fi 접속 시도',
  result: 'false_positive',
  candidates: [
    { seatLabel: 'B4', pct: 48 },
    { seatLabel: 'C5', pct: 30 },
  ],
  signal: { type: 'Wi-Fi', vendor: '미확인', rssi: -70, durationSec: 18 },
  steps: [
    { at: '09:12:40', title: '탐지', detail: '시스템 · 등급 의심' },
    { at: '09:13:05', title: '복도감독관 전달', detail: '무전 3채널 · 김감독' },
    { at: '09:15:30', title: '결과 기록', detail: '기기 없음 · 옆 교실 공유기' },
  ],
  memo: { at: '09:15:30', text: '11번 주변 확인 결과 기기 없음. 옆 교실 공유기로 추정.' },
};

/** 서버 보고서의 conditions.limitations 와 같은 문구 */
const LIMITATIONS = ['무선 관측만으로 안경 모델·부정행위·정확한 좌석을 확정하지 않습니다.', '관측이 없다는 것은 기기가 없다는 뜻이 아닙니다.'];

function report(id: string, periodNo: number, roomKey: 'A' | 'B', incidents: ReportIncident[], s4Pct = 100): ReportDetail {
  const room = ROOMS[roomKey];
  const period = PERIODS[periodNo];
  return {
    reportId: id,
    status: incidents.some((i) => i.result === 'pending') ? 'draft' : 'final',
    examName: EXAM.name,
    examDate: EXAM.date,
    periodNo,
    subject: period.subject,
    startAt: period.startAt,
    endAt: period.endAt,
    room: { examRoomId: room.examRoomId, name: room.name, building: room.building, widthM: room.widthM, depthM: room.depthM },
    layout: ROOM103.layout,
    proctorName: room.proctor,
    authorName: '이본부',
    incidents,
    conditions: { proctor: `${room.proctor} · ${room.extension}`, baseline: '08:58 측정 · 23대', envSignals: '21개 · 자동 제외', collection: '앞쪽 왼편 · 16대' },
    sensorUptime: [
      { name: 'S1', pct: 100 },
      { name: 'S2', pct: 100 },
      { name: 'S3', pct: 100 },
      { name: 'S4', pct: s4Pct },
    ],
    limitations: LIMITATIONS,
  };
}

const REPORTS: ReportDetail[] = [
  report('r-2-B', 2, 'B', [deviceFound, sensorWeak(2, '10:53:50', 'unrecovered')], 97.4),
  report('r-2-A', 2, 'A', [bleIncrease]),
  report('r-1-B', 1, 'B', [morningSuspect, sensorWeak(2, '09:40:10', 'no_issue')], 99.1),
  report('r-1-A', 1, 'A', []),
];

const KIND_RANK: Record<IncidentKind, number> = { high: 4, suspect: 3, sensor: 2, info: 1 };
const KIND_LABEL: Record<IncidentKind, string> = { high: '높음', suspect: '의심', sensor: '센서', info: '참고' };

function toRow(r: ReportDetail): ReportRow {
  const top = r.incidents.reduce<IncidentKind | null>((acc, i) => (!acc || KIND_RANK[i.kind] > KIND_RANK[acc] ? i.kind : acc), null);
  return {
    reportId: r.reportId, examName: r.examName, examDate: r.examDate, periodNo: r.periodNo, subject: r.subject, roomName: r.room.name, incidentCount: r.incidents.filter((i) => i.kind !== 'sensor').length, topKind: top,
    pendingCount: r.incidents.filter((i) => i.kind !== 'sensor' && i.result === 'pending').length,
    sensorFaultCount: r.incidents.filter((i) => i.kind === 'sensor').length,
  };
}

export const mockReportApi: ReportApi = {
  async listReports() {
    requireHq();
    return delay(REPORTS.map(toRow));
  },

  async getReport(reportId) {
    requireHq();
    const r = REPORTS.find((x) => x.reportId === reportId);
    if (!r) throw new ApiError(404, '리포트를 찾을 수 없어요');
    return delay(r);
  },

  async getPeriodSummary(periodNo) {
    requireHq();
    const period = PERIODS[periodNo];
    if (!period) throw new ApiError(404, `${periodNo}교시 기록이 없어요`);
    const rows = REPORTS.filter((r) => r.periodNo === periodNo);
    const summary: PeriodSummary = {
      examName: EXAM.name,
      periodNo,
      ...period,
      rooms: rows.map((r) => {
        const kinds = Object.entries(
          r.incidents.reduce<Record<string, number>>((acc, i) => ({ ...acc, [KIND_LABEL[i.kind]]: (acc[KIND_LABEL[i.kind]] ?? 0) + 1 }), {}),
        );
        return {
          reportId: r.reportId,
          roomName: r.room.name,
          incidents: r.incidents.filter((i) => i.kind !== 'sensor').length,
          kinds: kinds.map(([k, n]) => (n > 1 ? `${k} ${n}` : k)).join(' · '),
          found: r.incidents.filter((i) => i.result === 'found').length,
          falsePositive: r.incidents.filter((i) => i.result === 'false_positive').length,
          pending: r.incidents.filter((i) => i.kind !== 'sensor' && i.result === 'pending').length,
        };
      }),
    };
    return delay(summary);
  },
};
