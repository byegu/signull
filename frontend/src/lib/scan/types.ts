/**
 * 스캐너와 상관없는 공통 스캔 결과.
 * 스캐너별 어댑터(roomplan.ts 등)가 원본 파일을 이 형태로 바꾸고, 트윈 변환(toTwin.ts)은 이것만 본다.
 * 좌표는 스캐너 원본 바닥 평면 기준 m. 아직 교실 축 정렬·원점 이동 전이다.
 */

export type ScanConfidence = 'low' | 'medium' | 'high';

/** 벽·문·창문처럼 두께 없이 길이만 있는 면 */
export interface ScanSurface {
  id: string;
  /** 중심 좌표 (m) */
  cx: number;
  cy: number;
  /** 벽 방향 길이 (m) */
  length: number;
  height: number;
  /** 길이 방향 각도 (rad) */
  yaw: number;
  /** 세로(높이) 방향 중심 좌표. 스캐너 원점 기준이라 바닥 높이를 빼야 실제 높이가 된다 */
  yCenter?: number;
  confidence: ScanConfidence;
}

/** 책상·의자 같은 가구. category 는 스캐너가 준 이름 그대로 (table, chair, storage, television …) */
export interface ScanObject {
  id: string;
  category: string;
  cx: number;
  cy: number;
  /** 가로 (m) */
  w: number;
  /** 세로 깊이 (m) */
  d: number;
  h: number;
  yaw: number;
  /** 세로(높이) 방향 중심 좌표 (스캐너 원점 기준) */
  yCenter?: number;
  confidence: ScanConfidence;
  /** 의자가 딸린 책상 id 등 */
  parentId: string | null;
  /** 사용자가 붙인 이름 (종류가 기타일 때). 평면도 라벨로만 쓴다 */
  name?: string;
  /**
   * 스캔에 없던 자동 생성 물체 (autoSeats.ts).
   * split: 붙은 큰 테이블을 의자마다 나눈 조각 / rest: 나누고 남은 부분 / chair: 책상 없는 의자 앞에 만든 책상
   */
  auto?: 'split' | 'rest' | 'chair';
  /** 자동 생성 근거. split·rest 는 원래 테이블 id, chair 는 의자 id */
  sourceId?: string;
}

/**
 * 스캔 사진에서 찾은 센서 받침 시트 마커 (markers.ts). 센서 위치는 스캐너 원본 3D 좌표 (m).
 * x·z 가 바닥 평면(ScanObject 의 cx·cy), y 가 세로 (yCenter 와 같은 기준)
 */
export interface ScanMarker {
  /** 마커 번호 = 센서 노드 번호 (S1 = 1) */
  id: number;
  x: number;
  y: number;
  z: number;
  /** 중앙값에 쓴 검출 수 / 전체 검출 수 */
  used: number;
  detections: number;
  /** 검출마다 계산한 위치가 중앙값에서 벗어난 정도의 중앙값 (cm) */
  spreadCm: number;
}

export interface ScanResult {
  scanner: 'roomplan';
  walls: ScanSurface[];
  doors: ScanSurface[];
  windows: ScanSurface[];
  openings: ScanSurface[];
  objects: ScanObject[];
  /** 스캔 사진에서 찾은 센서 마커. 아직 찾지 않았으면 없음 */
  markers?: ScanMarker[];
}

/** 스캔 파일이 아니거나 내용이 깨졌을 때. message 는 화면에 그대로 보여줄 문장 */
export class ScanParseError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ScanParseError';
  }
}
