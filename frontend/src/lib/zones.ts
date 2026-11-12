import type { Zone, ZoneType } from '../api/types';

/**
 * 화면에 그리지 않는 구역. 수거함(S15P31B104-199)·감독관 위치(S15P31B104-200)는 지금 흐름에서 쓰지 않는다.
 * 데이터는 그대로 둔다: 목업 배치(lib/grid defaultZones)가 만들고 목업 세션 옮기기(api/proctorHome KEPT_ZONES)가 이어 붙이지만,
 * 평면도·3D 어디에도 그리지 않고 센서·구역 지정에서 저장하면 지워진다.
 * 서버 연동 때 다시 쓰기로 하면 여기서 빼면 된다.
 */
export const HIDDEN_ZONE_TYPES: ReadonlySet<ZoneType> = new Set<ZoneType>(['collection', 'proctor']);

/** 화면에 그릴 구역 (수거함·감독관 위치 제외) */
export const visibleZones = <T extends Pick<Zone, 'zoneType'>>(zones: T[]): T[] => zones.filter((z) => !HIDDEN_ZONE_TYPES.has(z.zoneType));
