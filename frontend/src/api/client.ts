import type {
  AccessCodeInfo,
  DetectionTestEvent,
  BaselineEvent,
  BaselineState,
  BaselineType,
  LoginHistory,
  ProctorHome,
  RoomCloud,
  RoomLayout,
  ScanLayoutInput,
  SensorExcludeReason,
  SensorNode,
  SensorPlacement,
  Session,
  User,
  Zone,
} from './types';

export type Unsubscribe = () => void;

export interface ProfileInput {
  name: string;
  email: string;
  organizationName: string;
}

/**
 * 화면은 이 인터페이스로만 서버와 이야기한다.
 * 기본은 mock 구현이 응답하고, VITE_USE_MOCK=false 면 서버(service-api) 구현(api/server.ts)이 응답한다.
 */
export interface Api {
  login(name: string, code: string): Promise<Session>;
  logout(): Promise<void>;
  me(): Promise<User>;
  updateMe(input: ProfileInput): Promise<User>;
  accessCode(): Promise<AccessCodeInfo>;
  loginHistory(): Promise<LoginHistory>;
  requestCodeReissue(): Promise<void>;

  getHome(): Promise<ProctorHome>;
  /** 스캔으로 고사실 크기와 배치를 한 번에 만든다 (source: scan) */
  importScanLayout(input: ScanLayoutInput): Promise<RoomLayout>;
  getLayout(): Promise<RoomLayout | null>;
  /** 영상 등록 때 저장한 실제 교실 점군 (3D 배경). LiDAR·사진으로 등록했으면 null */
  getRoomCloud(): Promise<RoomCloud | null>;
  saveLayout(layout: RoomLayout): Promise<RoomLayout>;

  listSensors(): Promise<SensorNode[]>;
  reconnectSensor(sensorNodeId: number): Promise<void>;
  /** B-07a 끊긴 센서를 빼고 다음 단계로 간다. 다시 연결되면 자동으로 포함된다 */
  excludeSensor(sensorNodeId: number, reason: SensorExcludeReason): Promise<void>;
  /** 센서 heartbeat 를 실시간으로 받는다 (실서버: WebSocket) */
  subscribeSensors(onChange: (nodes: SensorNode[]) => void): Unsubscribe;
  savePlacement(sensors: SensorPlacement[], zones: Zone[]): Promise<RoomLayout>;

  getBaseline(): Promise<BaselineState>;
  /** 측정을 시작하고 진행 이벤트를 받는다. 반환 함수로 중단 */
  startBaseline(type: BaselineType, onEvent: (e: BaselineEvent) => void): Unsubscribe;
  allowDevice(shortIdentifier: string, reason: string): Promise<BaselineState>;
  completeBaseline(): Promise<void>;
  /** 테스트 기기를 둔 좌석을 위치 추정이 맞히는지 본다. 반환 함수로 중단 */
  startDetectionTest(onEvent: (e: DetectionTestEvent) => void): Unsubscribe;
}
