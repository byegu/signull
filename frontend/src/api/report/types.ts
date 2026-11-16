/**
 * 시험장 본부 리포트(D-01~D-03) 계약 초안. 백엔드가 붙으면 이 타입이 곧 응답 형태가 된다.
 * 사건(incident)은 C 화면(실시간 탐지)에서 처리한 결과를 리포트용으로 요약한 것이다.
 * C 쪽 사건 타입이 정해지면 이름·필드를 맞춘다.
 */
import type { ExamRoom, RoomLayout } from '../types';

/** 사건 종류. info·suspect·high 는 알림 등급, sensor 는 센서 이상 */
export type IncidentKind = 'info' | 'suspect' | 'high' | 'sensor';

/** 처리 결과 */
/** unrecovered: 교시가 끝날 때까지 복구되지 않은 센서 이상 */
export type IncidentResult = 'found' | 'false_positive' | 'pending' | 'hold' | 'no_issue' | 'unrecovered';

export interface ReportRow {
  reportId: string;
  examName: string;
  examDate: string; // YYYY-MM-DD
  periodNo: number;
  subject: string;
  roomName: string;
  incidentCount: number;
  /** 가장 높은 사건 등급. 사건이 없으면 null */
  topKind: IncidentKind | null;
  /** 현장 결과가 아직 없는 사건 수 */
  pendingCount?: number;
  /** 센서 이상(응답 끊김 등) 기록 수 */
  sensorFaultCount?: number;
}

/** 서버 보고서 개정판 정보. 교시 종료 뒤 기록이 더 생기면 다시 만들어 새 판이 된다 */
export interface ReportRevision {
  sessionId: string;
  revisionNo: number;
  /** 만든 시각 MM.DD HH:mm (한국 시각) */
  generatedAt: string;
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

export interface ReportIncident {
  incidentId: string;
  no: number;
  kind: IncidentKind;
  detectedAt: string; // HH:mm:ss
  title: string;
  result: IncidentResult;
  candidates: CandidateSeat[];
  signal: { type: 'BLE' | 'Wi-Fi' | '센서'; vendor: string; rssi: number | null; durationSec: number } | null;
  steps: IncidentStep[];
  memo: { at: string; text: string } | null;
}

export interface ReportDetail {
  reportId: string;
  /** 확정: 처리 대기 0건 */
  status: 'final' | 'draft';
  examName: string;
  examDate: string;
  periodNo: number;
  subject: string;
  startAt: string;
  endAt: string;
  room: ExamRoom;
  layout: RoomLayout;
  proctorName: string;
  authorName: string;
  incidents: ReportIncident[];
  conditions: { proctor: string; baseline: string; envSignals: string; collection: string };
  sensorUptime: { name: string; pct: number }[];
  /** 서버 보고서: 생성 뒤 사건·조치·센서 기록이 더 생겼으면 true. 다시 생성하면 새 개정판이 된다 */
  laterRecords?: boolean;
  /** 평면도 설명. 없으면 "사건 발생 당시 배치"(목업) */
  layoutNote?: string;
  /** 서버 보고서만 있다. 목업은 없음 */
  revision?: ReportRevision;
  /** 이 리포트로 단정할 수 없는 것 (서버 conditions.limitations) */
  limitations?: string[];
  /** 센서 이상 기록. 가동률이 없는 서버 보고서에서 대신 보여 준다 */
  sensorFaults?: { total: number; unrecovered: number };
  /** 실측이 아닌 데이터로 만든 리포트일 때 그 종류(합성 데이터·재생). 제목 옆 배지로 경고한다 */
  notRealData?: string;
}

/** D-01 교시 종료 요약 */
export interface PeriodSummary {
  examName: string;
  periodNo: number;
  subject: string;
  startAt: string;
  endAt: string;
  rooms: {
    reportId: string;
    roomName: string;
    incidents: number;
    /** 사건 종류별 개수 설명. 예) 센서 1, 참고 */
    kinds: string;
    found: number;
    falsePositive: number;
    pending: number;
  }[];
}
