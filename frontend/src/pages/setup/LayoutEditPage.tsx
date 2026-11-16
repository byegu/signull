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
import { SetupSteps } from '../../components/SetupSteps';
import { Modal, ErrorState } from '../../components/ui';
import { useUnsavedChangesGuard } from '../../components/UnsavedChangesGuard';
import { areSeatsChanged } from '../../lib/layoutChanges';
import { renumberSeats, round2, seatConflicts } from '../../lib/grid';
import { seatConflictReasons } from '../../lib/seatConflictReasons';
import { afterLayoutSave, type AfterLayoutSave } from '../../lib/setupProgress';
import { shortcutKey } from '../../lib/shortcut';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './layout.css';

type Tool = 'select' | 'add' | 'delete';

const TOOLS: { key: Tool | 'renumber'; kbd: string; label: string }[] = [
  { key: 'select', kbd: 'V', label: '선택 · 이동' },
  { key: 'add', kbd: 'S', label: '좌석 추가' },
  { key: 'delete', kbd: 'D', label: '삭제' },
  { key: 'renumber', kbd: 'R', label: '번호 정렬' },
];

/** 실행 취소 단축키 표시. Mac 은 ⌘ */
const UNDO_KBD = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘Z' : 'Ctrl Z';

const HINT: Record<Tool, string> = {
  // 삭제 버튼 단축키가 D 로 바뀌어, 고른 좌석을 바로 지우는 Backspace 는 여기서 알린다
  select: '좌석을 끌어서 옮겨요. Shift를 누르면 10 cm 단위로 맞춰요. 고른 좌석은 Backspace로 지울 수 있어요.',
  add: '평면도의 빈 곳을 누르면 좌석이 생겨요.',
  // 삭제 모드 안내는 이 한 곳에서. 오른쪽 칸에는 고른 좌석과 버튼만 둔다
  delete: '지울 좌석을 평면도에서 눌러 고르세요. 여러 개 고를 수 있고, 다시 누르면 선택이 풀려요. 고른 좌석은 Backspace로도 지울 수 있어요. 시험에 쓰지 않는 좌석은 지워 두세요.',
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
  // 겹친 좌석이 남은 채로 저장하려 할 때 한 번 더 묻는 창
  const [overlapSaveOpen, setOverlapSaveOpen] = useState(false);

  useEffect(() => {
    const l = home.data?.layout;
    if (!l) return;
    setLayout(l);
    setBaseline(l);
  }, [home.data]);

  const dirty = !!layout && !!baseline && areSeatsChanged(baseline.seats, layout.seats);
  // 이탈 확인 창의 "저장하고 이동"이 부를 저장. 저장 함수가 아래에 있어 ref 로 넘긴다
  const leaveSave = useRef<() => Promise<boolean>>(async () => false);
  const guard = useUnsavedChangesGuard(dirty || coordinateDraftChanged, busy, 'layout-confirm', () => leaveSave.current());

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
    setNotice(`좌석 ${count}개를 삭제했어요. 실행 취소로 되돌릴 수 있어요.`);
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
      if (busy || deleteOpen || guard.blocked || saved || overlapSaveOpen) return;
      // 글자를 넣는 칸에서는 지우기·되돌리기를 그 칸이 쓰게 둔다. 도구 버튼에 포커스가 남아 있어도 단축키는 동작한다
      const t = e.target;
      if (t instanceof HTMLElement && (t.isContentEditable || t.closest('input, textarea, select'))) return;
      // 라틴 글자면 그 글자로, 한글 입력 상태('ㅍ')면 자판 위치로 본다 (lib/shortcut)
      const k = shortcutKey(e);
      if ((e.ctrlKey || e.metaKey) && k === 'z') {
        e.preventDefault();
        undo();
        return;
      }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      // 키를 누르고 있을 때 반복 입력은 무시한다 (R 번호 정렬이 여러 번 실행돼 실행 취소 이력이 쌓이지 않게). Ctrl+Z 는 위에서 계속 되돌린다
      if (e.repeat) return;
      // Esc: 고른 좌석 선택 해제 (모달이 열려 있으면 위에서 이미 빠져나간다)
      if (k === 'escape' && tool !== 'delete') {
        setSelectedId(null);
        return;
      }
      if (k === 'v') changeTool('select');
      else if (k === 's') changeTool('add');
      else if (k === 'd') changeTool('delete');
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

  // 저장 버튼 문구용. save 와 같은 기준으로 이번 저장이 첫 등록인지 정한다
  const registering = managed
    ? !(home.data as ProctorWorkspace | null)?.serverRoom.confirmed
    : home.data?.steps.find((s) => s.key === 'layout')?.state !== 'done';

  /** 겹친 좌석이 있으면 바로 저장하지 않고 한 번 더 묻는다 */
  const requestSave = () => {
    if (busy) return;
    if (conflicts.size > 0) setOverlapSaveOpen(true);
    else void save();
  };

  /** 이탈 확인 창의 "저장하고 이동". 저장만 하고 완료 안내는 띄우지 않는다. 성공하면 true */
  const saveBeforeLeave = async () => {
    if (!layout || busy) return false;
    setBusy(true);
    setError(null);
    try {
      if (managed) await saveProctorLayout(home.data as ProctorWorkspace, layout);
      else await api.saveLayout(layout);
      flushSync(() => setBaseline(layout));
      return true;
    } catch (err) {
      setError(errorMessage(err));
      return false;
    } finally {
      setBusy(false);
    }
  };
  leaveSave.current = saveBeforeLeave;

  if (home.error) return <Page crumbs={['감독관', '고사실']}><ErrorState message={home.error} onRetry={home.reload} /></Page>;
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

  // 영상에서 찾은(마지막으로 저장된) 좌석 수. 편집 중에 바뀌지 않게 저장본 기준으로 센다
  const foundSeats = home.data?.layout?.seats.length ?? layout.seats.length;
  const reregisterPath = managed ? `/setup/room?room=${encodeURIComponent(String(room.examRoomId))}` : '/setup/room';
  // 겹친 좌석 목록 (평면도 순서). 오른쪽 칸에 번호 칩으로 보여 주고 눌러서 고른다
  const conflictSeats = layout.seats.filter((seat) => conflicts.has(seat.seatId));
  // 같은 판정을 원인별로 나눠 "너무 가까운 좌석"과 "장애물에 걸린 좌석"을 따로 안내한다
  const reasons = seatConflictReasons(layout.seats, layout.zones, layout.deskWM, layout.deskDM);
  const conflictGroups = [
    { key: 'close', title: '너무 가까운 좌석', hint: '간격을 벌리거나 지워 주세요', ids: reasons.tooClose },
    { key: 'obstacle', title: '장애물에 걸린 좌석', hint: '장애물 밖으로 옮기거나 지워 주세요', ids: reasons.onObstacle },
  ]
    .map((group) => ({ ...group, seats: layout.seats.filter((seat) => group.ids.has(seat.seatId)) }))
    .filter((group) => group.seats.length > 0);
  // 저장 확인 창 제목. 원인이 하나면 그 이름으로, 둘이면 함께 묶어 말한다
  const conflictTitle =
    conflictGroups.length === 1 ? `${conflictGroups[0].title} ${conflictGroups[0].seats.length}개` : `위치를 확인할 좌석 ${conflictSeats.length}개`;
  /** 겹친 좌석 칩: 누르면 그 좌석을 고르고, 이미 고른 좌석을 다시 누르면 선택을 푼다 */
  const toggleConflictSeat = (id: string) => {
    if (busy) return;
    if (tool !== 'select') changeTool('select');
    setSelectedId((current) => (current === id ? null : id));
  };
  /** 겹친 채 저장 확인 창의 "계속 고치기": 첫 겹친 좌석을 골라 바로 고칠 수 있게 한다 */
  const showFirstConflict = () => {
    if (!conflictSeats.length) return;
    if (tool !== 'select') changeTool('select');
    setSelectedId(conflictSeats[0].seatId);
  };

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
    <Page crumbs={['감독관', '배치 확인']} className="layout-editor-page">
      <header className="setup-heading layout-heading">
        {/* 영상 등록 화면과 같은 단계 표시. 고사실 등록 01 영상 등록 → 02 배치 확인 으로 이어진다 */}
        <SetupSteps current="layout" />
        {/* 단계·제목·경로 이름을 "배치 확인" 하나로 맞춘다. 편집은 확인하는 수단이다 */}
        <h1>배치 확인</h1>
        {/* 영상 등록과 같은 "고사실 · 할 일" 한 줄. 버전 번호 같은 내부 값은 보여 주지 않는다 */}
        <p>
          {managed && room.name ? `${room.name} · ` : ''}영상에서 찾은 좌석 {foundSeats}개가 맞는지 확인하고, 틀린 좌석만 고쳐 주세요.{' '}
          {/* 지금까지의 확인을 버리는 행동이라 주 버튼이 아닌 글자 링크로 둔다 */}
          <button type="button" className="link layout-reregister" disabled={busy} onClick={() => requestLeave(reregisterPath)}>
            영상 다시 등록
          </button>
        </p>
      </header>
      <div className="grid-editor">
        <section className="card layout-toolbar">
          <p className="card-label">편집 도구</p>
          {/* 눌러 두는 모드(선택·추가·삭제)와 한 번 실행하는 동작(번호 정렬·실행 취소)을 구분선으로 나눈다 */}
          <div className="tools" role="group" aria-label="편집 모드">
            {TOOLS.filter((t) => t.key !== 'renumber').map((t) => (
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
          <span className="tool-divider" aria-hidden="true" />
          <div className="tools tool-actions" role="group" aria-label="편집 동작">
            <button type="button" className="tool tool-action" disabled={busy} onClick={renumber}>
              <kbd>R</kbd>
              번호 정렬
            </button>
            <button type="button" className="tool tool-action" disabled={busy || history.length === 0} onClick={undo}>
              <kbd>{UNDO_KBD}</kbd>
              실행 취소
            </button>
          </div>
          <p className="tool-hint">{HINT[tool]}</p>
        </section>

        <section className="card layout-canvas">
          <p className="card-label layout-canvas-label">
            <span className="layout-canvas-title">
              좌석 배치 <small>{layout.seats.length}개 좌석</small>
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
            {tool === 'delete' ? '삭제할 좌석' : selected ? `선택한 좌석 · ${selected.label}` : '선택한 좌석'}
            {/* 고른 좌석을 바로 풀 수 있게 한다 (평면도 빈 곳 클릭·Esc 와 같음) */}
            {tool !== 'delete' && selected && (
              <button type="button" className="link layout-deselect" disabled={busy} onClick={() => setSelectedId(null)}>
                선택 해제
              </button>
            )}
          </p>
          {/* 위치를 확인할 좌석 안내는 여기 한 곳에서, 원인별로 나눠 보여 준다. 평면도에는 빨간 좌석으로만 보인다.
              칩을 누르면 그 좌석을 고르고, 다시 누르면 선택을 푼다 */}
          {tool !== 'delete' && conflictGroups.length > 0 && (
            <div className="layout-conflict-groups" role="status">
              {conflictGroups.map((group) => (
                <div key={group.key} className="layout-conflict-list">
                  <span>
                    <b>
                      {group.title} {group.seats.length}개
                    </b>{' '}
                    · {group.hint}
                  </span>
                  <div>
                    {group.seats.map((seat) => (
                      <button
                        key={seat.seatId}
                        type="button"
                        className="layout-conflict-chip"
                        aria-pressed={selectedId === seat.seatId}
                        disabled={busy}
                        onClick={() => toggleConflictSeat(seat.seatId)}
                      >
                        {seat.label}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
          {tool === 'delete' ? (
            <>
              {/* 고르는 방법은 도구 안내 줄 한 곳에서 말한다. 여기는 고른 좌석과 버튼만 */}
              <div className="layout-selection">
                <b>{deleteIds.size}개 선택됨</b>
                <p>{deleteLabels.join(' · ') || '평면도에서 삭제할 좌석을 눌러 주세요.'}</p>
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
                  왼쪽 벽에서 (m)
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
                파란 점은 센서 {layout.sensors.length}개예요. 위치는 03 센서·구역에서 옮겨요.
              </>
            )}
          </p>
        </section>

      {/* 저장 버튼 줄은 오른쪽 칸 바로 아래에 둬서 첫 화면에서 보이게 한다. 좁은 화면에서는 맨 아래로 내려간다 */}
      <div className="actions layout-actions">
        <p className="layout-status" role="status">{notice}</p>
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
            나중에 하기
          </button>
          {/* 처음 확인이면 몇 석으로 등록하는지, 다시 편집이면 변경 저장임을 버튼에 적는다. 겹친 좌석이 있으면 한 번 더 묻는다 */}
          <button type="button" className="btn btn-primary" onClick={requestSave} disabled={busy}>
            {busy ? '저장 중…' : registering ?`${layout.seats.length}석으로 등록 완료` : '변경 저장'}
          </button>
        </div>
      </div>
      </div>
      {/* 취소 버튼·Esc·배경 클릭 모두 closeDeleteModal 로 닫는다 */}
      <Modal
        open={deleteOpen && !guard.blocked}
        title={`선택한 좌석 ${deleteIds.size}개를 삭제할까요?`}
        className="layout-confirm"
        onClose={closeDeleteModal}
        actions={
          <>
            <button type="button" className="btn" onClick={closeDeleteModal}>
              취소
            </button>
            <button type="button" className="btn btn-danger" onClick={deleteSelected}>
              좌석 삭제
            </button>
          </>
        }
      >
        <p>삭제할 좌석 · {deleteLabels.join(', ')}</p>
        <p>남은 좌석의 번호는 바뀌지 않아요.</p>
        <p>삭제 후에는 실행 취소로 되돌릴 수 있어요.</p>
      </Modal>
      {/* 겹친 좌석이 남은 채 저장하려 할 때. 기본은 계속 고치기 */}
      <Modal
        open={overlapSaveOpen && !guard.blocked}
        title={`${conflictTitle}가 있는 채로 저장할까요?`}
        className="layout-confirm"
        onClose={() => setOverlapSaveOpen(false)}
        actions={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setOverlapSaveOpen(false);
                void save();
              }}
            >
              그대로 저장
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setOverlapSaveOpen(false);
                showFirstConflict();
              }}
            >
              계속 고치기
            </button>
          </>
        }
      >
        {conflictGroups.map((group) => (
          <p key={group.key}>
            {group.title} · {group.seats.map((seat) => seat.label).join(', ')}
          </p>
        ))}
        <p>이런 좌석은 실제 자리와 다를 수 있어서 탐지 위치가 틀어질 수 있어요. 빨간 좌석을 고친 뒤 저장하는 걸 권해요.</p>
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
