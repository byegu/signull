import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type RoomLayout, type Seat } from '../../api';
import { FloorPlan, layoutPlanProps } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { renumberSeats, round2, seatConflicts } from '../../lib/grid';
import { errorMessage, useAsync } from '../../lib/useAsync';

type Tool = 'select' | 'add' | 'delete';

const TOOLS: { key: Tool | 'renumber'; kbd: string; label: string }[] = [
  { key: 'select', kbd: 'V', label: '선택' },
  { key: 'add', kbd: 'S', label: '좌석 추가' },
  { key: 'delete', kbd: '⌫', label: '삭제' },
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
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const l = home.data?.layout;
    if (!l) return;
    setLayout(l);
  }, [home.data]);

  const room = home.data?.room;
  const selected = layout?.seats.find((s) => s.seatId === selectedId) ?? null;

  const updateSeats = (fn: (seats: Seat[]) => Seat[]) => {
    setLayout((l) => (l ? { ...l, seats: fn(l.seats) } : l));
  };

  // 다른 책상이나 고정 구역·장애물과 겹치는 좌석
  const conflicts = useMemo(
    () => (layout ? seatConflicts(layout.seats, layout.zones, layout.deskWM, layout.deskDM) : new Set<string>()),
    [layout],
  );

  const renumber = () => updateSeats((seats) => renumberSeats(seats, layout?.deskDM));

  // 단축키: V S ⌫ R
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement) return;
      const k = e.key.toLowerCase();
      if (k === 'v') setTool('select');
      else if (k === 's') setTool('add');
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
        <SetupHead step={1} title="배치 편집" done={0} />
        <div className="card center-msg">
          고사실 스캔을 먼저 올려 주세요.
          <div style={{ marginTop: 16 }}>
            <Link to="/setup/room" className="btn btn-primary">
              고사실 스캔 가져오기 →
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
                  if (t.key === 'renumber') renumber();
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
            {...layoutPlanProps(layout)}
            // 감독관·수거함은 04 센서·구역에서 다룬다. 여기는 스캔 구역(문·창문·고정·장애물)만
            zones={layout.zones.filter((z) => z.zoneType !== 'collection' && z.zoneType !== 'proctor')}
            // 센서는 위치만 보여 준다 (옮기기는 04 센서·구역)
            sensors={layout.sensors}
            sensorNodes={home.data?.sensors}
            alertSeatIds={conflicts}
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
                const seat: Seat = { seatId: `s-new-${Date.now()}`, label: `N${layout.seats.length + 1}`, posXM: x, posYM: y, rowNo: null, colNo: null, rotDeg: 0 };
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
          {conflicts.size > 0 && (
            <p className="warn-box">
              좌석 {conflicts.size}개가 다른 책상이나 고정 구역·장애물과 겹쳐요. 빨간 좌석을 옮기거나 지워 주세요.
            </p>
          )}
          <hr style={{ border: 0, borderTop: '1px dashed var(--line-dash)', width: '100%', margin: '4px 0' }} />
          <p className="card-label" style={{ margin: 0 }}>
            SCAN
          </p>
          <p className="muted" style={{ fontSize: 13, margin: 0, lineHeight: 1.6 }}>
            {room.widthM} × {room.depthM} m · 책상 {layout.deskWM} × {layout.deskDM} m
            <br />
            칠판 방향이나 잘못 잡힌 물체는 스캔 확인 화면에서 고쳐요.
            {layout.sensors.length > 0 && (
              <>
                <br />
                파란 점은 센서 {layout.sensors.length}개예요. 위치는 04 센서·구역에서 옮겨요.
              </>
            )}
          </p>
          <Link to="/setup/room" className="btn btn-block">
            스캔에서 다시 수정
          </Link>
        </section>
      </div>

      <div className="actions">
        <Link to="/setup/room" className="link">
          스캔 다시 올리기
        </Link>
        <div className="right">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button
            type="button"
            className="btn"
            onClick={() => {
              // 고친 게 있으면 저장하지 않고 나가는지 한 번 묻는다
              if (layout !== home.data?.layout && !confirm('저장하지 않은 변경이 있어요. 취소하고 나갈까요?')) return;
              navigate('/');
            }}
          >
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
