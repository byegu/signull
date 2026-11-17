/**
 * 본부 화면(C-01 대시보드·C-02 실시간 탐지)의 사건·고사실 모양과 표시 규칙. 자료는 hqView가 서버에서 채운다.
 * 필드 이름은 리포트 계약(api/report/types.ts의 ReportIncident)에 맞춰, 같은 사건을 리포트로 넘길 수 있게 둔다.
 */
import type { ExamPeriod } from '../../api';

/** revising: 종결된 결과를 고치는 중. 이미 감독관이 응답했으므로 재전달 대기와 구분한다 */
export type IncidentStatus = 'new' | 'waiting' | 'deferred' | 'revising' | 'closed';
/** 리포트의 처리 결과 중 C 화면에서 기록하는 값 */
export type IncidentResult = 'found' | 'false_positive' | 'hold';
/** 서버 사건 등급: 참고(INFO)·의심(SUSPICIOUS)·높음(HIGH) */
export type IncidentKind = 'info' | 'suspect' | 'high';
/** 고사실 DB ID 문자열 */
export type RoomId = string;

export const RESULT_LABEL: Record<IncidentResult, string> = {
  found: '기기 발견',
  false_positive: '기기 없음 · 오탐',
  hold: '판단 보류',
};

/** 사건 처리 단계의 짧은 이름. 대시보드와 실시간 탐지 화면이 같은 문구를 쓴다 */
export const STATUS_LABEL: Record<IncidentStatus, string> = {
  new: '새 알림',
  waiting: '현장 확인 대기',
  deferred: '판단 보류',
  revising: '결과 수정 중',
  closed: '현장 결과 받음',
};

export interface HqRoom {
  roomId: RoomId;
  label: string;
  /** 서버에는 내선 정보가 없어 null */
  extension: string | null;
  proctorName: string;
  sensorCount: number;
}

export interface CandidateSeat {
  seatLabel: string;
  /** 위치 추정 가능성 (0~100) */
  pct: number;
}

export interface IncidentStep {
  at: string; // HH:mm:ss
  title: string;
  detail: string;
}

export interface HqIncident {
  incidentId: string;
  /** 사건이 저장된 교시×고사실 세션 */
  sessionId?: string;
  roomId: RoomId;
  kind: IncidentKind;
  title: string;
  detectedAt: string; // HH:mm:ss
  status: IncidentStatus;
  // 탐지 상세. 화면 시연용 값이고 실제 탐지 API 형식이 정해지면 맞춘다
  /** 가장 유력한 후보 좌석. 서버가 위치를 아직 산출하지 않았으면 빈 문자열 */
  seatLabel: string;
  candidates: CandidateSeat[];
  /** 서버 사건에는 아직 신호 상세가 없어 null */
  signal: { type: 'BLE' | 'Wi-Fi'; vendor: string; rssi: number; durationSec: number } | null;
  /** 높은 등급 경고의 이름. 예) AI 글래스 추정 */
  alertLabel?: string;
  /** 높은 등급 배너에 덧붙이는 설명 */
  note?: string;
  /** 신호가 약해진 센서 번호 */
  weakSensorNo?: number;
  /** 복도감독관에게 전달할 문구 */
  message: string;
  deliveredAt?: string;
  deliveredAtMs?: number;
  /** 감독관이 보낸 마지막 현장 결과. 본부는 직접 기록하지 않는다 */
  result?: IncidentResult;
  memo?: string;
  /** 현장 결과를 보낸 사람(예: 감독관 홍길동) */
  respondedBy?: string;
  /** 마지막 전달 뒤 감독관이 확인한 시각(HH:mm:ss). 있으면 재전달을 묻지 않는다 */
  ackedAt?: string;
  closedAt?: string;
  steps: IncidentStep[];
}


export function isOpen(incident: HqIncident) {
  return incident.status !== 'closed';
}

/** 후보 좌석 막대 옆의 가능성 표시 */
export function candidateLevel(pct: number) {
  return pct >= 50 ? '높음' : pct >= 30 ? '중간' : '낮음';
}

/** 화면에 보일 신호 이름. 높은 등급은 경고 이름을 앞에 붙인다 */
export function signalName(incident: HqIncident) {
  const type = incident.signal?.type ?? '신호 정보 없음';
  return incident.alertLabel ? `${incident.alertLabel} · ${type}` : type;
}

/** "C3번 좌석 주변 추정". 위치가 아직 없으면 그렇게 말한다 */
export function locationText(incident: Pick<HqIncident, 'seatLabel'>) {
  return incident.seatLabel ? `${incident.seatLabel}번 좌석 주변 추정` : '위치 추정 전';
}


/** 사건 제목에서 위치 앞부분("A1번 좌석 주변에서 ")을 뺀, 무엇이 잡혔는지만. 위치를 따로 보여 주는 곳에서 쓴다 */
export function signalSummary(incident: Pick<HqIncident, 'title' | 'seatLabel' | 'alertLabel'>) {
  if (incident.alertLabel) return incident.alertLabel;
  const prefix = incident.seatLabel ? `${incident.seatLabel}번 좌석 주변에서 ` : '';
  return prefix && incident.title.startsWith(prefix) ? incident.title.slice(prefix.length) : incident.title;
}

/**
 * 지금 사건을 본 뒤 넘어갈 다음 미처리 사건. 본부가 아직 전달하지 않은 사건(새 알림)을 먼저, 그중 위험(높음)을 먼저,
 * 같은 순위면 지금 보는 고사실의 사건을 먼저, 그다음은 목록 순서(최근 감지 순)
 */
export function nextToCheck(incidents: HqIncident[], current?: Pick<HqIncident, 'incidentId' | 'roomId'>) {
  const rank = (item: HqIncident) => (item.status === 'new' ? 0 : 2) + (item.kind === 'high' ? 0 : 1);
  return incidents
    .map((item, index) => ({ item, index }))
    .filter(({ item }) => isOpen(item) && item.incidentId !== current?.incidentId)
    .sort((a, b) => rank(a.item) - rank(b.item)
      || Number(b.item.roomId === current?.roomId) - Number(a.item.roomId === current?.roomId)
      || a.index - b.index)[0]?.item;
}

/** 교시 종료 요약(D-01) 화면 주소 */
export function summaryLink(periodNo: number) {
  return `/hq/summary/${periodNo}`;
}

export type PeriodPill =
  | { kind: 'period'; key: string; label: string; state: 'done' | 'active' | 'upcoming'; startAt: string; endAt: string | null }
  | { kind: 'break'; key: string; label: string; startAt: string };

/** 교시 일정에서 상단 교시 바를 만든다. 쉬는 시간은 시작 시각 순서대로 끼운다 */

export function periodPills(periods: ExamPeriod[], activeNo: number, breaks: { label: string; startAt: string }[] = []): PeriodPill[] {
  const pills: PeriodPill[] = [
    ...periods.map((period): PeriodPill => ({
      kind: 'period',
      key: `p${period.periodNo}`,
      label: `${period.periodNo}교시 ${period.subject}`.trim(),
      state: period.periodNo < activeNo ? 'done' : period.periodNo === activeNo ? 'active' : 'upcoming',
      startAt: period.startAt,
      endAt: period.endAt,
    })),
    ...breaks.map((item): PeriodPill => ({ kind: 'break', key: `b${item.startAt}`, label: item.label, startAt: item.startAt })),
  ];
  return pills.sort((a, b) => a.startAt.localeCompare(b.startAt));
}

