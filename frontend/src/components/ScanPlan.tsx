import { useRef } from 'react';
import type { Front, PlanObject, Pt, TwinDraft } from '../lib/scan';
import { round2 } from '../lib/grid';

interface Props {
  draft: TwinDraft;
  selectedId?: string | null;
  /** 물체 추가 모드면 배경 클릭이 추가가 된다 */
  adding?: boolean;
  onObjectClick?(id: string): void;
  onWallClick?(side: Front): void;
  onBackgroundClick?(xM: number, yM: number): void;
}

const PAD = 0.5;
/** y 가 이 안쪽인 벽은 칠판 쪽 벽으로 강조 (m) */
const FRONT_WALL_EPS = 0.2;

const points = (corners: Pt[]) => corners.map((p) => p.join(',')).join(' ');

/**
 * 스캔 확인용 평면도 (SVG, 단위 m). 원점은 칠판 쪽 왼쪽 모서리.
 * 벽·문·창문과 스캔 물체를 역할별로 그리고, 벽 클릭(칠판 지정)·물체 클릭(선택)·배경 클릭(추가)을 알린다.
 * 고치는 화면이라 물체는 스캔이 잰 크기·각도 그대로 그린다. 책상 크기 통일은 확정한 뒤 배치에 적용된다.
 */
export function ScanPlan({ draft, selectedId, adding, onObjectClick, onWallClick, onBackgroundClick }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const { widthM, depthM } = draft.room;
  const { walls, doors, windows, objects } = draft.plan;
  const seatLabel = new Map(draft.seats.map((s) => [s.sourceObjectId, s.label]));
  // 의자 → 나머지 → 좌석 순으로 그려서 좌석 번호가 가려지지 않게 한다
  const layer = (o: PlanObject) => (o.role === 'seat' ? 2 : o.category === 'chair' ? 0 : 1);
  const ordered = [...objects].sort((a, b) => layer(a) - layer(b));

  const toRoom = (e: { clientX: number; clientY: number }) => {
    const svg = svgRef.current!;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const p = pt.matrixTransform(svg.getScreenCTM()!.inverse());
    return { x: round2(Math.min(Math.max(p.x, 0), widthM)), y: round2(Math.min(Math.max(p.y, 0), depthM)) };
  };

  return (
    <svg
      ref={svgRef}
      className={`floor scan-plan ${adding ? 'adding' : ''}`}
      viewBox={`${-PAD} ${-PAD - 0.3} ${widthM + PAD * 2} ${depthM + PAD * 2 + 0.3}`}
      role="img"
      aria-label={`스캔 평면도 ${widthM} × ${depthM} m, 좌석 ${draft.seats.length}개`}
      onClick={(e) => {
        const p = toRoom(e);
        onBackgroundClick?.(p.x, p.y);
      }}
    >
      <rect
        className="room-bg"
        x={-PAD}
        y={-PAD - 0.3}
        width={widthM + PAD * 2}
        height={depthM + PAD * 2 + 0.3}
        fill="transparent"
      />
      <text className="front-label" x={widthM / 2} y={-PAD + 0.02} textAnchor="middle">
        칠판 쪽 (FRONT)
      </text>

      {draft.zones
        .filter((z) => z.zoneType === 'fixed')
        .map((z) => (
          <rect key={z.zoneId} className="fixed-zone" x={z.xM} y={z.yM} width={z.wM} height={z.hM} rx={0.05} />
        ))}

      {ordered.map((o) => (
        <g
          key={o.id}
          className={`obj ${o.category} role-${o.role} ${o.auto ? 'auto' : ''} ${o.confidence === 'low' ? 'low' : ''} ${o.id === selectedId ? 'selected' : ''}`}
          onClick={(e) => {
            if (adding) return;
            e.stopPropagation();
            onObjectClick?.(o.id);
          }}
        >
          <polygon points={points(o.corners)} />
          {seatLabel.has(o.id) && (
            <text x={o.cx} y={o.cy + 0.06} textAnchor="middle">
              {seatLabel.get(o.id)}
            </text>
          )}
          {o.confidence === 'low' && o.category !== 'chair' && !seatLabel.has(o.id) && (
            <text className="low-mark" x={o.cx} y={o.cy + 0.06} textAnchor="middle">
              ?
            </text>
          )}
        </g>
      ))}

      {walls.map((w) => {
        const front = Math.max(w.a[1], w.b[1]) < FRONT_WALL_EPS;
        return (
          <line
            key={w.id}
            className={`wall ${front ? 'front' : ''}`}
            x1={w.a[0]}
            y1={w.a[1]}
            x2={w.b[0]}
            y2={w.b[1]}
            onClick={(e) => {
              if (adding) return;
              e.stopPropagation();
              onWallClick?.(w.side);
            }}
          >
            <title>{front ? '칠판 쪽 벽' : '눌러서 칠판 쪽으로 지정'}</title>
          </line>
        );
      })}
      {windows.map((w) => (
        <line key={w.id} className="window" x1={w.a[0]} y1={w.a[1]} x2={w.b[0]} y2={w.b[1]} />
      ))}
      {doors.map((w) => (
        <line key={w.id} className="door" x1={w.a[0]} y1={w.a[1]} x2={w.b[0]} y2={w.b[1]} />
      ))}

      {draft.sensors.map((s) => (
        <g key={s.sensorNodeId} className="sensor">
          <circle className="sensor-ring" cx={s.posXM} cy={s.posYM} r={0.2} />
          <circle className="sensor-dot" cx={s.posXM} cy={s.posYM} r={0.07} />
          <text x={s.posXM} y={s.posYM - 0.26} textAnchor="middle">
            S{s.sensorNodeId}
          </text>
        </g>
      ))}
    </svg>
  );
}
