import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type RoomLayout, type Seat } from '../../api';
import { FloorPlan } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { generateSeats, renumberSeats, round2 } from '../../lib/grid';
import { errorMessage, useAsync } from '../../lib/useAsync';

type Tool = 'select' | 'add' | 'delete';

const TOOLS: { key: Tool | 'grid' | 'renumber'; kbd: string; label: string }[] = [
  { key: 'select', kbd: 'V', label: '선택' },
  { key: 'add', kbd: 'S', label: '좌석 추가' },
  { key: 'delete', kbd: '⌫', label: '삭제' },
  { key: 'grid', kbd: 'G', label: '행·열 생성' },
  { key: 'renumber', kbd: 'R', label: '번호 정렬' },
];

const HINT: Record<Tool, string> = {
  select: '좌석을 끌어서 옮겨요. Shift 를 누르면 10 cm 단위로 맞춰요.',
  add: '평면도의 빈 곳을 누르면 좌석이 생겨요.',
  delete: '지울 좌석을 누르세요. 빈자리는 좌석을 지워서 표시해요.',
};

export function LayoutEditPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const [layout, setLayout] = useState<RoomLayout | null>(null);
  const [tool, setTool] = useState<Tool>('select');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [grid, setGrid] = useState({ rows: '4', cols: '4' });
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const l = home.data?.layout;
    if (!l) return;
    setLayout(l);
    setGrid({ rows: String(l.rows), cols: String(l.cols) });
  }, [home.data]);

  const room = home.data?.room;
  const selected = layout?.seats.find((s) => s.seatId === selectedId) ?? null;

  const updateSeats = (fn: (seats: Seat[]) => Seat[]) => {
    setLayout((l) => (l ? { ...l, seats: fn(l.seats) } : l));
    setDirty(true);
  };

  const regenerate = () => {
    if (!room || !layout) return;
    const rows = Math.trunc(Number(grid.rows));
    const cols = Math.trunc(Number(grid.cols));
    if (!(rows >= 1 && rows <= 12 && cols >= 1 && cols <= 12)) return setError('행·열은 1~12 사이로 입력해 주세요');
    if (dirty && !confirm('지금까지 옮기거나 지운 좌석이 사라져요. 다시 만들까요?')) return;
    setError(null);
    setSelectedId(null);
    setLayout({ ...layout, rows, cols, seats: generateSeats(room.widthM, room.depthM, rows, cols) });
    setDirty(true);
  };

  const renumber = () => updateSeats(renumberSeats);

  // 단축키: V S ⌫ G R
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement) return;
      const k = e.key.toLowerCase();
      if (k === 'v') setTool('select');
      else if (k === 's') setTool('add');
      else if (k === 'g') document.getElementById('grid-rows')?.focus();
      else if (k === 'r') renumber();
      else if ((k === 'backspace' || k === 'delete') && selectedId) {
        updateSeats((seats) => seats.filter((s) => s.seatId !== selectedId));
        setSelectedId(null);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const save = async () => {
    if (!layout) return;
    setBusy(true);
    setError(null);
    try {
      await api.saveLayout(layout);
      navigate('/setup/sensors');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (home.error) return <Page crumbs={['감독관', '고사실']}><p className="error-text">{home.error}</p></Page>;
  if (home.data && !home.data.layout)
    return (
      <Page crumbs={['감독관', '고사실']}>
        <SetupHead step={1} title="배치 편집" />
        <div className="card center-msg">
          고사실 정보를 먼저 입력해 주세요.
          <div style={{ marginTop: 16 }}>
            <Link to="/setup/room" className="btn btn-primary">
              고사실 정보 입력 →
            </Link>
          </div>
        </div>
      </Page>
    );
  if (!layout || !room) return <Page crumbs={['감독관', '고사실']}><p className="muted">불러오는 중…</p></Page>;

  const setSeatField = (key: 'label' | 'posXM' | 'posYM', value: string) => {
    if (!selected) return;
    updateSeats((seats) =>
      seats.map((s) => {
        if (s.seatId !== selected.seatId) return s;
        if (key === 'label') return { ...s, label: value.slice(0, 30) };
        const n = Number(value);
        if (Number.isNaN(n)) return s;
        const max = key === 'posXM' ? room.widthM : room.depthM;
        return { ...s, [key]: round2(Math.min(Math.max(n, 0), max)) };
      }),
    );
  };

  return (
    <Page crumbs={['감독관', '고사실', room.name]}>
      <SetupHead step={1} title="배치 편집" roomName={room.name} edit />
      <div className="grid-editor">
        <section className="card" style={{ padding: 20 }}>
          <p className="card-label">TOOLS</p>
          <div className="tools">
            {TOOLS.map((t) => (
              <button
                key={t.key}
                type="button"
                className={`tool ${tool === t.key ? 'active' : ''}`}
                onClick={() => {
                  if (t.key === 'grid') document.getElementById('grid-rows')?.focus();
                  else if (t.key === 'renumber') renumber();
                  else setTool(t.key);
                }}
              >
                <kbd>{t.kbd}</kbd>
                {t.label}
              </button>
            ))}
          </div>
          <p className="tool-hint">{HINT[tool]}</p>
        </section>

        <section className="card">
          <p className="card-label">
            CANVAS{' '}
            <span>
              {layout.seats.length}석 · DRAG TO MOVE · ⇧ SNAP
            </span>
          </p>
          <FloorPlan
            widthM={room.widthM}
            depthM={room.depthM}
            seats={layout.seats}
            selectedSeatId={selectedId}
            draggable={{ seat: tool === 'select' }}
            onMove={(kind, id, x, y) => {
              if (kind !== 'seat') return;
              setSelectedId(id);
              updateSeats((seats) => seats.map((s) => (s.seatId === id ? { ...s, posXM: x, posYM: y } : s)));
            }}
            onSeatClick={(id) => {
              if (tool === 'delete') {
                updateSeats((seats) => seats.filter((s) => s.seatId !== id));
                if (selectedId === id) setSelectedId(null);
              } else setSelectedId(id);
            }}
            onBackgroundClick={(x, y) => {
              if (tool === 'add') {
                const seat: Seat = { seatId: `s-new-${Date.now()}`, label: `N${layout.seats.length + 1}`, posXM: x, posYM: y, rowNo: null, colNo: null };
                updateSeats((seats) => [...seats, seat]);
                setSelectedId(seat.seatId);
              } else setSelectedId(null);
            }}
          />
        </section>

        <section className="card fields">
          <p className="card-label" style={{ margin: 0 }}>
            {selected ? `SELECTED — ${selected.label}` : 'SELECTED — 없음'}
          </p>
          {selected ? (
            <>
              <label className="field">
                번호
                <input value={selected.label} onChange={(e) => setSeatField('label', e.target.value)} />
              </label>
              <div className="row-fields">
                <label className="field">
                  X M
                  <input key={`x-${selected.seatId}-${selected.posXM}`} defaultValue={selected.posXM.toFixed(2)} onBlur={(e) => setSeatField('posXM', e.target.value)} inputMode="decimal" />
                </label>
                <label className="field">
                  Y M
                  <input key={`y-${selected.seatId}-${selected.posYM}`} defaultValue={selected.posYM.toFixed(2)} onBlur={(e) => setSeatField('posYM', e.target.value)} inputMode="decimal" />
                </label>
              </div>
            </>
          ) : (
            <p className="muted" style={{ fontSize: 13, margin: 0 }}>
              좌석을 누르면 번호와 위치를 고칠 수 있어요.
            </p>
          )}
          <hr style={{ border: 0, borderTop: '1px dashed var(--line-dash)', width: '100%', margin: '4px 0' }} />
          <p className="card-label" style={{ margin: 0 }}>
            GRID
          </p>
          <div className="row-fields">
            <label className="field">
              행
              <input id="grid-rows" value={grid.rows} onChange={(e) => setGrid({ ...grid, rows: e.target.value })} inputMode="numeric" />
            </label>
            <label className="field">
              열
              <input value={grid.cols} onChange={(e) => setGrid({ ...grid, cols: e.target.value })} inputMode="numeric" />
            </label>
          </div>
          <button type="button" className="btn btn-block" onClick={regenerate}>
            행·열로 다시 생성
          </button>
        </section>
      </div>

      <div className="actions">
        <Link to="/setup/room" className="link">
          고사실 정보 수정
        </Link>
        <div className="right">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button type="button" className="btn" onClick={() => navigate('/')}>
            취소
          </button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>
            {busy ? '저장 중…' : '저장 · 센서 연결 →'}
          </button>
        </div>
      </div>
    </Page>
  );
}
