import { useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import type { RoomLayout, Seat, SensorNode, SensorPlacement, WallSegment, Zone } from '../api';
import { CHAIR_D, CHAIR_GAP, CHAIR_W, DESK_D, DESK_FORWARD, DESK_W, round2 } from '../lib/grid';
import { visibleZones } from '../lib/zones';
import { sensorStateText, sensorTone, silentSensorCount } from '../lib/sensorTone';
import { useFloorScale } from '../lib/useFloorScale';

type DragKind = 'seat' | 'sensor' | 'zone';

export interface FloorHit {
  /** 원 안에 쓰는 숫자 (사건 번호, 또는 그 좌석에 잡힌 사건 수) */
  no: number;
  xM: number;
  yM: number;
  /** 감독관이 이미 확인한 신호. 회색으로 멈춰 있고 퍼지지 않는다 */
  quiet?: boolean;
}

interface Props {
  widthM: number;
  depthM: number;
  seats: Seat[];
  /** 좌석 책상 표시 크기 (배치의 deskWM·deskDM). 없으면 표준 크기 */
  deskWM?: number;
  deskDM?: number;
  /** 스캔한 벽 윤곽. 없으면 교실 사각형 */
  walls?: WallSegment[];
  /** 겹침 경고를 띄울 좌석 */
  alertSeatIds?: Set<string>;
  sensors?: SensorPlacement[];
  sensorNodes?: SensorNode[];
  zones?: Zone[];
  selectedSeatId?: string | null;
  /** 여러 좌석을 함께 선택 표시 (배치 편집의 삭제 선택) */
  selectedSeatIds?: ReadonlySet<string>;
  /** 끌기가 끝났을 때 (놓았거나 브라우저가 취소했을 때) */
  onMoveEnd?(): void;
  hits?: FloorHit[];
  /** 끌어서 옮길 수 있는 대상 */
  draggable?: Partial<Record<DragKind, boolean>>;
  drawing?: boolean;
  compact?: boolean;
  onMove?(kind: DragKind, id: string, xM: number, yM: number): void;
  onSeatClick?(seatId: string): void;
  onBackgroundClick?(xM: number, yM: number): void;
  onDraw?(rect: { xM: number; yM: number; wM: number; hM: number }): void;
  /** 둘레를 강조할 센서 (센서·구역 지정에서 목록과 평면도를 잇는다) */
  focusSensorId?: number | null;
  /** 센서를 누르거나 끌어 옮긴 뒤 */
  onSensorPick?(sensorNodeId: number): void;
  /** 둘레를 강조할 감지 번호 (기준선 측정에서 기기 목록과 평면도를 잇는다) */
  focusHitNo?: number | null;
}

const PAD = 0.45;

/** 배치에서 평면도에 바로 넘길 값 (책상 크기·벽·구역) */
// 수거함·감독관 위치는 어느 화면에서도 그리지 않는다 (lib/zones, S15P31B104-200)
export const layoutPlanProps = (l: RoomLayout) => ({ deskWM: l.deskWM, deskDM: l.deskDM, walls: l.walls, zones: visibleZones(l.zones) });
/** 감독관이 옮길 수 있는 구역. 나머지(문·창문·고정 구역·장애물)는 스캔 결과라 고정 */
const MOVABLE_ZONES = new Set(['collection', 'proctor', 'lectern']);

/**
 * 교실 평면도 (SVG, 단위 m). 원점은 칠판 쪽 왼쪽 모서리.
 * 벽·문·창문·고정 구역·장애물·좌석(책상+의자)·센서 표시와 드래그 이동, 사각형 그리기를 한 컴포넌트에서 처리한다.
 * 좌석 책상은 모두 같은 크기로 그리고, 위치와 각도는 좌석 값 그대로 둔다.
 */
export function FloorPlan(props: Props) {
  const { widthM, depthM, seats, sensors = [], sensorNodes = [], zones = [], hits = [], draggable = {}, compact, walls = [] } = props;
  const deskW = props.deskWM ?? DESK_W;
  const deskD = props.deskDM ?? DESK_D;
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
    if (d) props.onMoveEnd?.();
    if (d && !d.moved && d.kind === 'seat') props.onSeatClick?.(d.id);
    if (d && d.kind === 'sensor') props.onSensorPick?.(Number(d.id));
    if (!d && e.target === e.currentTarget.querySelector('.room-bg')) {
      const p = toRoom(e);
      props.onBackgroundClick?.(round2(clampX(p.x)), round2(clampY(p.y)));
    }
  };

  /** 터치가 끊기는 등 브라우저가 포인터를 취소하면 끌기·그리기를 끝낸다. 클릭으로 치지 않고 그리던 구역도 만들지 않는다 */
  const onPointerCancel = () => {
    setDraft(null);
    const d = drag.current;
    drag.current = null;
    if (d) props.onMoveEnd?.();
  };

  const dots = [];
  if (!compact) {
    for (let x = 0; x <= widthM + 0.01; x += 0.25) for (let y = 0; y <= depthM + 0.01; y += 0.25) dots.push(<circle key={`${x}-${y}`} cx={x} cy={y} r={0.012} className="dots" />);
  }

  const nodeById = new Map(sensorNodes.map((n) => [n.sensorNodeId, n]));
  // 화면 1px 당 m (--mpp). 글자·칠판 선의 화면 최소 크기에 쓴다 (S15P31B104-206)
  const scaleStyle = useFloorScale(svgRef, widthM + PAD * 2, depthM + PAD * 2);
  // 센서가 모두 응답 없으면 센서마다 "응답 없음"을 달지 않는다. 범례 아래 한 줄(SensorLegend)로 알린다
  const allSilent = silentSensorCount(sensors, sensorNodes) !== null;

  return (
    <svg
      ref={svgRef}
      className={`floor ${props.drawing ? 'drawing' : ''}`}
      viewBox={`${-PAD} ${-PAD} ${widthM + PAD * 2} ${depthM + PAD * 2}`}
      style={scaleStyle}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
      role="img"
      aria-label={`교실 평면도 ${widthM} × ${depthM} m, 좌석 ${seats.length}개`}
    >
      <rect className="room-bg" x={-PAD} y={-PAD} width={widthM + PAD * 2} height={depthM + PAD * 2} fill="transparent" />
      {/* 교실 바닥. 기본은 안 보이고, 테두리를 줄인 화면(.room-view)에서만 흰 바닥으로 칠한다 (S15P31B104-206) */}
      <rect className="room-floor" x={0} y={0} width={widthM} height={depthM} pointerEvents="none" />
      {/* 고정 구역 빗금 (.room-view 화면에서만 쓴다) */}
      <defs>
        <pattern id="floor-hatch" width={0.12} height={0.12} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1={0} y1={0} x2={0} y2={0.12} className="floor-hatch-line" />
        </pattern>
      </defs>
      {dots}
      {walls.length > 0 ? (
        walls.map((w, i) => <line key={i} className="wall-line" x1={w.x1} y1={w.y1} x2={w.x2} y2={w.y2} />)
      ) : (
        <rect x={0} y={0} width={widthM} height={depthM} fill="none" stroke="#d6d8de" strokeWidth={0.02} pointerEvents="none" />
      )}
      <line className="board" x1={widthM * 0.3} x2={widthM * 0.7} y1={0.06} y2={0.06} />
      {/* 칠판 이름. 기본은 숨기고 .room-view 화면에서만 보인다 (S15P31B104-206) */}
      <text className="board-label" x={widthM / 2} y={0.06} dy="1.3em" textAnchor="middle">
        칠판
      </text>

      {zones.map((z) => {
        if (z.zoneType === 'door' || z.zoneType === 'window') {
          // 벽 위의 선분: 긴 쪽 방향으로 선을 긋는다
          const horizontal = z.wM >= z.hM;
          return (
            <line
              key={z.zoneId}
              className={z.zoneType}
              x1={z.xM}
              y1={z.yM + (horizontal ? z.hM / 2 : 0)}
              x2={horizontal ? z.xM + z.wM : z.xM + z.wM / 2}
              y2={horizontal ? z.yM + z.hM / 2 : z.yM + z.hM}
            />
          );
        }
        if (z.zoneType === 'fixed' || z.zoneType === 'obstacle') {
          return (
            <g key={z.zoneId} className={z.zoneType}>
              <rect x={z.xM} y={z.yM} width={z.wM} height={z.hM} rx={0.04} />
              {!compact && (
                <text x={z.xM + z.wM / 2} y={z.yM + z.hM / 2 + 0.05} textAnchor="middle">
                  {z.zoneType === 'fixed' ? '고정' : z.label}
                </text>
              )}
            </g>
          );
        }
        const grab = draggable.zone && MOVABLE_ZONES.has(z.zoneType);
        return z.zoneType === 'proctor' ? (
          <g key={z.zoneId} className={`proctor ${grab ? 'grab' : ''}`} onPointerDown={grab ? startDrag('zone', z.zoneId, z.xM, z.yM) : undefined}>
            <rect x={z.xM} y={z.yM} width={z.wM} height={z.hM} rx={z.hM / 2} />
            <text x={z.xM + z.wM / 2} y={z.yM + z.hM / 2 + 0.045} textAnchor="middle">
              PROCTOR
            </text>
          </g>
        ) : (
          <g key={z.zoneId} className={`zone ${grab ? 'grab' : ''}`} onPointerDown={grab ? startDrag('zone', z.zoneId, z.xM, z.yM) : undefined}>
            <rect x={z.xM} y={z.yM} width={z.wM} height={z.hM} rx={0.06} />
            <text x={z.xM + z.wM / 2} y={z.yM + z.hM / 2 + 0.05} textAnchor="middle">
              {z.label ?? '구역'}
            </text>
          </g>
        );
      })}

      {seats.map((s) => (
        <g
          key={s.seatId}
          className={`seat ${s.seatId === props.selectedSeatId || props.selectedSeatIds?.has(s.seatId) ? 'selected' : ''} ${props.alertSeatIds?.has(s.seatId) ? 'alert' : ''} ${draggable.seat ? 'draggable' : ''}`}
          onPointerDown={draggable.seat ? startDrag('seat', s.seatId, s.posXM, s.posYM) : undefined}
          onClick={!draggable.seat && props.onSeatClick ? () => props.onSeatClick!(s.seatId) : undefined}
        >
          <g transform={s.rotDeg ? `rotate(${s.rotDeg} ${s.posXM} ${s.posYM})` : undefined}>
            {/* 좌석 좌표는 책상+의자 세트 중심. 책상은 앞쪽, 의자는 뒤쪽(칠판 반대편) */}
            <rect className="chair" x={s.posXM - CHAIR_W / 2} y={s.posYM - DESK_FORWARD + deskD / 2 + CHAIR_GAP} width={CHAIR_W} height={CHAIR_D} rx={0.06} />
            <rect className="desk" x={s.posXM - deskW / 2} y={s.posYM - DESK_FORWARD - deskD / 2} width={deskW} height={deskD} rx={0.04} />
          </g>
          {!compact && (
            <text x={s.posXM} y={s.posYM - DESK_FORWARD + 0.06} textAnchor="middle">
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
          <g
            key={p.sensorNodeId}
            className={`sensor ${draggable.sensor ? 'grab' : ''}`}
            // 옮길 수 없는 화면에서는 센서 표시가 아래 좌석 클릭·끌기를 막지 않게 한다
            style={draggable.sensor ? undefined : { pointerEvents: 'none' }}
            // 연결 상태별 모양은 index.css 의 .sensor[data-tone] (S15P31B104-206)
            data-tone={sensorTone(node) ?? undefined}
            onPointerDown={startDrag('sensor', String(p.sensorNodeId), p.posXM, p.posYM)}
          >
            {!compact && <circle className="sensor-ring" cx={p.posXM} cy={p.posYM} r={0.26} />}
            <circle className={`sensor-dot ${node && node.status !== 'online' ? 'offline' : ''}`} cx={p.posXM} cy={p.posYM} r={compact ? 0.09 : 0.08} />
            {!compact && (
              <text x={p.posXM + (leftSide ? 0.34 : -0.34)} y={p.posYM + 0.06} textAnchor={leftSide ? 'start' : 'end'}>
                {name}
              </text>
            )}
            {!compact && sensorStateText(node) && !(allSilent && sensorTone(node) === 'offline') && (
              // 이름 바로 아래 줄. 글자가 커져도 겹치지 않게 글자 크기(em)만큼 내린다
              <text className="sensor-state" x={p.posXM + (leftSide ? 0.34 : -0.34)} y={p.posYM + 0.06} dy="1.25em" textAnchor={leftSide ? 'start' : 'end'}>
                {sensorStateText(node)}
              </text>
            )}
          </g>
        );
      })}
      {/* 목록에서 고르거나 가리킨 센서 둘레. 끌기·클릭을 가리지 않는다 */}
      {sensors
        .filter((p) => p.sensorNodeId === props.focusSensorId)
        .map((p) => (
          <circle key="sensor-focus" className="sensor-focus" cx={p.posXM} cy={p.posYM} r={0.34} pointerEvents="none" />
        ))}

      {hits.map((h) => (
        // 숫자는 좌석별 사건 수라 겹칠 수 있어 위치로 구분한다
        <g key={`${h.xM}:${h.yM}`} className={`hit-mark${h.quiet ? ' quiet' : ''}`}>
          {/* 신호가 원에서 바깥으로 퍼져 나간다. 두 고리를 반 박자 어긋나게. 확인한 신호는 퍼지지 않는다 */}
          {!h.quiet && <circle className="hit-wave" cx={h.xM} cy={h.yM} r={0.5} />}
          {!h.quiet && <circle className="hit-wave hit-wave-late" cx={h.xM} cy={h.yM} r={0.5} />}
          <circle className="hit" cx={h.xM} cy={h.yM} r={0.5} />
          <circle className="hit-dot" cx={h.xM} cy={h.yM} r={0.15} />
          <text className="hit-no" x={h.xM} y={h.yM + 0.055} textAnchor="middle">
            {h.no}
          </text>
        </g>
      ))}
      {/* 목록에서 가리킨 감지 번호 둘레 */}
      {hits
        .filter((h) => h.no === props.focusHitNo)
        .map((h) => (
          <circle key="hit-focus" className="hit-focus" cx={h.xM} cy={h.yM} r={0.62} pointerEvents="none" />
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

    </svg>
  );
}
