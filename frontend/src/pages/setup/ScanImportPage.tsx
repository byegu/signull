import { useEffect, useMemo, useState, type DragEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../api';
import { detectMarkers, LAYOUT_API } from '../../api/layout';
import { isServerProctor, loadProctorWorkspace, saveServerRoom } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { useConfirm } from '../../components/ConfirmDialog';
import { Page } from '../../components/Shell';
import { ScanPlan } from '../../components/ScanPlan';
import { SetupSteps } from '../../components/SetupSteps';
import {
  buildTwin,
  CATEGORY_LABEL,
  EDITABLE_CATEGORIES,
  EMPTY_EDITS,
  OTHER_NAME_MAX,
  OTHER_NAME_SUGGESTIONS,
  hasEdits,
  loadScanFile,
  newObject,
  type Front,
  type ObjectRole,
  type ScanEdits,
} from '../../lib/scan';
import { loadDraft, saveDraft, type ScanDraft } from '../../lib/scan/draftStore';
import { findMarkers, listScanFrames } from '../../lib/scan/markers';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './photo/photo.css';
import './video/video.css';

/** 돌리기 버튼: 평면도가 시계 방향으로 90° 돈다 */
const ROTATE: Record<Front, Front> = { top: 'left', left: 'bottom', bottom: 'right', right: 'top' };
const ROLES: { value: ObjectRole; label: string }[] = [
  { value: 'seat', label: '좌석' },
  { value: 'fixed', label: '고정 구역' },
  { value: 'obstacle', label: '장애물' },
  { value: 'none', label: '표시만' },
];
const MB = 1024 * 1024;

export function ScanImportPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  // 서버 감독관은 배정 고사실(서버)에 저장하고, 이름은 본부가 정한 이름을 쓴다 (영상 등록과 같다)
  const managed = isServerProctor(user);
  const home = useAsync(() => api.getHome());
  const { confirm, dialog } = useConfirm();
  // 배치 등록 전에는 목업 홈에 고사실이 없어, 머리의 배정 고사실 이름은 서버 배정에서 읽는다
  const assigned = useAsync(() => (managed ? loadProctorWorkspace().then((w) => w.serverRoom.name) : Promise.resolve(null)));
  const roomName = assigned.data ?? home.data?.room?.name;
  const [draft, setDraft] = useState<ScanDraft | null>(() => loadDraft());
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [adding, setAdding] = useState<'table' | 'chair' | null>(null);
  const [split, setSplit] = useState({ cols: '2', rows: '1' });
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  // 마커 찾기에 쓸 원본 ZIP. 브라우저 저장소에 넣을 수 없어 이 화면에서만 들고 있는다
  const [scanZip, setScanZip] = useState<{ file: File; frames: number } | null>(null);
  const [markerRun, setMarkerRun] = useState<{ done: number; total: number; abort: AbortController } | null>(null);
  const [markerError, setMarkerError] = useState<string | null>(null);

  useEffect(() => {
    if (home.data) setName((n) => n || home.data!.room?.name || '교육장 A');
  }, [home.data]);

  useEffect(() => saveDraft(draft), [draft]);

  const twin = useMemo(() => (draft ? buildTwin(draft.scan, draft.edits) : null), [draft]);
  const selected = twin?.plan.objects.find((o) => o.id === selectedId) ?? null;

  const updateEdits = (fn: (e: ScanEdits) => ScanEdits) => setDraft((d) => (d ? { ...d, edits: fn(d.edits) } : d));
  const editObject = (id: string, patch: ScanEdits['objects'][string]) =>
    updateEdits((e) => ({ ...e, objects: { ...e.objects, [id]: { ...e.objects[id], ...patch } } }));

  const openFile = async (file: File) => {
    setError(null);
    setLoading(file.size > 5 * MB ? `ZIP 목차에서 room.json 찾는 중… (${Math.round(file.size / MB)}MB, 파일 전체를 올리지 않아요)` : '파일 읽는 중…');
    try {
      const { scan, entryName } = await loadScanFile(file);
      setDraft({ fileName: file.name, entryName, loadedAt: new Date().toISOString(), scan, edits: EMPTY_EDITS });
      setSelectedId(null);
      setMarkerError(null);
      setScanZip(entryName ? { file, frames: (await listScanFrames(file)).length } : null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(null);
    }
  };

  /** 스캔 사진에서 센서 받침 시트 마커를 찾아 원본 스캔에 넣는다 (사진은 분석 서버로 나눠 보냄) */
  const findSensorMarkers = async () => {
    if (!scanZip) return;
    const abort = new AbortController();
    setMarkerError(null);
    setMarkerRun({ done: 0, total: 0, abort });
    try {
      const markers = await findMarkers(scanZip.file, {
        detect: detectMarkers,
        signal: abort.signal,
        onProgress: (done, total) => setMarkerRun({ done, total, abort }),
      });
      if (markers) setDraft((d) => (d ? { ...d, scan: { ...d.scan, markers } } : d));
    } catch (err) {
      if (!abort.signal.aborted) setMarkerError(errorMessage(err));
    } finally {
      setMarkerRun(null);
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files[0];
    if (file) openFile(file);
  };

  const confirmLayout = async () => {
    if (!twin) return;
    if (home.data?.layout && !(await confirm({ title: '지금 배치를 바꿀까요?', message: '지금 배치가 이 스캔 결과로 바뀌어요. 배치 편집에서 옮긴 좌석과 센서·구역 위치도 다시 잡아야 해요.', confirmLabel: '배치 바꾸기', danger: true }))) return;
    setBusy(true);
    setError(null);
    try {
      const input = {
        name,
        widthM: twin.room.widthM,
        depthM: twin.room.depthM,
        deskWM: twin.desk.wM,
        deskDM: twin.desk.dM,
        deskHM: twin.desk.hM,
        heightM: twin.room.heightM,
        walls: twin.walls,
        seats: twin.seats.map(({ seatId, label, posXM, posYM, rowNo, colNo, rotDeg }) => ({ seatId, label, posXM, posYM, rowNo, colNo, rotDeg })),
        zones: twin.zones,
        sensors: twin.sensors.map(({ sensorNodeId, posXM, posYM, heightM }) => ({ sensorNodeId, posXM, posYM, heightM })),
      };
      if (managed) await saveServerRoom(input);
      else await api.importScanLayout(input);
      navigate('/setup/layout');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  // 영상 등록과 같은 머리: 단계 표시 → 제목 → 배정 고사실 · 한 줄 소개
  const head = (
    <header className="setup-heading video-heading">
      <SetupSteps current="room" />
      <h1>LiDAR로 고사실 등록</h1>
      <p>{roomName ? `${roomName} · ` : ''}LiDAR 스캔 파일로 좌석 배치를 준비해요.</p>
    </header>
  );
  const current = home.data?.room && home.data.layout ? { room: home.data.room, layout: home.data.layout } : null;

  if (!draft || !twin) {
    return (
      <Page crumbs={['감독관', 'LiDAR로 등록']} className="video-import-page scan-import-page">
        {head}
        <div className="grid-main grid-scan video-import-grid">
          <div className="fields video-column">
            <section className="card video-upload-card">
              <h2>스캔 파일</h2>
              <p className="video-upload-intro">LiDAR 기기(iPhone·iPad Pro)의 RoomPlan 앱에서 내보낸 파일을 올려 주세요.</p>
              {/* 스캔하기 전에 읽는 안내라 소개 문장 바로 아래, 파일 칸보다 먼저 둔다 (영상 등록과 같다) */}
              <details className="video-guide-more">
                <summary>스캔 가이드 보기</summary>
                <ol className="guide scan-guide">
                  <li>LiDAR 있는 기기에서 OpenPlan3D 등 RoomPlan 앱을 실행해요.</li>
                  <li>책상은 서로 20~30cm 떼어 둬요. 붙어 있으면 큰 테이블 하나로 잡혀요.</li>
                  <li>칠판(TV)이 보이게 벽을 따라 천천히 한 바퀴 돌고 통로도 지나가요.</li>
                  <li>Export → Full Dataset(ZIP) 또는 ZIP 속 room.json 으로 내보내요.</li>
                </ol>
              </details>
              <label
                role="button"
                tabIndex={0}
                className={`photo-slot empty video-drop ${over ? 'over' : ''}`}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    e.currentTarget.querySelector('input')?.click();
                  }
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  setOver(true);
                }}
                onDragLeave={() => setOver(false)}
                onDrop={onDrop}
              >
                <input
                  type="file"
                  accept=".zip,.json,application/zip,application/json"
                  disabled={!!loading}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = '';
                    if (file) openFile(file);
                  }}
                />
                <span className="btn video-select-button">{loading ? '읽는 중…' : '파일 선택'}</span>
                <span className="video-drop-desc">{loading ?? '또는 스캔 파일을 이곳에 끌어다 놓아도 돼요.'}</span>
                <span className="video-drop-spec">Full Dataset ZIP 또는 room.json · ZIP은 room.json만 꺼내 읽어요</span>
              </label>
              {error && (
                <p className="error-text" role="alert" style={{ margin: 0 }}>
                  {error}
                </p>
              )}
            </section>
          </div>
          {/* 실제 등록 화면이라 예시 스캔은 두지 않는다 (예시로 시작해 확정하면 배정 고사실에 가짜 배치가 저장된다) */}
          {current && (
            <div className="fields video-column">
              <section className="card fields" style={{ gap: 12 }}>
                <h2>현재 배치</h2>
                <p className="muted" style={{ fontSize: 13, lineHeight: 1.8, margin: 0 }}>
                  {current.room.widthM} × {current.room.depthM} m · 좌석 {current.layout.seats.length}석
                  <br />
                  새 스캔으로 등록하면 이 배치가 바뀌어요.
                </p>
                <Link to="/setup/layout" className="link">
                  배치 확인으로 →
                </Link>
              </section>
            </div>
          )}
        </div>
        <div className="actions">
          <Link to="/setup/room" className="link">
            ← 영상으로 등록
          </Link>
        </div>
      </Page>
    );
  }

  const fixedCount = twin.zones.filter((z) => z.zoneType === 'fixed').length;
  const sensorNodes = home.data?.sensors ?? [];
  const lowCount = twin.plan.objects.filter((o) => o.confidence === 'low' && (o.category === 'table' || o.category === 'chair')).length;
  // 직접 나누기한 조각 id 는 `원본id:행-열`. 자동으로 만든 조각·책상은 auto 로 구분한다
  const isPiece = !!selected && !selected.auto && selected.id.includes(':');
  const pieceParent = isPiece ? selected!.id.split(':')[0] : null;
  const autoParent = selected?.auto === 'split' || selected?.auto === 'rest' ? selected.sourceId ?? null : null;
  const autoSplitOff = !!selected && draft.edits.noAutoSplit.includes(selected.id);

  return (
    <Page crumbs={['감독관', 'LiDAR로 등록']} className="video-import-page scan-import-page">
      {head}
      {dialog}
      <div className="grid-main grid-scan video-import-grid">
        <section className="card">
          <p className="card-label">
            평면도{' '}
            <span>
              {twin.room.widthM} × {twin.room.depthM} m · 좌석 {twin.seats.length} · {adding ? '평면도를 눌러 추가' : '물체를 눌러 수정 · 벽을 눌러 칠판 지정'}
            </span>
          </p>
          <ScanPlan
            draft={twin}
            selectedId={selectedId}
            adding={!!adding}
            onObjectClick={setSelectedId}
            onWallClick={(side) => updateEdits((e) => ({ ...e, front: side }))}
            onBackgroundClick={(x, y) => {
              if (!adding) return setSelectedId(null);
              const obj = newObject(twin.frame, adding, x, y);
              updateEdits((e) => ({ ...e, added: [...e.added, obj] }));
              setSelectedId(obj.id);
              setAdding(null);
            }}
          />
          <div className="legend">
            <span><i style={{ background: 'var(--ink)', borderColor: 'var(--ink)' }} />좌석</span>
            <span><i style={{ background: '#5b5f6b', borderColor: 'var(--ink)', borderStyle: 'dashed' }} />자동으로 만든 책상</span>
            <span><i style={{ background: '#f6d9da', borderColor: 'var(--red)' }} />고정 구역</span>
            <span><i style={{ background: '#e4e4e0', borderColor: '#8a8d96' }} />장애물</span>
            <span><i style={{ background: 'var(--blue-soft)', borderColor: '#9db5e6' }} />의자</span>
            <span><i style={{ background: '#fff', borderColor: 'var(--orange)', borderStyle: 'dashed' }} />신뢰도 낮음</span>
            <span style={{ color: 'var(--orange)' }}>━ 문</span>
            <span style={{ color: 'var(--blue)' }}>━ 창문</span>
            <span style={{ color: 'var(--red)' }}>━ 칠판 쪽 벽</span>
            {twin.sensors.length > 0 && <span style={{ color: 'var(--blue)' }}>● 센서 (마커)</span>}
          </div>
        </section>

        <div className="fields" style={{ gap: 16 }}>
          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              스캔 요약 <span>{draft.fileName}</span>
            </p>
            <div style={{ fontSize: 13, lineHeight: 1.8 }}>
              좌석 <b>{twin.seats.length}</b>석 · 고정 구역 {fixedCount} · 문 {twin.plan.doors.length} · 창문 {twin.plan.windows.length}
              <br />
              교실 {twin.room.widthM} × {twin.room.depthM} m, 높이 {twin.room.heightM} m
              <br />
              확정하면 좌석 책상을 {twin.desk.wM} × {twin.desk.dM} m로 통일해요
              {lowCount > 0 && (
                <>
                  <br />
                  <span style={{ color: 'var(--orange)' }}>신뢰도 낮은 책상·의자 {lowCount}개 · 점선으로 표시</span>
                </>
              )}
            </div>
            {twin.warnings.map((w) => (
              <p key={w} className="warn-box">
                {w}
              </p>
            ))}
          </section>

          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              칠판 방향 <span className={`badge ${draft.edits.front === 'auto' && twin.frontDetected ? 'badge-green' : 'badge-gray'}`}>{draft.edits.front === 'auto' ? (twin.frontDetected ? 'TV로 자동 판별' : '기본값') : '직접 지정'}</span>
            </p>
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className="btn btn-sm" onClick={() => updateEdits((e) => ({ ...e, front: ROTATE[twin.front] }))}>
                ⟳ 평면도 돌리기
              </button>
              <button type="button" className="btn btn-sm" disabled={draft.edits.front === 'auto'} onClick={() => updateEdits((e) => ({ ...e, front: 'auto' }))}>
                자동으로
              </button>
            </div>
            <p className="muted" style={{ fontSize: 12, margin: 0 }}>
              빨간 벽이 칠판 쪽이에요. 평면도에서 다른 벽을 누르면 그 벽이 칠판 쪽이 돼요.
            </p>
            <p className="card-label" style={{ margin: '6px 0 0' }}>
              좌석 기준
            </p>
            <div className="seg" role="group" aria-label="좌석 기준">
              {(
                [
                  ['auto', '자동'],
                  ['desk', '스캔된 책상만'],
                  ['chair', '큰 테이블 의자만'],
                ] as const
              ).map(([v, label]) => (
                <button key={v} type="button" className={draft.edits.seatBasis === v ? 'on' : ''} onClick={() => updateEdits((e) => ({ ...e, seatBasis: v }))}>
                  {label}
                </button>
              ))}
            </div>
            <p className="muted" style={{ fontSize: 12, margin: 0 }}>
              자동: 스캔된 책상 + 붙은 테이블을 의자마다 나눈 조각 + 책상이 안 보이는 의자 앞에 만든 책상
            </p>
          </section>

          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              센서 위치 (마커){' '}
              {draft.scan.markers && (
                <span className={`badge ${twin.sensors.length ? 'badge-green' : 'badge-orange'}`}>
                  {twin.sensors.length} / {sensorNodes.length || 6} 찾음
                </span>
              )}
            </p>
            {draft.scan.markers && (
              <div style={{ fontSize: 13, lineHeight: 1.8 }}>
                {sensorNodes.map((n) => {
                  const s = twin.sensors.find((x) => x.sensorNodeId === n.sensorNodeId);
                  return (
                    <div key={n.sensorNodeId} className="kv" style={{ padding: '2px 0' }}>
                      <b>{n.name}</b>
                      <span className="muted" style={{ fontSize: 12 }}>
                        {s ? `${s.posXM.toFixed(2)}, ${s.posYM.toFixed(2)} m · 높이 ${s.heightM.toFixed(2)} m · 흩어짐 ${s.spreadCm} cm` : '못 찾음 · 다음 단계에서 직접 찍어요'}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
            {markerRun ? (
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ fontSize: 13 }}>
                  {markerRun.total ? `사진 ${markerRun.done} / ${markerRun.total}장 확인 중…` : '사진 고르는 중…'}
                </span>
                <button type="button" className="btn btn-sm" onClick={() => markerRun.abort.abort()}>
                  취소
                </button>
              </div>
            ) : scanZip && scanZip.frames > 0 ? (
              <button type="button" className="btn btn-sm" disabled={!LAYOUT_API} onClick={findSensorMarkers}>
                {draft.scan.markers ? '마커 다시 찾기' : `스캔 사진 ${scanZip.frames}장에서 센서 마커 찾기`}
              </button>
            ) : null}
            {markerError && (
              <p className="error-text" role="alert" style={{ margin: 0 }}>
                {markerError}
              </p>
            )}
            <p className="muted" style={{ fontSize: 12, margin: 0 }}>
              {!scanZip
                ? draft.entryName
                  ? '마커를 찾으려면 같은 ZIP을 다시 올려 주세요. 원본 ZIP은 이 화면에만 들고 있어요.'
                  : '사진이 들어 있는 Full Dataset ZIP을 올리면 센서 받침 시트 마커로 센서 위치를 찾아요.'
                : scanZip.frames === 0
                  ? '이 ZIP에는 사진이 없어요. Full Dataset으로 내보내야 마커를 찾을 수 있어요.'
                  : '센서 밑에 받침 시트(AprilTag)를 깔고 스캔했을 때 찾을 수 있어요. 찾은 위치는 센서·구역 단계에 미리 채워져요.'}
              {!LAYOUT_API && ' 분석 서버 주소(VITE_LAYOUT_API)가 없어 지금은 찾을 수 없어요.'}
            </p>
          </section>

          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              {selected ? `${selected.name || (CATEGORY_LABEL[selected.category] ?? selected.category)} 수정` : '물체 수정'}
              {selected && <span className={`badge ${selected.confidence === 'low' ? 'badge-orange' : 'badge-gray'}`}>신뢰도 {selected.confidence}</span>}
            </p>
            {selected ? (
              <>
                <label className="field">
                  종류
                  <select
                    className="select"
                    value={selected.category}
                    onChange={(e) => editObject(selected.id, { category: e.target.value, role: undefined, name: undefined })}
                  >
                    {/* TV 처럼 스캐너가 준 종류는 목록에 없으면 그대로 보여준다 */}
                    {!EDITABLE_CATEGORIES.some((c) => c.value === selected.category) && (
                      <option value={selected.category}>{CATEGORY_LABEL[selected.category] ?? selected.category} (스캔)</option>
                    )}
                    {EDITABLE_CATEGORIES.map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </label>
                {selected.category === 'other' && (
                  <div className="field">
                    이름 (선택)
                    <input
                      value={draft.edits.objects[selected.id]?.name ?? ''}
                      onChange={(e) => editObject(selected.id, { name: e.target.value.slice(0, OTHER_NAME_MAX) })}
                      placeholder="기타"
                      maxLength={OTHER_NAME_MAX}
                    />
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {OTHER_NAME_SUGGESTIONS.map((n) => (
                        <button key={n} type="button" className="btn btn-sm" style={{ padding: '4px 10px', fontSize: 12 }} onClick={() => editObject(selected.id, { name: n })}>
                          {n}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                <div className="field">
                  역할
                  <div className="seg" role="group" aria-label="역할">
                    {ROLES.map((r) => (
                      <button key={r.value} type="button" className={selected.role === r.value ? 'on' : ''} onClick={() => editObject(selected.id, { role: r.value })}>
                        {r.label}
                      </button>
                    ))}
                  </div>
                </div>
                {selected.auto === 'chair' && (
                  <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                    책상이 안 보이는 의자 앞에 만든 책상이에요. 책상이 없는 자리면 지워 주세요.
                  </p>
                )}
                {autoParent && (
                  <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                    {selected.auto === 'rest' ? '붙은 테이블에서 의자가 없는 부분이에요. 고정 구역으로 남겨요.' : '붙은 테이블을 의자 위치에 맞춰 나눈 조각이에요.'}
                  </p>
                )}
                {selected.category === 'table' && !isPiece && !selected.auto && (
                  <div className="field">
                    큰 테이블 나누기 (가로 × 세로)
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      <input value={split.cols} onChange={(e) => setSplit({ ...split, cols: e.target.value })} inputMode="numeric" aria-label="가로 칸 수" style={{ width: 64 }} />
                      ×
                      <input value={split.rows} onChange={(e) => setSplit({ ...split, rows: e.target.value })} inputMode="numeric" aria-label="세로 칸 수" style={{ width: 64 }} />
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => {
                          const cols = Math.trunc(Number(split.cols));
                          const rows = Math.trunc(Number(split.rows));
                          if (!(cols >= 1 && rows >= 1 && cols * rows >= 2 && cols * rows <= 24)) return setError('나누기는 2~24칸으로 입력해 주세요');
                          setError(null);
                          updateEdits((e) => ({ ...e, splits: { ...e.splits, [selected.id]: { cols, rows } } }));
                          setSelectedId(null);
                        }}
                      >
                        나누기
                      </button>
                    </div>
                  </div>
                )}
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  {autoParent && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        updateEdits((e) => ({ ...e, noAutoSplit: [...e.noAutoSplit, autoParent] }));
                        setSelectedId(autoParent);
                      }}
                    >
                      자동 나누기 취소
                    </button>
                  )}
                  {autoSplitOff && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        updateEdits((e) => ({ ...e, noAutoSplit: e.noAutoSplit.filter((id) => id !== selected.id) }));
                        setSelectedId(null);
                      }}
                    >
                      의자 기준으로 자동 나누기
                    </button>
                  )}
                  {pieceParent && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => {
                        updateEdits((e) => {
                          const splits = { ...e.splits };
                          delete splits[pieceParent];
                          return { ...e, splits };
                        });
                        setSelectedId(pieceParent);
                      }}
                    >
                      나누기 취소
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    onClick={() => {
                      editObject(selected.id, { deleted: true });
                      setSelectedId(null);
                    }}
                  >
                    삭제
                  </button>
                </div>
              </>
            ) : (
              <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                평면도에서 잘못 잡힌 물체를 눌러 종류·역할을 바꾸거나 지워요. 빠진 책상은 추가해요.
              </p>
            )}
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="button" className={`btn btn-sm ${adding === 'table' ? 'btn-primary' : ''}`} onClick={() => setAdding(adding === 'table' ? null : 'table')}>
                + 책상
              </button>
              <button type="button" className={`btn btn-sm ${adding === 'chair' ? 'btn-primary' : ''}`} onClick={() => setAdding(adding === 'chair' ? null : 'chair')}>
                + 의자
              </button>
            </div>
          </section>
        </div>
      </div>

      <div className="actions">
        <div style={{ display: 'flex', gap: 8 }}>
          <Link to="/setup/room" className="btn">
            ← 영상으로 등록
          </Link>
          <button
            type="button"
            className="btn"
            onClick={async () => {
              if (hasEdits(draft.edits) && !(await confirm({ title: '다른 파일을 올릴까요?', message: '수정한 내용이 사라져요.', confirmLabel: '다른 파일 올리기', danger: true }))) return;
              markerRun?.abort.abort();
              setScanZip(null);
              setDraft(null);
              setSelectedId(null);
              setAdding(null);
            }}
          >
            다른 파일 올리기
          </button>
          <button
            type="button"
            className="btn"
            disabled={!hasEdits(draft.edits)}
            onClick={async () => {
              if (!(await confirm({ title: '스캔 원본으로 되돌릴까요?', message: '수정한 내용을 모두 지워요.', confirmLabel: '원본으로 되돌리기', danger: true }))) return;
              updateEdits(() => EMPTY_EDITS);
              setSelectedId(null);
            }}
          >
            원본으로 되돌리기
          </button>
        </div>
        <div className="right">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          {/* 서버 감독관은 본부가 정한 고사실 이름을 쓴다 */}
          {!managed && (
            <label className="field" style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              고사실 이름
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="교육장 A" style={{ width: 160 }} />
            </label>
          )}
          <button className="btn btn-primary" disabled={busy || twin.seats.length === 0} onClick={confirmLayout}>
            {busy ? '만드는 중…' : `${twin.seats.length}석으로 배치 확인 →`}
          </button>
        </div>
      </div>
    </Page>
  );
}
