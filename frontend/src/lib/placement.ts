import type { SensorPlacement, Zone } from '../api/types';

/** 설치 높이 입력 범위 (m). 저장할 때 이 범위를 벗어난 센서가 있으면 막는다 */
export const MIN_SENSOR_HEIGHT_M = 0;
export const MAX_SENSOR_HEIGHT_M = 5;

/** 설치 높이가 입력 범위(0~5 m) 밖이거나 숫자가 아닌지 */
export function isBadHeight(s: Pick<SensorPlacement, 'heightM'>) {
  return !(s.heightM >= MIN_SENSOR_HEIGHT_M && s.heightM <= MAX_SENSOR_HEIGHT_M);
}

/** 높이가 잘못된 센서들. 저장을 막고 오류 문구에 이름을 적는 데 쓴다 */
export function badHeightSensors<T extends Pick<SensorPlacement, 'heightM'>>(sensors: T[]) {
  return sensors.filter(isBadHeight);
}

/** 잘못된 높이 오류 문구. 잘못된 센서가 없으면 null */
export function heightErrorText(names: string[]) {
  return names.length ? `${names.join('·')} 설치 높이는 0~5 m 사이로 적어 주세요` : null;
}

/** 객체 키 순서에 상관없이 같은 값이면 같은 문자열. undefined 인 키는 없는 것으로 본다 (JSON 과 같게) */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonical(v)}`).join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
}

/** id 로 짝지어 비교한다. 목록 순서는 보지 않고, 추가·삭제·값 변경은 다르다고 본다 */
function sameById<T>(a: T[], b: T[], id: (item: T) => string) {
  if (a.length !== b.length) return false;
  const byId = new Map(a.map((item) => [id(item), canonical(item)]));
  if (byId.size !== a.length) return false; // 같은 id 가 두 번 있으면 짝을 확신할 수 없다
  return b.every((item) => byId.get(id(item)) === canonical(item));
}

/**
 * 저장된 센서·구역 배치와 지금 편집 중인 값이 실제로 다른지.
 * 배열 순서(초기화하면 구역 순서가 바뀐다)와 객체 키 순서(서버 응답 순서)에는 영향받지 않는다.
 */
export function isPlacementChanged(
  saved: { sensors: SensorPlacement[]; zones: Zone[] },
  current: { sensors: SensorPlacement[]; zones: Zone[] },
) {
  return !sameById(saved.sensors, current.sensors, (s) => String(s.sensorNodeId)) || !sameById(saved.zones, current.zones, (z) => z.zoneId);
}
