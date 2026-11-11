import { useEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api, type RoomLayout, type Seat } from '../../api';
import { useAuth } from '../../app/authContext';
import { isServerProctor, loadProctorWorkspace, saveProctorLayout, type ProctorWorkspace } from '../../api/service';
import { proctorHome } from '../../api/proctorHome';
import { FloorPlan, layoutPlanProps } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { Modal } from '../../components/ui';
import { useUnsavedChangesGuard } from '../../components/UnsavedChangesGuard';
import { areSeatsChanged } from '../../lib/layoutChanges';
import { renumberSeats, round2, seatConflicts } from '../../lib/grid';
import { afterLayoutSave, type AfterLayoutSave } from '../../lib/setupProgress';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './layout.css';

type Tool = 'select' | 'add' | 'delete';

const TOOLS: { key: Tool | 'renumber'; kbd: string; label: string }[] = [
  { key: 'select', kbd: 'V', label: '선택 · 이동' },
  { key: 'add', kbd: 'S', label: '좌석 추가' },
  { key: 'delete', kbd: '⌫', label: '삭제' },
  { key: 'renumber', kbd: 'R', label: '번호 정렬' },
];

const HINT: Record<Tool, string> = {
  select: '좌석을 끌어서 옮겨요. Shift 를 누르면 10 cm 단위로 맞춰요.',
  add: '평면도의 빈 곳을 누르면 좌석이 생겨요.',
  delete: '삭제할 자리를 선택해 주세요. 다시 누르면 선택이 해제돼요.',
};

export function LayoutEditPage() {
  const [params] = useSearchParams();
  const roomId = params.get('room') || undefined;
  return <LayoutEditor key={roomId ?? 'default'} selectedRoomId={roomId} />;
}
function LayoutEditor({ selectedRoomId }: { selectedRoomId?: string }) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const managed = isServerProctor(user);
  const home = useAsync(() => managed ? loadProctorWorkspace(selectedRoomId) : api.getHome());
  const [layout, setLayout] = useState<RoomLayout | null>(null);
  // 끌기 한 번·좌석 번호 입력 한 번을 실행 취소 한 단계로 묶는다
  const moving = useRef(false);
  const labelStart = useRef<RoomLayout | null>(null);
  const [tool, setTool] = useState<Tool>('select');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [deleteIds, setDeleteIds] = useState<Set<string>>(new Set());
  const [history, setHistory] = useState<RoomLayout[]>([]);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [baseline, setBaseline] = useState<RoomLayout | null>(null);
  const [coordinateDraftChanged, setCoordinateDraftChanged] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // 저장 뒤 안내 모달. next 는 저장 뒤 다시 읽은 상태로 정한 이어갈 곳 (못 읽었으면 unknown)
  const [saved, setSaved] = useState<{ firstRegistration: boolean; next: AfterLayoutSave } | null>(null);
  const savedNext = saved?.next.status === 'continue' ? saved.next.nextPath : null;

  useEffect(() => {
    const l = home.data?.layout;
    if (!l) return;
    setLayout(l);
    setBaseline(l);
  }, [home.data]);

  const dirty = !!layout && !!baseline && areSeatsChanged(baseline.seats, layout.seats);
  const guard = useUnsavedChangesGuard(dirty || coordinateDraftChanged, busy, 'layout-confirm');

  const room = home.data?.room;
  const selected = layout?.seats.find((s) => s.seatId === selectedId) ?? null;

  const updateSeats = (fn: (seats: Seat[]) => Seat[], record = true) => {
    if (!layout || busy) return;
    if (record) setHistory((items) => [...items.slice(-49), layout]);
    setLayout({ ...layout, seats: fn(layout.seats) });
    setNotice('변경사항을 저장해 주세요.');
  };

  // 다른 책상이나 고정 구역·장애물과 겹치는 좌석
  const conflicts = useMemo(
    () => (layout ? seatConflicts(layout.seats, layout.zones, layout.deskWM, layout.deskDM) : new Set<string>()),
    [layout],
  );

  const renumber = () => updateSeats((seats) => renumberSeats(seats, layout?.deskDM));

  const undo = () => {
    if (busy || history.length === 0) return;
    setLayout(history[history.length - 1]);
    setHistory((items) => items.slice(0, -1));
    setSelectedId(null);
    setDeleteIds(new Set());
    setNotice('이전 편집 상태로 되돌렸어요.');
  };
  const changeTool = (nextTool: Tool) => {
    setTool(nextTool);
    setDeleteIds(new Set());
    setSelectedId(null);
  };
  const requestLeave = (path: string) => {
    if (busy) return;
    navigate(path);
  };
  const deleteSelected = () => {
    const count = deleteIds.size;
    updateSeats((seats) => seats.filter((seat) => !deleteIds.has(seat.seatId)));
    setDeleteIds(new Set());
    setSelectedId(null);
    setDeleteOpen(false);
    setNotice(`자리 ${count}개를 삭제했어요. 실행 취소로 되돌릴 수 있어요.`);
  };
  /**
   * 삭제 모달을 지우지 않고 닫는다 (취소 버튼·Esc·배경 클릭 공통).
   * 선택·이동 모드는 Backspace 로 잠깐 담은 좌석만 비우고 선택한 좌석은 그대로 둔다. 삭제 모드는 고른 자리를 유지한다
   */
  const closeDeleteModal = () => {
    setDeleteOpen(false);
    if (tool !== 'delete') setDeleteIds(new Set());
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // 모달이 열려 있으면 배경 편집을 막는다 (모달의 Esc·Tab 은 Modal 이 처리)
      if (busy || deleteOpen || guard.blocked || saved) return;
      // 글자를 넣는 칸에서는 지우기·되돌리기를 그 칸이 쓰게 둔다. 도구 버튼에 포커스가 남아 있어도 단축키는 동작한다
      const t = e.target;
      if (t instanceof HTMLElement && (t.isContentEditable || t.closest('input, textarea, select'))) return;
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === 'z') {
        e.preventDefault();
        undo();
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (k === 'v') changeTool('select');
      else if (k === 's') changeTool('add');
      else if (k === 'r') renumber();
      else if (k === 'backspace' || k === 'delete') {
        const ids = tool === 'delete' ? deleteIds : new Set(selectedId ? [selectedId] : []);
        if (!ids.size) return;
        e.preventDefault();
        setDeleteIds(ids);
        setDeleteOpen(true);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const save = async () => {
    if (!layout || busy) return;
    // 저장 전에 배치 단계가 끝나 있었으면 재편집, 아니면 이번 저장으로 고사실 등록이 끝난다
    const firstRegistration = home.data?.steps.find((s) => s.key === 'layout')?.state !== 'done';
    setBusy(true);
    setError(null);
    try {
      if (managed) await saveProctorLayout(home.data as ProctorWorkspace, layout);
      else await api.saveLayout(layout);
      // 저장 성공 뒤에는 완료 안내에서 이동해도 미저장으로 보지 않는다.
      flushSync(() => setBaseline(layout));
      // 이어갈 준비 단계는 저장 뒤 최신 단계 상태로 정한다. 다시 못 읽으면 저장 전 값으로 짐작하지 않는다
      // 서버 계정도 홈과 같은 단계 자료(proctorHome)로 다음 준비 단계를 정하고, 저장 전 서버 배치가 확인 전이었으면 첫 등록으로 본다
      const steps = await (managed ? proctorHome() : api.getHome()).then((h) => h.steps, () => null);
      setSaved({ firstRegistration: managed ? !(home.data as ProctorWorkspace).serverRoom.confirmed : firstRegistration, next: afterLayoutSave(steps) });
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
          교실 영상을 먼저 등록해 주세요.
          <div style={{ marginTop: 16 }}>
            <Link to="/setup/room" className="btn btn-primary">
              영상 등록하기
            </Link>
          </div>
        </div>
      </Page>
    );
  if (!layout || !room) return <Page crumbs={['감독관', '고사실']}><p className="muted">불러오는 중…</p></Page>;

  /** 선택한 좌석의 번호·위치를 바꾼다. 값이 그대로면 기록하지 않는다 */
  const setSeatField = (key: 'label' | 'posXM' | 'posYM', value: string, record = true) => {
    if (!selected) return;
    let next: string | number;
    if (key === 'label') next = value.slice(0, 30);
    else {
      const n = Number(value);
      if (Number.isNaN(n)) return;
      next = round2(Math.min(Math.max(n, 0), key === 'posXM' ? room.widthM : room.depthM));
    }
    if (selected[key] === next) return;
    updateSeats((seats) => seats.map((s) => (s.seatId === selected.seatId ? { ...s, [key]: next } : s)), record);
  };

  /** 좌석 번호 칸을 떠날 때 입력 한 번을 실행 취소 한 단계로 남긴다. 결국 같은 번호면 입력 전 상태로 돌려 놓는다 */
  const commitLabel = () => {
    const start = labelStart.current;
    labelStart.current = null;
    if (!start || !selected || start === layout) return;
    const before = start.seats.find((s) => s.seatId === selected.seatId)?.label;
    if (before === selected.label) {
      setLayout(start);
      if (start === home.data?.layout) setNotice('');
    } else setHistory((items) => [...items.slice(-49), start]);
  };

  const deleteLabels = layout.seats
    .filter((seat) => deleteIds.has(seat.seatId))
    .map((seat) => `${seat.label}번`);
  const originalSeat = home.data?.layout?.seats.find((seat) => seat.seatId === selectedId);
  const toggleDelete = (id: string) =>
    setDeleteIds((ids) => {
      const next = new Set(ids);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <Page crumbs={['감독관', '배치 편집']} className="layout-editor-page">
      <header className="setup-heading layout-heading">
        <h1>배치 확인 · 편집</h1>
        <p>교실 배치를 확인하고 잘못 인식된 좌석을 수정해 주세요.</p>
        {managed ? <p>저장 대상: {room.name} · 현재 버전 {home.data?.layout?.versionNo}</p> : <nav aria-label="준비 단계">01 영상 · 02 배치 · 03 센서 · 04 구역 · 05 기준선</nav>}
      </header>
      <div className="grid-editor">
        <section className="card layout-toolbar">
          <p className="card-label">편집 도구</p>
          <div className="tools">
            {TOOLS.map((t) => (
              <button
                key={t.key}
                type="button"
                disabled={busy}
                aria-pressed={tool === t.key}
                aria-label={t.label}
                className={`tool ${tool === t.key ? 'active' : ''}`}
                onClick={() => {
                  if (t.key === 'renumber') renumber();
                  else changeTool(t.key);
                }}
              >
                <kbd>{t.kbd}</kbd>
                {t.label}
              </button>
            ))}
          </div>
          <button type="button" className="btn" disabled={busy || history.length === 0} onClick={undo}>
            실행 취소
          </button>
          <p className="tool-hint">{HINT[tool]}</p>
        </section>

        <section className="card layout-canvas">
          <p className="card-label">
            좌석 배치{' '}
            <span>
              {layout.seats.length}개 좌석 · 끌어서 이동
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
            selectedSeatIds={tool === 'delete' ? deleteIds : undefined}
            draggable={{ seat: tool === 'select' && !busy }}
            onMove={(kind, id, x, y) => {
              if (kind !== 'seat' || busy) return;
              setSelectedId(id);
              updateSeats((seats) => seats.map((s) => (s.seatId === id ? { ...s, posXM: x, posYM: y } : s)), !moving.current);
              moving.current = true;
            }}
            onMoveEnd={() => {
              moving.current = false;
            }}
            onSeatClick={(id) => {
              if (busy) return;
              if (tool === 'delete') toggleDelete(id);
              else setSelectedId(id);
            }}
            onBackgroundClick={(x, y) => {
              if (busy) return;
              if (tool === 'add') {
                const seat: Seat = { seatId: `s-new-${Date.now()}`, label: `N${layout.seats.length + 1}`, posXM: x, posYM: y, rowNo: null, colNo: null, rotDeg: 0 };
                updateSeats((seats) => [...seats, seat]);
                setSelectedId(seat.seatId);
              } else setSelectedId(null);
            }}
          />
        </section>

        <section className="card fields layout-inspector">
          <p className="card-label" style={{ margin: 0 }}>
            {tool === 'delete' ? '삭제할 자리를 선택해 주세요' : selected ? `선택한 좌석 · ${selected.label}` : '선택한 좌석'}
          </p>
          {tool === 'delete' ? (
            <>
              <p>
                한 자리 또는 여러 자리를 선택할 수 있어요.
                <br />
                다시 누르면 선택이 해제돼요.
                <br />
                빈자리는 좌석을 삭제해 표시할 수 있어요.
              </p>
              <div className="layout-selection">
                <b>{deleteIds.size}개 선택됨</b>
                <p>{deleteLabels.join(' · ') || '평면도에서 삭제할 자리를 눌러 주세요.'}</p>
              </div>
              <div className="layout-delete-actions">
                <button type="button" className="btn" disabled={!deleteIds.size || busy} onClick={() => setDeleteIds(new Set())}>
                  선택 해제
                </button>
                <button type="button" className="btn btn-danger" disabled={!deleteIds.size || busy} onClick={() => setDeleteOpen(true)}>
                  선택 삭제
                </button>
              </div>
            </>
          ) : selected ? (
            <>
              <label className="field">
                좌석 번호
                <input
                  disabled={busy}
                  value={selected.label}
                  onFocus={() => {
                    labelStart.current = layout;
                  }}
                  onChange={(e) => setSeatField('label', e.target.value, false)}
                  onBlur={commitLabel}
                />
              </label>
              <div className="row-fields">
                <label className="field">
                  가로 위치 (m)
                  <input
                    disabled={busy}
                    key={`x-${selected.seatId}-${selected.posXM}`}
                    defaultValue={selected.posXM.toFixed(2)}
                    onChange={(e) => setCoordinateDraftChanged(Number(e.target.value) !== selected.posXM)}
                    onBlur={(e) => {
                      setSeatField('posXM', e.target.value);
                      setCoordinateDraftChanged(false);
                    }}
                    inputMode="decimal"
                  />
                </label>
                <label className="field">
                  칠판에서 (m)
                  <input
                    disabled={busy}
                    key={`y-${selected.seatId}-${selected.posYM}`}
                    defaultValue={selected.posYM.toFixed(2)}
                    onChange={(e) => setCoordinateDraftChanged(Number(e.target.value) !== selected.posYM)}
                    onBlur={(e) => {
                      setSeatField('posYM', e.target.value);
                      setCoordinateDraftChanged(false);
                    }}
                    inputMode="decimal"
                  />
                </label>
              </div>
            </>
          ) : (
            <p className="muted" style={{ fontSize: 13, margin: 0 }}>
              좌석을 누르면 번호와 위치를 고칠 수 있어요.
            </p>
          )}
          {/* 이번 편집 전부터 있던 좌석만 되돌릴 수 있다 (새로 추가한 좌석은 원래 위치가 없다) */}
          {selected && tool !== 'delete' && (
            <button
              type="button"
              className="btn"
              disabled={busy || !originalSeat || (originalSeat.posXM === selected.posXM && originalSeat.posYM === selected.posYM)}
              onClick={() => {
                if (!originalSeat) return;
                updateSeats((seats) => seats.map((seat) => (seat.seatId === originalSeat.seatId ? { ...seat, posXM: originalSeat.posXM, posYM: originalSeat.posYM } : seat)));
              }}
            >
              원래 위치로 되돌리기
            </button>
          )}
          {conflicts.size > 0 && (
            <p className="warn-box">
              좌석 {conflicts.size}개가 다른 책상이나 고정 구역·장애물과 겹쳐요. 빨간 좌석을 옮기거나 지워 주세요.
            </p>
          )}
          <hr style={{ border: 0, borderTop: '1px dashed var(--line-dash)', width: '100%', margin: '4px 0' }} />
          <p className="card-label" style={{ margin: 0 }}>
            고사실 정보
          </p>
          <p className="muted" style={{ fontSize: 13, margin: 0, lineHeight: 1.6 }}>
            {room.widthM} × {room.depthM} m · 책상 {layout.deskWM} × {layout.deskDM} m
            <br />
            칠판 방향이나 잘못 잡힌 물체는 영상 등록 화면에서 고쳐요.
            {layout.sensors.length > 0 && (
              <>
                <br />
                파란 점은 센서 {layout.sensors.length}개예요. 위치는 04 센서·구역에서 옮겨요.
              </>
            )}
          </p>
          <button type="button" className="btn btn-block" disabled={busy} onClick={() => requestLeave(managed && room ? `/setup/room?room=${encodeURIComponent(String(room.examRoomId))}` : '/setup/room')}>
            영상 다시 등록
          </button>
        </section>
      </div>

      <div className="actions">
        <p className="layout-status" role="status">{notice || '배치를 확인한 뒤 저장해 주세요.'}</p>
        <div className="right">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button
            type="button"
            className="btn"
            disabled={busy}
            onClick={() => {
              requestLeave('/');
            }}
          >
            취소
          </button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>
            {busy ? '저장 중…' : '저장 · 등록 완료'}
          </button>
        </div>
      </div>
      {/* 취소 버튼·Esc·배경 클릭 모두 closeDeleteModal 로 닫는다 */}
      <Modal
        open={deleteOpen && !guard.blocked}
        title={`선택한 자리 ${deleteIds.size}개를 삭제할까요?`}
        className="layout-confirm"
        onClose={closeDeleteModal}
        actions={
          <>
            <button type="button" className="btn" onClick={closeDeleteModal}>
              취소
            </button>
            <button type="button" className="btn btn-danger" onClick={deleteSelected}>
              자리 삭제
            </button>
          </>
        }
      >
        <p>삭제할 자리 · {deleteLabels.join(', ')}</p>
        <p>남은 자리의 번호는 바뀌지 않아요.</p>
        <p>삭제 후에는 실행 취소로 되돌릴 수 있어요.</p>
      </Modal>
      {guard.dialog}
      {/* 저장은 끝났으므로 Esc·배경 클릭으로 닫으면 홈으로 간다 */}
      <Modal
        open={saved !== null && !guard.blocked}
        title={saved?.firstRegistration ? '고사실 등록을 마쳤어요' : '배치를 저장했어요'}
        className="layout-confirm"
        onClose={() => navigate('/')}
        actions={
          savedNext ? (
            <>
              <button type="button" className="btn" onClick={() => navigate('/')}>
                나중에 준비 · 홈으로
              </button>
              <button type="button" className="btn btn-primary" onClick={() => navigate(savedNext)}>
                시험 준비 계속하기 →
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-primary" onClick={() => navigate('/')}>
              홈으로
            </button>
          )
        }
      >
        {saved?.next.status === 'continue' && (
          <>
            <p>센서 연결, 센서·구역 지정, 기준선 측정은 지금 이어서 하거나 나중에 홈에서 진행할 수 있어요.</p>
            <p>시험을 시작하려면 시험 준비를 모두 마쳐야 해요.</p>
          </>
        )}
        {saved?.next.status === 'allDone' && <p>시험 준비 단계도 모두 마친 상태예요. 홈에서 준비 상태를 확인해 주세요.</p>}
        {managed && saved && <p>실제 고사실에 배치를 저장했어요. 본부에서 같은 배치를 확인할 수 있습니다.</p>}
        {!managed && saved?.next.status === 'unknown' && (
          <>
            <p>배치는 저장했지만 시험 준비 상태를 불러오지 못했어요.</p>
            <p>홈에서 준비 상태를 확인한 뒤 이어서 진행해 주세요.</p>
          </>
        )}
      </Modal>
    </Page>
  );
}
