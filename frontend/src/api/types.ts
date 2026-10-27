/**
 * 프론트 ↔ 백엔드 계약. 필드 이름은 ERD(snake_case)를 camelCase 로 옮긴 것이다.
 * 백엔드가 붙으면 이 타입이 곧 API 응답 형태가 되므로, 바꿀 때는 BE 와 같이 바꾼다.
 * 좌표 단위는 모두 m, 원점(0,0)은 교실 앞(칠판 쪽) 왼쪽 모서리.
 */

export type Role = 'proctor' | 'hq_admin';

/** app_user */
export interface User {
  userId: number;
  name: string;
  email: string;
  organizationName: string;
  role: Role;
  createdAt: string;
}

/** access_code — 화면에는 끝 2자리만 노출한다 */
export interface AccessCodeInfo {
  maskedCode: string;
  role: Role;
  validFrom: string;
  validTo: string;
}

export interface Session {
  token: string;
  user: User;
}

export interface LoginHistory {
  lastLoginAt: string;
  location: string;
  permissions: string;
}

/** exam */
export interface Exam {
  examId: number;
  name: string;
  examDate: string; // YYYY-MM-DD
}

/** exam_period — periodNo 0 은 기준선 측정 */
export interface ExamPeriod {
  periodId: number;
  periodNo: number;
  subject: string;
  startAt: string; // HH:mm
  endAt: string | null;
}

/** exam_room */
export interface ExamRoom {
  examRoomId: number;
  name: string;
  building: string;
  widthM: number;
  depthM: number;
}

/** seat */
export interface Seat {
  seatId: string;
  label: string;
  posXM: number;
  posYM: number;
  rowNo: number | null;
  colNo: number | null;
}

/** zone.zone_type. fixed 는 스캔에서 나온 건드릴 수 없는 큰 테이블 묶음 */
export type ZoneType = 'collection' | 'proctor' | 'lectern' | 'door' | 'fixed';

/** zone — polygon 대신 지금은 사각형만 쓴다 */
export interface Zone {
  zoneId: string;
  zoneType: ZoneType;
  label: string | null;
  xM: number;
  yM: number;
  wM: number;
  hM: number;
}

/** sensor_placement */
export interface SensorPlacement {
  sensorNodeId: number;
  anchorNo: number;
  posXM: number;
  posYM: number;
  heightM: number;
}

/** scan: LiDAR 스캔(RoomPlan 등)에서 만든 배치 */
export type LayoutSource = 'manual' | 'photo' | 'scan';

/** room_layout + 하위 seat·zone·sensor_placement 를 한 번에 주고받는다 */
export interface RoomLayout {
  roomLayoutId: number;
  versionNo: number;
  source: LayoutSource;
  rows: number;
  cols: number;
  seats: Seat[];
  zones: Zone[];
  sensors: SensorPlacement[];
}

export type SensorStatus = 'online' | 'offline' | 'connecting';

/** sensor_node */
export interface SensorNode {
  sensorNodeId: number;
  name: string; // S1~S4
  positionHint: string; // 좌측 앞 등 설치 위치 안내
  macSuffix: string;
  status: SensorStatus;
  lastRssi: number | null;
  lastSeenAt: string | null;
}

export type StepState = 'done' | 'warn' | 'todo';

export type SetupStepKey = 'room' | 'layout' | 'sensors' | 'placement' | 'baseline';

export interface SetupStep {
  key: SetupStepKey;
  state: StepState;
  summary: string;
}

/** B-01 홈 한 화면에 필요한 것을 묶은 응답 */
export interface ProctorHome {
  exam: Exam;
  room: ExamRoom | null;
  proctorName: string;
  periods: ExamPeriod[];
  steps: SetupStep[];
  layout: RoomLayout | null;
  sensors: SensorNode[];
}

/** LiDAR 스캔 확인 화면에서 확정한 배치 */
export interface ScanLayoutInput {
  name: string;
  widthM: number;
  depthM: number;
  seats: Seat[];
  /** 스캔에서 나온 문·고정 구역 */
  zones: Zone[];
}

export interface RoomInfoInput {
  name: string;
  widthM: number;
  depthM: number;
  rows: number;
  cols: number;
}

export type SignalType = 'ble' | 'wifi';

export type BaselineType = 'empty' | 'after_entry';

/** baseline_signal — 1단계(빈 교실)에서 학습한 환경 신호 */
export interface EnvSignal {
  shortIdentifier: string;
  signalType: SignalType;
  category: string; // 학교 공유기, 옆 교실·복도 Wi-Fi, BLE 비콘·기타
  rssiAvg: number;
}

/** 2단계에서 1단계에 없던 신호 */
export interface NewSignal {
  shortIdentifier: string;
  signalType: SignalType;
  label: string;
  rssi: number;
  pattern: string; // 계속 감지, 접속 시도 등
  firstSeenAt: string;
  areaHint: string; // 위치 추정(2차)에서 채운다. 지금은 대략적인 구역 문자열
  nearSeatLabel: string | null;
}

export type BaselineStatus = 'idle' | 'measuring' | 'done';

export interface BaselineState {
  periodNo: number;
  empty: { status: BaselineStatus; measuredAt: string | null; envCount: number };
  afterEntry: { status: BaselineStatus; measuredAt: string | null };
  durationSec: number;
  envSignals: EnvSignal[];
  newSignals: NewSignal[];
  completed: boolean;
}

/** 측정 진행 스트림 이벤트 */
export type BaselineEvent =
  | { type: 'progress'; elapsedSec: number; durationSec: number }
  | { type: 'signal'; signal: NewSignal }
  | { type: 'done'; state: BaselineState };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}
