import type { CornerPoint, WallPoint, WallSide } from '../../api/layout';

export const CORNER_LABELS = ['앞-왼쪽', '앞-오른쪽', '뒤-오른쪽', '뒤-왼쪽'];

export const WALL_LABELS: Record<WallSide, string> = {
  front: '칠판 벽',
  back: '뒷벽',
  left: '왼쪽 벽',
  right: '오른쪽 벽',
};

export const WALL_COLORS: Record<WallSide, string> = {
  front: '#161b2e',
  back: '#a447b4',
  left: '#1f9d55',
  right: '#e8710a',
};

/**
 * 바닥 기준이 카메라 위치를 계산하기에 충분한지.
 * - 모서리만: 3곳 이상
 * - 모서리 + 벽선: 모서리 1곳 = 식 2개, 벽 하나의 선 = 최대 식 2개 (같은 선 위 세 번째 점부터는 정보가 없다).
 *   초점거리는 서버가 책상 크기로 맞추므로 식 6개 이상이면 된다.
 */
export function refsStatus(corners: CornerPoint[], wallPoints: WallPoint[]) {
  const nCorners = corners.filter(Boolean).length;
  if (!wallPoints.length) return { ok: nCorners >= 3, eq: nCorners * 2, need: 6, nCorners, nWall: 0 };
  const perWall = new Map<WallSide, number>();
  for (const p of wallPoints) perWall.set(p.wall, (perWall.get(p.wall) ?? 0) + 1);
  const eq = nCorners * 2 + [...perWall.values()].reduce((a, n) => a + Math.min(n, 2), 0);
  return { ok: eq >= 6, eq, need: 6, nCorners, nWall: wallPoints.length };
}

/** 모서리 4칸을 다 정했고(건너뛰기 포함) 기준이 충분한지 */
export const refsReady = (corners: CornerPoint[], wallPoints: WallPoint[]) => corners.length >= 4 && refsStatus(corners, wallPoints).ok;
