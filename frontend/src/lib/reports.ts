import type { ReportIncident, ReportRow } from '../api/report';

export type ReportSort = 'latest' | 'incidents' | 'pending';

export interface ReportFilter {
  examName: string | null;
  periodNo: number | null;
  sort: ReportSort;
  /** 고사실 이름 검색 (공백 무시, 대소문자 무시) */
  query?: string;
  /** 미처리 사건이 있는 리포트만 */
  pendingOnly?: boolean;
}

/** 고사실 이름을 숫자까지 자연스럽게 비교한다 (제2고사실 < 제10고사실) */
export const roomOrder = new Intl.Collator('ko', { numeric: true, sensitivity: 'base' }).compare;

const squash = (s: string) => s.replace(/\s+/g, '').toLowerCase();

/**
 * D-02 목록 필터·정렬. 최신순은 날짜 → 교시 내림차순, 같은 교시 안은 고사실 번호 순(제1 → 제2 → … → 제10).
 * 사건 많은 순·미처리 많은 순도 같으면 최신순을 따른다.
 */
export function filterReports(rows: ReportRow[], f: ReportFilter): ReportRow[] {
  // 같은 날 시험이 둘이어도 한 시험의 리포트끼리 붙어 있게 시험 이름을 교시보다 먼저 본다
  const latest = (a: ReportRow, b: ReportRow) => b.examDate.localeCompare(a.examDate) || roomOrder(a.examName, b.examName) || b.periodNo - a.periodNo || roomOrder(a.roomName, b.roomName);
  const q = squash(f.query ?? '');
  return rows
    .filter((r) => (f.examName === null || r.examName === f.examName) && (f.periodNo === null || r.periodNo === f.periodNo))
    .filter((r) => !q || squash(r.roomName).includes(q))
    .filter((r) => !f.pendingOnly || (r.pendingCount ?? 0) > 0)
    .sort(f.sort === 'incidents' ? (a, b) => b.incidentCount - a.incidentCount || latest(a, b)
      : f.sort === 'pending' ? (a, b) => (b.pendingCount ?? 0) - (a.pendingCount ?? 0) || latest(a, b)
        : latest);
}

/** 가장 최근에 치른 시험 이름. 시험이 쌓여도 처음 열면 이 시험만 보이게 한다 */
export function latestExamName(rows: ReportRow[]): string | null {
  let best: ReportRow | null = null;
  for (const r of rows) if (!best || r.examDate > best.examDate) best = r;
  return best?.examName ?? null;
}

/** D-02 목록 위 요약: 리포트·사건·미처리·센서 이상 합계 */
export function reportRowTotals(rows: ReportRow[]) {
  return {
    reports: rows.length,
    incidents: rows.reduce((s, r) => s + r.incidentCount, 0),
    pending: rows.reduce((s, r) => s + (r.pendingCount ?? 0), 0),
    sensorFaults: rows.reduce((s, r) => s + (r.sensorFaultCount ?? 0), 0),
    pendingRooms: rows.filter((r) => (r.pendingCount ?? 0) > 0).length,
  };
}

/** 리포트 상단 지표: 사건 · 기기 발견 · 기기 없음 · 미처리. 센서 이상은 사건과 따로 센다(서버 집계와 같은 기준) */
export function incidentTotals(incidents: ReportIncident[]) {
  const events = incidents.filter((i) => i.kind !== 'sensor');
  return {
    total: events.length,
    found: events.filter((i) => i.result === 'found').length,
    falsePositive: events.filter((i) => i.result === 'false_positive').length,
    pending: events.filter((i) => i.result === 'pending').length,
    sensor: incidents.length - events.length,
  };
}

/** 센서 가동률 평균 (소수 첫째 자리) */
export function averageUptime(list: { pct: number }[]): number {
  if (list.length === 0) return 0;
  return Math.round((list.reduce((s, x) => s + x.pct, 0) / list.length) * 10) / 10;
}

/** 받침이 있으면 '이', 없으면 '가'. 예) 수학이, 국어가 */
export function subjectParticle(word: string): '이' | '가' {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  if (code < 0 || code > 11171) return '이';
  return code % 28 ? '이' : '가';
}

/** "2026 대학수학능력시험" → "2026 수능" */
export const shortExamName = (name: string) => name.replace('대학수학능력시험', '수능');

/** 시작·끝 시각 사이 분. 예) 10:30 – 12:10 → "1시간 40분" */
export function durationText(startAt: string, endAt: string): string {
  const toMin = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));
  const m = toMin(endAt) - toMin(startAt);
  if (m <= 0) return '';
  const h = Math.floor(m / 60);
  return h ? `${h}시간${m % 60 ? ` ${m % 60}분` : ''}` : `${m}분`;
}

/** 교시 선택지. 리포트에 있는 교시 이름을 쓰고, 리포트가 없으면 기본 교시를 쓴다 */
export function periodOptions(rows: ReportRow[], fallback: Record<number, string>): Record<number, string> {
  if (rows.length === 0) return fallback;
  const out: Record<number, string> = {};
  for (const r of [...rows].sort((a, b) => a.periodNo - b.periodNo)) out[r.periodNo] ??= `${r.periodNo}교시 ${r.subject}`.trim();
  return out;
}
