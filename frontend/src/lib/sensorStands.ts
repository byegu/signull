import { installNo } from '../api/service';

/**
 * 센서를 받침(설치 번호)별로 묶는다. 한 받침에 BLE(B)·와이파이(W) 센서가 함께 있어 이름만 늘어놓으면 헷갈린다 (S15P31B104-197).
 * 받침 번호 오름차순, 받침 안에서는 B → W → 그 밖 이름순. 번호를 읽을 수 없는 센서는 마지막 묶음(stand: null)
 */
export function groupByStand<T extends { name: string }>(nodes: T[]): { stand: number | null; nodes: T[] }[] {
  const groups = new Map<number | null, T[]>();
  for (const node of nodes) {
    const stand = installNo(node.name);
    groups.set(stand, [...(groups.get(stand) ?? []), node]);
  }
  const kind = (name: string) => (/^\s*b/i.test(name) ? 0 : /^\s*w/i.test(name) ? 1 : 2);
  return [...groups.entries()]
    .sort(([a], [b]) => (a ?? Infinity) - (b ?? Infinity))
    .map(([stand, list]) => ({ stand, nodes: [...list].sort((x, y) => kind(x.name) - kind(y.name) || x.name.localeCompare(y.name)) }));
}
