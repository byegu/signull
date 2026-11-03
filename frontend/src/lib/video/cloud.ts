import type { VideoCloud } from '../../api/layout';

/**
 * 영상 분석 3D 점군 풀기. 서버(ai/layout-api video.room_cloud)는 교실 좌표 int16 mm(x 오른쪽, y 뒤쪽, z 위)와
 * uint8 RGB 를 base64 로 보낸다. three.js 에 바로 넣을 수 있게 장면 좌표(교실 가운데가 원점, y 가 위)로 바꾼다.
 * 장면 좌표는 3D 교실 보기(components/Room3D)와 같다: (x - w/2, z, y - d/2)
 */
export function decodeCloud(cloud: VideoCloud, widthM: number, depthM: number) {
  const pos = new Int16Array(bytes(cloud.positions).buffer);
  const rgb = bytes(cloud.colors);
  const n = Math.min(cloud.count, pos.length / 3, rgb.length / 3);
  const positions = new Float32Array(n * 3);
  const colors = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    positions[i * 3] = pos[i * 3] / 1000 - widthM / 2;
    positions[i * 3 + 1] = pos[i * 3 + 2] / 1000;
    positions[i * 3 + 2] = pos[i * 3 + 1] / 1000 - depthM / 2;
    for (let k = 0; k < 3; k++) colors[i * 3 + k] = rgb[i * 3 + k] / 255;
  }
  return { positions, colors, count: n };
}

/**
 * 높이(장면 y) 낮은 순으로 다시 늘어놓는다 → 앞쪽 n 개만 그리면(drawRange) 그 높이 아래 점만 보인다.
 * 돌려주는 below(h) = 높이 h 아래 점 수
 */
export function sortByHeight(c: { positions: Float32Array; colors: Float32Array; count: number }) {
  const order = Array.from({ length: c.count }, (_, i) => i).sort((a, b) => c.positions[a * 3 + 1] - c.positions[b * 3 + 1]);
  const positions = new Float32Array(c.count * 3);
  const colors = new Float32Array(c.count * 3);
  order.forEach((src, i) => {
    positions.set(c.positions.subarray(src * 3, src * 3 + 3), i * 3);
    colors.set(c.colors.subarray(src * 3, src * 3 + 3), i * 3);
  });
  const below = (h: number) => {
    let lo = 0;
    let hi = c.count;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (positions[mid * 3 + 1] < h) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  };
  return { positions, colors, count: c.count, below };
}

function bytes(b64: string): Uint8Array {
  const s = atob(b64);
  // Int16Array 로 볼 수 있게 짝수 길이·새 버퍼로 만든다
  const out = new Uint8Array(s.length + (s.length % 2));
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}
