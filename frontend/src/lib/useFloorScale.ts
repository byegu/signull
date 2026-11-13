import { useEffect, useState, type CSSProperties, type RefObject } from 'react';

/**
 * 평면도(SVG, 단위 m)가 화면에서 1px 에 몇 m 인지 재서 CSS 변수 --mpp 로 넘긴다 (S15P31B104-206).
 * 글자·선 굵기를 미터로만 정하면 교실이 크거나 화면이 좁을 때 5~6px 까지 작아져서,
 * CSS 에서 max(미터 크기, calc(var(--mpp) * 11px)) 로 화면 최소 크기를 보장한다.
 * viewBox 는 기본 preserveAspectRatio(meet) 라 가로·세로 중 작은 쪽 배율로 그려진다.
 */
export function useFloorScale(svgRef: RefObject<SVGSVGElement | null>, viewW: number, viewH: number): CSSProperties | undefined {
  const [mpp, setMpp] = useState<number | null>(null);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg || typeof ResizeObserver === 'undefined') return;
    const measure = () => {
      const r = svg.getBoundingClientRect();
      const k = Math.min(r.width / viewW, r.height / viewH);
      setMpp(k > 0 && Number.isFinite(k) ? Math.round((1 / k) * 10000) / 10000 : null);
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(svg);
    return () => ro.disconnect();
  }, [svgRef, viewW, viewH]);

  return mpp ? ({ '--mpp': mpp } as CSSProperties) : undefined;
}
