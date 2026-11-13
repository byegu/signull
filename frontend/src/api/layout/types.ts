/**
 * 사진 배치 분석 서버(ai/layout-api) POST /api/layout 계약.
 * 좌표: 칠판 쪽 왼쪽 바닥 모서리가 원점, x = 칠판 따라 오른쪽, y = 교실 뒤쪽 (m) — 평면도와 같다.
 */

export type WallSide = 'front' | 'back' | 'left' | 'right';

/** 벽-바닥 경계선 위에 찍은 점 (원본 사진 픽셀) */
export interface WallPoint {
  wall: WallSide;
  uv: [number, number];
}

/** 바닥 모서리 (원본 픽셀). 사진에 안 보여 건너뛴 모서리는 null */
export type CornerPoint = [number, number] | null;

/** 분석에 보낼 사진 한 장과 그 사진에서 찍은 바닥 기준 */
export interface LayoutPhoto {
  file: File;
  /** 원본 이미지 픽셀 [가로, 세로] */
  natural: [number, number];
  /** 앞-왼쪽, 앞-오른쪽, 뒤-오른쪽, 뒤-왼쪽 (칠판을 바라보고 섰을 때) */
  corners: CornerPoint[];
  wallPoints: WallPoint[];
}

/** 좌석 배치: 행 수 × 한 행 좌석 수. pairs = 두 책상씩 붙어 있음(짝꿍, 좌석 수가 짝수일 때만) */
export interface SeatTemplate {
  rows: number;
  cols: number;
  pairs: boolean;
}

export interface LayoutRequest {
  photos: LayoutPhoto[];
  /** 교실 가로·세로 실측값. 모르면 null → 사진과 책상 규격으로 추정 */
  room: { w: number | null; d: number | null; h: number };
  /** 책상 상판 규격 (m) */
  desk: { w: number; d: number; h: number };
  /** 좌석 배치를 알면 좌석을 정확히 행 × 열 칸으로 나눈다 (위치는 검출 그대로). null 이면 검출에서 행·열을 찾는다 */
  template: SeatTemplate | null;
}

export interface LayoutDeskObject {
  object_id: string;
  type: 'desk';
  pose: { x: number; y: number; z: number; yaw_deg: number };
  size: { width: number; depth: number; height: number };
  confidence: number;
}

export interface LayoutSeat {
  seat_id: string;
  /** A1 형식: 칠판에서 가까운 행부터 A, 칠판을 바라볼 때 왼쪽부터 1 */
  label: string;
  row: number;
  col: number;
  desk_id: string;
  confidence: number;
  /** false = 좌석 배치(template)로 채운 칸 — 사진에서 책상을 찾지 못함 */
  detected: boolean;
}

export interface LayoutPhotoPreview {
  index: number;
  kept: number;
  focal_px: number;
  camera_h: number;
  /** 검출 결과를 그린 사진 (data URL) */
  image: string;
}

export interface LayoutResult {
  /** 서버가 쓴 교실 크기 (입력값 또는 추정값) */
  room: { w: number; d: number; h: number };
  room_estimated: boolean;
  desk: { w: number; d: number; h: number };
  /** 요청에 넣은 좌석 배치 (없으면 null) */
  template: SeatTemplate | null;
  twin: {
    /** 책상 외 객체(문·교탁 등)는 type 만 본다 */
    objects: (LayoutDeskObject | { type: string; object_id?: string })[];
    seats: LayoutSeat[];
    layout: { rows: number; cols: number };
    /** 책상으로 잡았지만 좌석 격자 칸에 넣지 못한 후보 (교실 좌표 m, 책상 가운데) */
    unplaced_detections?: { x: number; y: number; score: number }[];
  };
  photos: LayoutPhotoPreview[];
  warnings: string[];
  score: number;
  elapsed: number;
}

/** POST /markers 에 보내는 사진 한 장의 카메라 정보 (OpenPlan3D 프레임 메타 그대로) */
export interface MarkerFrame {
  /** 프레임 번호 */
  index: number;
  image: Blob;
  /** 행 우선 3×3 */
  intrinsics: number[];
  /** intrinsics 기준 해상도 [가로, 세로] */
  intrinsicsSize: [number, number] | null;
  /** 열 우선 4×4, camera → ARKit world */
  pose: number[];
}

/** 사진 한 장에서 찾은 마커 하나. 좌표는 스캐너 원본 3D (m) */
export interface MarkerObservation {
  frame: number;
  id: number;
  sensor: [number, number, number];
  center: [number, number, number];
  reproj_px: number;
  side_px: number;
  view_deg: number;
  dist_m: number;
}

export interface MarkerResult {
  observations: MarkerObservation[];
  photos: number;
  unreadable: number;
  elapsed: number;
}

/** POST /video: 휴대폰 영상에서 뽑은 프레임으로 책상 배치 찾기 (영상으로 등록하기) */
export interface VideoLayoutRequest {
  /** 영상 순서대로 연속 프레임 (JPEG) */
  frames: Blob[];
  /** 3D 재구성에 쓸 프레임 번호 (frames 안 번호) */
  keyframes: number[];
  room: LayoutRequest['room'];
  desk: LayoutRequest['desk'];
  template: SeatTemplate | null;
}

/** 영상 분석 정보: 크기를 무엇으로 맞췄는지, 촬영 높이·이동 거리 */
export interface VideoInfo {
  keyframes: number;
  tracks: number;
  /** marker = 센서 시트, desk_height = 책상 상판 높이, room = 교실 실측, model = 모델 추정 그대로 */
  scale: { source: 'marker' | 'desk_height' | 'room' | 'model'; value: number };
  markers: number;
  camera_height: number;
  path_m: number;
  /** 좌석에서 뺀 책상 수 */
  extra_desks: number;
}

/**
 * 결과 확인용 3D 점군 (교실 좌표). positions = int16 mm (x 오른쪽, y 뒤쪽, z 위) base64,
 * colors = uint8 RGB base64. 3 cm 격자로 줄여 최대 8만 점. 풀기는 lib/video/cloud.ts
 */
export interface VideoCloud {
  count: number;
  positions: string;
  colors: string;
  /** 걸은 경로 [x, y, 높이] m */
  path: [number, number, number][];
  /** 앞 칠판 가운데 [x, y] m (못 찾으면 null) */
  board: [number, number] | null;
}

/** 사진 분석 결과와 같은 형식 (사진별 미리보기 대신 평면 미리보기 한 장 + 3D 점군) */
/** 영상의 센서 받침 시트로 찾은 센서 자리 하나 (교실 좌표 m). id = 마커 번호 = 센서 번호, h = 바닥 위 높이 */
export interface VideoSensor {
  id: number;
  x: number;
  y: number;
  h: number;
  /** 이 마커를 찾은 키프레임 수 */
  detections: number;
  /** 검출끼리 흩어진 정도 (cm) */
  spread_cm: number;
}

export interface VideoLayoutResult extends LayoutResult {
  video: VideoInfo;
  /** 확인용 평면도 (data URL): 교실 테두리, 좌석 책상(파랑), 좌석에서 뺀 책상(회색), 카메라 경로(빨강), 칠판(초록) */
  preview: string;
  cloud: VideoCloud;
  /** 좌석 배치에 맞는 묶음 바깥이라 좌석에서 뺀 책상 (벽 쪽 책상·교탁 등) */
  extra_desks: { x: number; y: number; angle: number }[];
  /** 센서 시트로 찾은 센서 자리 (시트가 안 보였으면 빈 배열, 이전 분석 서버는 없음) */
  sensors?: VideoSensor[];
  detector: string;
}

/** GET /video/{job} */
export interface VideoJob {
  status: 'queued' | 'running' | 'done' | 'error';
  /** 지금 하는 일 (서버 문구) */
  step: string;
  /** 0~1 */
  progress: number;
  result: VideoLayoutResult | null;
  error: string | null;
}
