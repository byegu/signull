import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import type { CornerPoint, WallPoint, WallSide } from '../../../api/layout';
import { CORNER_LABELS, refsStatus, WALL_COLORS, WALL_LABELS } from '../../../lib/photo/refs';

/** 미니 평면도에서 모서리 위치 (칠판이 위) */
const PLAN_POS: [number, number][] = [[14, 18], [86, 18], [86, 88], [14, 88]];
const PLAN_WALL: Record<WallSide, [number, number, number, number]> = {
  front: [6, 10, 94, 10],
  back: [6, 96, 94, 96],
  left: [6, 10, 6, 96],
  right: [94, 10, 94, 96],
};
const WALLS = Object.keys(WALL_LABELS) as WallSide[];

const MAX_W = 760;
const MAX_H = 500;
/** 사진 밖으로 기준점을 끌어낼 수 있는 여백 (px) */
const PAD = 56;

interface Props {
  url: string;
  name: string;
  natural: [number, number];
  corners: CornerPoint[];
  wallPoints: WallPoint[];
  onSave(v: { corners: CornerPoint[]; wallPoints: WallPoint[] }): void;
  /** 사진 바꾸기. 실패하면 안내 문구 */
  onReplace(file: File): Promise<string | null>;
  onClose(): void;
}

/**
 * 사진 위에서 바닥 기준을 찍는 창. 좌표는 원본 픽셀로 저장한다.
 * 1단계: 바닥 모서리 4곳 (안 보이는 모서리는 건너뜀)
 * 2단계: 벽-바닥 경계선 위 점 — 교실 안에서 찍으면 모서리가 다 안 보이므로 보이는 경계선을 대신 쓴다
 */
export function FloorPointsPicker({ url, name, natural, corners, wallPoints, onSave, onReplace, onClose }: Props) {
  const [pts, setPts] = useState<CornerPoint[]>(corners);
  const [walls, setWalls] = useState<WallPoint[]>(wallPoints);
  const [wall, setWall] = useState<WallSide>('back');
  const [replaceError, setReplaceError] = useState<string | null>(null);
  const drag = useRef<{ kind: 'corner' | 'wall'; i: number } | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const cornersDone = pts.length >= 4;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      if ((e.key === 'Backspace' || (e.ctrlKey && e.key === 'z')) && (e.target as HTMLElement).tagName !== 'INPUT') {
        // 마지막에 찍은 것부터 취소 (벽선 점 → 모서리)
        if (walls.length) setWalls((w) => w.slice(0, -1));
        else setPts((p) => p.slice(0, -1));
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, walls.length]);

  // 좁은 창에서는 안내를 사진 아래로 내리고 사진을 창 폭에 맞춘다
  const narrow = window.innerWidth < 1100;
  const roomForImg = narrow ? window.innerWidth * 0.96 - 48 - PAD * 2 : Math.min(MAX_W, window.innerWidth * 0.96 - 48 - PAD * 2 - 340);
  const scale = Math.min(roomForImg / natural[0], MAX_H / natural[1]);
  const dw = natural[0] * scale;
  const dh = natural[1] * scale;
  const toImage = (e: { clientX: number; clientY: number }): [number, number] => {
    const r = stage.current!.getBoundingClientRect();
    const x = Math.min(Math.max(e.clientX - r.left - PAD, -PAD), dw + PAD) / scale;
    const y = Math.min(Math.max(e.clientY - r.top - PAD, -PAD), dh + PAD) / scale;
    return [Math.round(x), Math.round(y)];
  };

  const onDown = (e: ReactPointerEvent<SVGSVGElement>) => {
    const t = e.target as Element;
    if (t.getAttribute('data-c') !== null) drag.current = { kind: 'corner', i: Number(t.getAttribute('data-c')) };
    else if (t.getAttribute('data-w') !== null) drag.current = { kind: 'wall', i: Number(t.getAttribute('data-w')) };
    else if (!cornersDone) {
      setPts((p) => [...p, toImage(e)]);
      drag.current = { kind: 'corner', i: pts.length };
    } else {
      setWalls((w) => [...w, { wall, uv: toImage(e) }]);
      drag.current = { kind: 'wall', i: walls.length };
    }
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: ReactPointerEvent<SVGSVGElement>) => {
    const d = drag.current;
    if (!d) return;
    const p = toImage(e);
    if (d.kind === 'corner') setPts((prev) => prev.map((q, k) => (k === d.i ? p : q)));
    else setWalls((prev) => prev.map((q, k) => (k === d.i ? { ...q, uv: p } : q)));
  };
  const endDrag = () => {
    drag.current = null;
  };

  const next = !cornersDone ? pts.length : null;
  const visible = pts.filter((p): p is [number, number] => p !== null);
  const status = refsStatus(pts, walls);
  const sx = (p: [number, number]) => p[0] * scale + PAD;
  const sy = (p: [number, number]) => p[1] * scale + PAD;

  return (
    <div className="scrim" onPointerDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="photo-picker" role="dialog" aria-label="바닥 기준 지정">
        <div className="photo-picker-head">
          <div>
            <b style={{ fontSize: 18 }}>바닥 기준 지정</b>
            <span className="muted" style={{ fontSize: 12, marginLeft: 10 }}>
              {name}
            </span>
          </div>
          <span className="muted" style={{ fontSize: 12 }}>
            ⌫ 마지막 점 취소 · 점은 끌어서 조정 · Esc 닫기
          </span>
        </div>

        <div className="photo-picker-body" style={{ gridTemplateColumns: narrow ? '1fr' : `${dw + PAD * 2}px 1fr` }}>
          <div ref={stage} className="photo-stage" style={{ width: dw + PAD * 2, height: dh + PAD * 2 }}>
            <img src={url} alt="" draggable={false} style={{ left: PAD, top: PAD, width: dw, height: dh }} />
            <svg
              width={dw + PAD * 2}
              height={dh + PAD * 2}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={endDrag}
              onPointerCancel={endDrag}
              onLostPointerCapture={endDrag}
            >
              {visible.length > 1 && (
                <polyline points={visible.map((p) => `${sx(p)},${sy(p)}`).join(' ')} fill="none" stroke="#3b6fd8" strokeWidth={2} strokeDasharray="6 4" />
              )}
              {WALLS.map((wn) => {
                const ws = walls.filter((p) => p.wall === wn);
                return (
                  ws.length > 1 && (
                    <polyline key={wn} points={ws.map((p) => `${sx(p.uv)},${sy(p.uv)}`).join(' ')} fill="none" stroke={WALL_COLORS[wn]} strokeWidth={2} strokeDasharray="4 3" />
                  )
                );
              })}
              {walls.map((p, i) => (
                <rect
                  key={`w${i}`}
                  data-w={i}
                  x={sx(p.uv) - 6}
                  y={sy(p.uv) - 6}
                  width={12}
                  height={12}
                  transform={`rotate(45 ${sx(p.uv)} ${sy(p.uv)})`}
                  fill="#fff"
                  stroke={WALL_COLORS[p.wall]}
                  strokeWidth={3}
                  style={{ cursor: 'grab' }}
                />
              ))}
              {pts.map(
                (p, i) =>
                  p && (
                    <g key={i}>
                      <circle data-c={i} cx={sx(p)} cy={sy(p)} r={9} fill="#fff" stroke="#e5484d" strokeWidth={3} style={{ cursor: 'grab' }} />
                      <text x={sx(p) + 13} y={sy(p) - 10} fontSize={13} fontWeight={700} fill="#e5484d" stroke="#fff" strokeWidth={3} paintOrder="stroke" style={{ pointerEvents: 'none' }}>
                        {i + 1} {CORNER_LABELS[i]}
                      </text>
                    </g>
                  ),
              )}
            </svg>
          </div>

          <div className="fields" style={{ gap: 12 }}>
            <section className="card fields" style={{ gap: 12, padding: 18 }}>
              <p className="card-label" style={{ margin: 0 }}>
                {next !== null ? `1단계 · 모서리 ${next + 1} / 4 — ${CORNER_LABELS[next]}` : `2단계 · ${WALL_LABELS[wall]} 경계선 위를 클릭`}
              </p>
              <svg viewBox="0 0 100 100" style={{ width: '100%', height: 140 }}>
                <rect x="6" y="10" width="88" height="86" rx="2" fill="#fafafa" stroke="#9a9ea8" />
                {cornersDone && (() => {
                  const [x1, y1, x2, y2] = PLAN_WALL[wall];
                  return <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={WALL_COLORS[wall]} strokeWidth="3" className="photo-pulse" />;
                })()}
                <line x1="32" y1="6" x2="68" y2="6" stroke="#161b2e" strokeWidth="2.4" />
                <text x="50" y="4" fontSize="4" textAnchor="middle" fill="#5d6273">
                  칠판
                </text>
                {PLAN_POS.map(([x, y], i) => (
                  <g key={i}>
                    <circle
                      cx={x}
                      cy={y}
                      r={i === next ? 5 : 3.4}
                      fill={i < pts.length ? (pts[i] ? '#e5484d' : '#9a9ea8') : i === next ? '#fff' : '#d9d9d4'}
                      stroke={i === next ? '#e5484d' : 'none'}
                      strokeWidth={1.4}
                      className={i === next ? 'photo-pulse' : undefined}
                    />
                    <text x={x + (x < 50 ? 7 : -7)} y={y + 1.5} fontSize="5" textAnchor={x < 50 ? 'start' : 'end'} fill="#161b2e">
                      {i + 1}
                    </text>
                  </g>
                ))}
              </svg>

              {next !== null ? (
                <>
                  <p className="photo-guide">
                    칠판을 바라보고 <b>앞-왼쪽 → 앞-오른쪽 → 뒤-오른쪽 → 뒤-왼쪽</b> 순서로 바닥 모서리를 찍어 주세요. 안 보이면 <b>건너뛰기</b> — 다음 단계에서 벽선 점으로 대신해요.
                  </p>
                  <button type="button" className="btn btn-sm btn-block" onClick={() => setPts((p) => [...p, null])}>
                    {CORNER_LABELS[next]} 모서리 안 보임 · 건너뛰기
                  </button>
                </>
              ) : (
                <>
                  <p className="photo-guide">
                    벽과 바닥이 만나는 선 위를 벽마다 <b>떨어진 2곳</b>씩 찍어 주세요.
                  </p>
                  <div className="photo-walls">
                    {WALLS.map((wn) => {
                      const n = walls.filter((p) => p.wall === wn).length;
                      const on = wall === wn;
                      return (
                        <button
                          key={wn}
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setWall(wn)}
                          style={{ background: on ? WALL_COLORS[wn] : '#fff', color: on ? '#fff' : 'var(--ink)', borderColor: WALL_COLORS[wn] }}
                        >
                          {WALL_LABELS[wn]}
                          {n ? ` · ${n}점` : ''}
                        </button>
                      );
                    })}
                  </div>
                </>
              )}
              <p className="photo-ref" style={{ margin: 0, color: status.ok ? 'var(--green)' : 'var(--orange)' }}>
                {status.ok
                  ? '● 기준 충분'
                  : status.nWall
                    ? '● 아직 부족해요 · 다른 벽의 경계선에도 떨어진 2곳을 찍어 주세요'
                    : cornersDone
                      ? '● 보이는 벽마다 경계선 위 떨어진 2곳을 찍어 주세요'
                      : '● 모서리 3곳이 필요해요 · 안 보이는 모서리는 벽선 점으로 대신해요'}
              </p>
            </section>

            {replaceError && <p className="error-text">{replaceError}</p>}
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <label className="btn btn-sm" style={{ marginRight: 'auto' }}>
                사진 교체
                <input
                  type="file"
                  accept="image/jpeg,image/png"
                  hidden
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (file) setReplaceError(await onReplace(file));
                  }}
                />
              </label>
              <button
                type="button"
                className="btn btn-sm"
                disabled={!pts.length && !walls.length}
                onClick={() => {
                  setPts([]);
                  setWalls([]);
                }}
              >
                다시 찍기
              </button>
              <button type="button" className="btn btn-sm" onClick={onClose}>
                취소
              </button>
              <button type="button" className="btn btn-sm btn-primary" disabled={!cornersDone || !status.ok} onClick={() => onSave({ corners: pts, wallPoints: walls })}>
                저장
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
