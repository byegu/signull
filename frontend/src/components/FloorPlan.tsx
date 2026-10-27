import { useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import type { Seat, SensorNode, SensorPlacement, Zone } from '../api';
import { DESK_D, DESK_W, round2 } from '../lib/grid';

type DragKind = 'seat' | 'sensor' | 'zone';

export interface FloorHit {
  no: number;
  xM: number;
  yM: number;
}

interface Props {
  widthM: number;
  depthM: number;
  seats: Seat[];
  sensors?: SensorPlacement[];
  sensorNodes?: SensorNode[];
  zones?: Zone[];
  selectedSeatId?: string | null;
  hits?: FloorHit[];
  /** 끌어서 옮길 수 있는 대상 */
  draggable?: Partial<Record<DragKind, boolean>>;
  drawing?: boolean;
  compact?: boolean;
  onMove?(kind: DragKind, id: string, xM: number, yM: number): void;
  onSeatClick?(seatId: string): void;
  onBackgroundClick?(xM: number, yM: number): void;
  onDraw?(rect: { xM: number; yM: number; wM: number; hM: number }): void;
}

const PAD = 0.45;

/**
 * 교실 평면도 (SVG, 단위 m). 원점은 칠판 쪽 왼쪽 모서리.
 * 좌석·센서·구역 표시와 드래그 이동, 사각형 그리기를 한 컴포넌트에서 처리한다.
 */
export function FloorPlan(props: Props) {
  const { widthM, depthM, seats, sensors = [], sensorNodes = [], zones = [], hits = [], draggable = {}, compact } = props;
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<{ kind: DragKind; id: string; dx: number; dy: number; moved: boolean } | null>(null);
  const [draft, setDraft] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);

  const toRoom = (e: { clientX: number; clientY: number }) => {
    const svg = svgRef.current!;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const p = pt.matrixTransform(svg.getScreenCTM()!.inverse());
    return { x: p.x, y: p.y };
  };

  const clampX = (v: number) => Math.min(Math.max(v, 0), widthM);
  const clampY = (v: number) => Math.min(Math.max(v, 0), depthM);
  const snap = (v: number, shift: boolean) => (shift ? Math.round(v * 10) / 10 : round2(v));

  const startDrag = (kind: DragKind, id: string, x: number, y: number) => (e: ReactPointerEvent) => {
    if (!draggable[kind] || props.drawing) return;
    e.stopPropagation();
    const p = toRoom(e);
    drag.current = { kind, id, dx: p.x - x, dy: p.y - y, moved: false };
    svgRef.current?.setPointerCapture(e.pointerId);
  };

  const onPointerDown = (e: ReactPointerEvent) => {
    if (!props.drawing) return;
    const p = toRoom(e);
    setDraft({ x0: clampX(p.x), y0: clampY(p.y), x1: clampX(p.x), y1: clampY(p.y) });
    svgRef.current?.setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: ReactPointerEvent) => {
    const p = toRoom(e);
    if (draft) {
      setDraft({ ...draft, x1: clampX(p.x), y1: clampY(p.y) });
      return;
    }
    const d = drag.current;
    if (!d) return;
    d.moved = true;
    props.onMove?.(d.kind, d.id, snap(clampX(p.x - d.dx), e.shiftKey), snap(clampY(p.y - d.dy), e.shiftKey));
  };

  const onPointerUp = (e: ReactPointerEvent) => {
    if (draft) {
      const xM = round2(Math.min(draft.x0, draft.x1));
      const yM = round2(Math.min(draft.y0, draft.y1));
      const wM = round2(Math.abs(draft.x1 - draft.x0));
      const hM = round2(Math.abs(draft.y1 - draft.y0));
      setDraft(null);
      if (wM >= 0.2 && hM >= 0.2) props.onDraw?.({ xM, yM, wM, hM });
      return;
    }
    const d = drag.current;
    drag.current = null;
    if (d && !d.moved && d.kind === 'seat') props.onSeatClick?.(d.id);
    if (!d && e.target === e.currentTarget.querySelector('.room-bg')) {
      const p = toRoom(e);
      props.onBackgroundClick?.(round2(clampX(p.x)), round2(clampY(p.y)));
    }
  };

  const dots = [];
  if (!compact) {
    for (let x = 0; x <= widthM + 0.01; x += 0.25) for (let y = 0; y <= depthM + 0.01; y += 0.25) dots.push(<circle key={`${x}-${y}`} cx={x} cy={y} r={0.012} className="dots" />);
  }

  const nodeById = new Map(sensorNodes.map((n) => [n.sensorNodeId, n]));

  return (
    <svg
      ref={svgRef}
      className={`floor ${props.drawing ? 'drawing' : ''}`}
      viewBox={`${-PAD} ${-PAD} ${widthM + PAD * 2} ${depthM + PAD * 2}`}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      role="img"
      aria-label={`교실 평면도 ${widthM} × ${depthM} m, 좌석 ${seats.length}개`}
    >
      <rect className="room-bg" x={-PAD} y={-PAD} width={widthM + PAD * 2} height={depthM + PAD * 2} fill="transparent" />
      {dots}
      <line className="board" x1={widthM * 0.3} x2={widthM * 0.7} y1={0} y2={0} />

      {zones.map((z) =>
        z.zoneType === 'proctor' ? (
          <g key={z.zoneId} className={`proctor ${draggable.zone ? 'grab' : ''}`} onPointerDown={startDrag('zone', z.zoneId, z.xM, z.yM)}>
            <rect x={z.xM} y={z.yM} width={z.wM} height={z.hM} rx={z.hM / 2} />
            <text x={z.xM + z.wM / 2} y={z.yM + z.hM / 2 + 0.045} textAnchor="middle">
              PROCTOR
            </text>
          </g>
        ) : (
          <g key={z.zoneId} className={`zone ${draggable.zone ? 'grab' : ''}`} onPointerDown={startDrag('zone', z.zoneId, z.xM, z.yM)}>
            <rect x={z.xM} y={z.yM} width={z.wM} height={z.hM} rx={0.06} />
            <text x={z.xM + z.wM / 2} y={z.yM + z.hM / 2 + 0.05} textAnchor="middle">
              {z.label ?? '구역'}
            </text>
          </g>
        ),
      )}

      {seats.map((s) => (
        <g
          key={s.seatId}
          className={`seat ${s.seatId === props.selectedSeatId ? 'selected' : ''} ${draggable.seat ? 'draggable' : ''}`}
          onPointerDown={draggable.seat ? startDrag('seat', s.seatId, s.posXM, s.posYM) : undefined}
          onClick={!draggable.seat && props.onSeatClick ? () => props.onSeatClick!(s.seatId) : undefined}
        >
          <rect x={s.posXM - DESK_W / 2} y={s.posYM - DESK_D / 2} width={DESK_W} height={DESK_D} rx={0.05} />
          {!compact && (
            <text x={s.posXM - DESK_W / 2 + 0.08} y={s.posYM - DESK_D / 2 + 0.2}>
              {s.label}
            </text>
          )}
        </g>
      ))}

      {sensors.map((p) => {
        const node = nodeById.get(p.sensorNodeId);
        const name = node?.name ?? `S${p.anchorNo}`;
        const leftSide = p.posXM < widthM / 2;
        return (
          <g key={p.sensorNodeId} className={`sensor ${draggable.sensor ? 'grab' : ''}`} onPointerDown={startDrag('sensor', String(p.sensorNodeId), p.posXM, p.posYM)}>
            {!compact && <circle className="sensor-ring" cx={p.posXM} cy={p.posYM} r={0.26} />}
            <circle className={`sensor-dot ${node && node.status !== 'online' ? 'offline' : ''}`} cx={p.posXM} cy={p.posYM} r={compact ? 0.09 : 0.08} />
            {!compact && (
              <text x={p.posXM + (leftSide ? 0.34 : -0.34)} y={p.posYM + 0.06} textAnchor={leftSide ? 'start' : 'end'}>
                {name}
              </text>
            )}
          </g>
        );
      })}

      {hits.map((h) => (
        <g key={h.no}>
          <circle className="hit" cx={h.xM} cy={h.yM} r={0.5} />
          <circle className="hit-dot" cx={h.xM} cy={h.yM} r={0.15} />
          <text className="hit-no" x={h.xM} y={h.yM + 0.055} textAnchor="middle">
            {h.no}
          </text>
        </g>
      ))}

      {draft && (
        <rect
          x={Math.min(draft.x0, draft.x1)}
          y={Math.min(draft.y0, draft.y1)}
          width={Math.abs(draft.x1 - draft.x0)}
          height={Math.abs(draft.y1 - draft.y0)}
          fill="rgba(232,113,10,.12)"
          stroke="#a5571b"
          strokeWidth={0.03}
          strokeDasharray="0.08 0.06"
        />
      )}
      <rect x={0} y={0} width={widthM} height={depthM} fill="none" stroke="#d6d8de" strokeWidth={0.02} pointerEvents="none" />
    </svg>
  );
}
