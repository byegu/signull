/**
 * 프론트 ↔ 백엔드 계약. 필드 이름은 ERD(snake_case)를 camelCase 로 옮긴 것이다.
 * 백엔드가 붙으면 이 타입이 곧 API 응답 형태가 되므로, 바꿀 때는 BE 와 같이 바꾼다.
 * 좌표 단위는 모두 m, 원점(0,0)은 교실 앞(칠판 쪽) 왼쪽 모서리.
 */

export type Role = 'proctor' | 'hq_admin';

/** app_user */
export interface User {
  userId: number | string;
  subjectId?: string;
  examName?: string | null;
  enrollmentStatus?: 'PENDING' | 'APPROVED' | null;
  credentialExpiresAt?: string | null;
  roomIds?: string[];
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
  examId: number | string;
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
  examRoomId: number | string;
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
  /** 책상 회전 (도). 스캔에서 잰 각도 그대로, 0 이면 교실 축과 나란함 */
  rotDeg: number;
}

/**
 * zone.zone_type.
 * collection·proctor 는 감독관이 지정, 나머지는 스캔에서 나온다.
 * door·window 는 벽 위의 선분(wM 또는 hM 이 0에 가까움), fixed 는 건드릴 수 없는 큰 테이블 묶음, obstacle 은 사물함·교탁·TV 등
 */
export type ZoneType = 'collection' | 'proctor' | 'lectern' | 'door' | 'window' | 'fixed' | 'obstacle';

/** zone — polygon 대신 지금은 사각형만 쓴다 */
export interface Zone {
  zoneId: string;
  zoneType: ZoneType;
  label: string | null;
  xM: number;
  yM: number;
  wM: number;
  hM: number;
  /** 3D 보기용: 바닥에서 아래 끝까지 높이와 물체 높이 (m). 스캔 구역에만 있다 (창턱, 벽걸이 TV 등) */
  zM?: number;
  heightM?: number;
}

/** 스캔 사진 마커로 찾은 센서 위치 (교실 좌표) */
export type MarkerSensor = Pick<SensorPlacement, 'sensorNodeId' | 'posXM' | 'posYM' | 'heightM'>;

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

/** 벽 선분 (m) */
export interface WallSegment {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

/** room_layout + 하위 seat·zone·sensor_placement 를 한 번에 주고받는다 */
export interface RoomLayout {
  roomLayoutId: number;
  versionNo: number;
  source: LayoutSource;
  /** 좌석 책상 표시 크기 (m). 스캔한 좌석 책상들의 중앙값 */
  deskWM: number;
  deskDM: number;
  /** 스캔한 벽 윤곽. 비어 있으면 교실 사각형으로 그린다 */
  walls: WallSegment[];
  /** 3D 보기용 천장 높이와 좌석 책상 높이 (m). 예전 배치에는 없을 수 있다 */
  heightM?: number;
  deskHM?: number;
  seats: Seat[];
  zones: Zone[];
  sensors: SensorPlacement[];
}

/** delayed: 서버 DELAYED — 수집기(노트북)가 받던 데이터가 늦어짐. 연결된 것으로 치지 않는다 (S15P31B104-197) */
export type SensorStatus = 'online' | 'offline' | 'connecting' | 'delayed';

/** sensor_node */
export interface SensorNode {
  sensorNodeId: number;
  name: string; // S1~S4
  positionHint: string; // 좌측 앞 등 설치 위치 안내
  macSuffix: string;
  status: SensorStatus;
  lastRssi: number | null;
  lastSeenAt: string | null;
  /** B-07a 끊긴 센서를 빼고 진행했을 때. 다시 연결되면 비운다 (초안) */
  excluded?: SensorExclusion | null;
  /** 서버 센서의 DB ID(sensor_node_id). sensorNodeId는 화면용 설치 번호라 저장할 때 이 값을 쓴다 */
  serverNodeId?: string;
  /** 서버 장치 UID (예: OBS-B01). MAC 원문이 아니다 */
  nodeUid?: string;
}

/** B-07a 센서를 빼는 사유. 리포트에 남는다 */
export type SensorExcludeReason = 'power' | 'fault' | 'position' | 'other';

export interface SensorExclusion {
  reason: SensorExcludeReason;
  excludedAt: string;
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
  /** 본부가 배정한 고사실 이름. 영상 등록 전(room 이 null)에도 홈 제목에 보인다 */
  assignedRoomName?: string;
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
  deskWM: number;
  deskDM: number;
  deskHM: number;
  heightM: number;
  walls: WallSegment[];
  seats: Seat[];
  /** 스캔에서 나온 문·창문·고정 구역·장애물 */
  zones: Zone[];
  /** 스캔 사진 마커로 찾은 센서 위치. 없는 센서는 기본 위치(네 모서리)로 둔다 */
  sensors?: MarkerSensor[];
  /** 영상 등록으로 재구성한 실제 교실 점군. 없으면(LiDAR·사진 등록) 이전 점군을 지운다 */
  cloud?: RoomCloud;
}

/**
 * 영상 등록으로 재구성한 실제 교실 점군 (3D 보기 배경). 배치와 같은 교실 좌표다.
 * positions = int16 mm (x 오른쪽, y 뒤쪽, z 위) · colors = uint8 RGB, 둘 다 base64 (분석 서버 결과 그대로)
 */
export interface RoomCloud {
  count: number;
  positions: string;
  colors: string;
  /** 앞 칠판 가운데 [x, y] m (못 찾으면 null) */
  board: [number, number] | null;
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

/** 탐지 시험 스트림 이벤트. 테스트 기기를 좌석에 두면 위치 추정 결과가 온다 */
export type DetectionTestEvent =
  | { type: 'progress'; elapsedSec: number }
  | { type: 'detected'; seatLabel: string | null; likelihood: '높음' | '중간' | '낮음'; elapsedSec: number; sensorNames: string[] };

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
