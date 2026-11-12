import { useEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, useNavigate } from 'react-router-dom';
import { api, type RoomLayout, type SensorPlacement, type Zone } from '../../api';
import { mirrorPlacementToMock, saveRoomSensorPlacements } from '../../api/placementSync';
import { isServerProctor, loadProctorWorkspace } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { FloorPlan, layoutPlanProps } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupSteps } from '../../components/SetupSteps';
import { SetupHead } from '../../components/Stepper';
import { Modal } from '../../components/ui';
import { useUnsavedChangesGuard } from '../../components/UnsavedChangesGuard';
import { defaultZones, round2 } from '../../lib/grid';
import { buildTwin } from '../../lib/scan';
import { loadDraft } from '../../lib/scan/draftStore';
import { badHeightSensors, heightErrorText, isBadHeight, isPlacementChanged, MAX_SENSOR_HEIGHT_M, MIN_SENSOR_HEIGHT_M } from '../../lib/placement';
import { errorMessage, useAsync } from '../../lib/useAsync';
import { addSensorPlacement, canRemoveSensor, MIN_USED_SENSORS, removeSensorPlacement, unplacedSensors } from '../../lib/sensorUse';
import './placement.css';

const TITLE = '센서·구역 지정';

/** 수거함 구역은 쓰지 않는다 (S15P31B104-199). 저장된 배치에 있어도 이 화면에서 빼고, 저장하면 지워진다 */
const withoutCollection = (zones: Zone[]) => zones.filter((z) => z.zoneType !== 'collection');

/** 실행 취소 한 단계에 남기는 값 */
type Snapshot = { sensors: SensorPlacement[]; zones: Zone[] };
/** 실행 취소 단축키 표시. Mac 은 ⌘ (배치 확인 화면과 같다) */
const UNDO_KBD = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘Z' : 'Ctrl Z';

function Check() {
  return (
    <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="var(--green)" strokeWidth="1.8" aria-label="지정됨">
      <path d="M2.5 6.2 5 8.5l4.5-5" />
    </svg>
  );
}

export function PlacementPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  // 서버 감독관: 센서 목록·설치 위치는 서버 고사실 센서를 쓰고, 저장도 서버에 한다 (S15P31B104-199).
  // 감독관 위치 같은 구역과 고사실 평면은 지금처럼 목업 세션(서버 배치를 옮겨 둔 것)에서 읽는다
  const { user } = useAuth();
  const managed = isServerProctor(user);
  const server = useAsync(() => (managed ? loadProctorWorkspace() : Promise.resolve(null)));
  const [sensors, setSensors] = useState<SensorPlacement[]>([]);
  const [zones, setZones] = useState<Zone[]>([]);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [baseline, setBaseline] = useState<Pick<RoomLayout, 'sensors' | 'zones'> | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  // 목록에서 고른 센서와 지금 가리킨 센서. 평면도에서 같은 센서 둘레를 강조한다
  const [picked, setPicked] = useState<number | null>(null);
  const [hovered, setHovered] = useState<number | null>(null);
  // 실행 취소. 끌기 한 번·높이 칸 입력 한 번을 한 단계로 묶는다 (최대 50단계)
  const [history, setHistory] = useState<Snapshot[]>([]);
  const moving = useRef(false);
  const heightStart = useRef<Snapshot | null>(null);

  useEffect(() => {
    const l = home.data?.layout;
    if (!l || (managed && !server.data)) return;
    const zs = withoutCollection(l.zones);
    // 서버에 저장된 설치 위치가 있으면 그것을, 아직 하나도 없으면(처음 지정) 목업 세션의 기본 위치를 쓴다
    const serverSensors = server.data?.layout?.sensors ?? [];
    const ss = managed && serverSensors.length ? serverSensors : l.sensors;
    setBaseline({ sensors: ss, zones: zs });
    setSensors(ss);
    setZones(zs);
  }, [home.data, server.data, managed]);

  const room = home.data?.room;
  const layout = home.data?.layout;
  // 서버 감독관은 서버에 등록된 센서(이름·번호가 센서 연결 화면과 같다), 목업은 목업 센서
  const nodes = (managed ? server.data?.sensors : home.data?.sensors) ?? [];
  // 스캔 사진 마커로 찾은 센서 위치. 확인 중인 스캔이 지금 교실과 같은 크기일 때만 쓴다
  const markerSensors = useMemo(() => {
    const d = loadDraft();
    if (!d?.scan.markers || !room || layout?.source !== 'scan') return [];
    const t = buildTwin(d.scan, d.edits);
    return t.room.widthM === room.widthM && t.room.depthM === room.depthM ? t.sensors : [];
  }, [room, layout]);
  const atMarker = (s: SensorPlacement) =>
    markerSensors.some((m) => m.sensorNodeId === s.sensorNodeId && Math.abs(m.posXM - s.posXM) < 0.02 && Math.abs(m.posYM - s.posYM) < 0.02);

  const badSensors = badHeightSensors(sensors);
  // 저장된 값과 같으면 초기화·복원 뒤에도 이탈 경고를 띄우지 않는다.
  const dirty = !!baseline && isPlacementChanged(baseline, { sensors, zones });
  const guard = useUnsavedChangesGuard(dirty, busy, 'placement-modal');

  /** 바꾸기 전 상태를 실행 취소 한 단계로 남긴다 */
  const record = (snap: Snapshot = { sensors, zones }) => setHistory((items) => [...items.slice(-49), snap]);
  const undo = () => {
    if (busy || history.length === 0) return;
    const prev = history[history.length - 1];
    setSensors(prev.sensors);
    setZones(prev.zones);
    setHistory((items) => items.slice(0, -1));
  };
  // Ctrl+Z(⌘Z). 높이 칸에서는 칸 자체의 되돌리기를 쓰게 두고, 모달이 열려 있으면 쓰지 않는다
  const undoKey = useRef(undo);
  undoKey.current = undo;
  const keyOff = busy || resetOpen || guard.blocked;
  useEffect(() => {
    if (keyOff) return;
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.code !== 'KeyZ') return;
      const t = e.target;
      if (t instanceof HTMLElement && (t.isContentEditable || t.closest('input, textarea, select'))) return;
      e.preventDefault();
      undoKey.current();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [keyOff]);

  if (home.data && (!room || !layout))
    return (
      <Page crumbs={['감독관', TITLE]}>
        <SetupHead step={2} title={TITLE} done={0} />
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
  if (!room || !layout || (managed && !server.data))
    return (
      <Page crumbs={['감독관', TITLE]}>
        <p className="muted">{home.error ?? server.error ?? '불러오는 중…'}</p>
      </Page>
    );

  const proctor = zones.find((z) => z.zoneType === 'proctor');
  const placedCount = sensors.length + (proctor ? 1 : 0);
  const total = sensors.length + 1;
  /** 이름이 같은 센서가 여러 개면 목록 순서대로 (2)·(3)을 붙여 구분한다 */
  const sensorName = (s: SensorPlacement) => {
    const name = nodes.find((n) => n.sensorNodeId === s.sensorNodeId)?.name ?? `S${s.anchorNo}`;
    const same = sensors.filter((x) => (nodes.find((n) => n.sensorNodeId === x.sensorNodeId)?.name ?? `S${x.anchorNo}`) === name);
    const k = same.findIndex((x) => x.sensorNodeId === s.sensorNodeId);
    return same.length > 1 && k > 0 ? `${name} (${k + 1})` : name;
  };
  // 높이는 적는 동안 바로 확인한다. 잘못된 칸은 빨간 테두리, 아래에 고칠 센서 이름
  const heightError = heightErrorText(badSensors.map(sensorName));

  const setHeight = (id: number, heightM: number) => setSensors(sensors.map((x) => (x.sensorNodeId === id ? { ...x, heightM } : x)));
  /** 높이 칸을 떠날 때 값이 바뀌었으면 입력 한 번을 실행 취소 한 단계로 남긴다 */
  const commitHeight = () => {
    const start = heightStart.current;
    heightStart.current = null;
    if (start && start.sensors !== sensors) record(start);
  };

  /** 센서를 뺀다. 최소 센서 수는 남긴다 */
  const removeSensor = (id: number) => {
    record();
    setSensors(removeSensorPlacement(sensors, id));
    if (picked === id) setPicked(null);
  };
  const addSensor = (id: number) => {
    record();
    setSensors(addSensorPlacement(sensors, id, nodes.map((n) => n.sensorNodeId), room.widthM, room.depthM));
    setPicked(id);
  };
  const removable = canRemoveSensor(sensors);
  const addable = unplacedSensors(nodes, sensors);

  /** 기본 감독관 위치 (교탁 옆 빈자리) */
  const defaultProctor = (others: Zone[]) =>
    defaultZones(room.widthM, room.depthM, layout.seats, others, layout.deskWM, layout.deskDM).filter((z) => z.zoneType === 'proctor');
  const placeProctor = () => {
    record();
    setZones([...zones, ...defaultProctor(zones)]);
  };

  const save = async () => {
    if (badSensors.length > 0) {
      document.querySelector<HTMLInputElement>('.placement-height[aria-invalid="true"]')?.focus();
      return;
    }
    setBusy(true);
    setSaveError(null);
    try {
      if (managed && server.data) {
        // 센서는 서버에 저장해 센서 연결 화면과 맞추고, 구역·진행 표시는 목업 세션에 남긴다
        const ws = server.data;
        await saveRoomSensorPlacements(ws.serverRoom.roomId, ws.serverRoom.layout, sensors);
        mirrorPlacementToMock(sensors, zones);
      } else await api.savePlacement(sensors, zones);
      // 다음 화면으로 이동하기 전에 차단 조건을 해제한다.
      flushSync(() => {
        setBaseline({ sensors, zones });
        setBusy(false);
      });
      navigate('/setup/sensors');
    } catch (err) {
      setSaveError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const goBack = () => {
    if (busy) return;
    navigate('/setup/layout');
  };

  /** 마지막으로 저장한 상태(화면에 들어왔을 때)로 되돌린다. 센서 목록·위치·높이·감독관 위치 모두 */
  const revert = () => {
    // 초기화한 것도 실행 취소로 다시 살릴 수 있게 남긴다
    record();
    if (baseline) {
      setSensors(baseline.sensors);
      setZones(baseline.zones);
    }
    setPicked(null);
    setResetOpen(false);
  };

  const proctorSide = proctor ? (proctor.xM + proctor.wM / 2 > room.widthM / 2 ? '교탁 우측' : '교탁 좌측') : null;

  return (
    <Page crumbs={['감독관', TITLE]} className="placement-page">
      <header className="setup-heading placement-heading">
        {/* 고사실 등록과 같은 단계 표시. 시험 준비 03 센서·구역 지정 → 04 센서 연결 → 05 기준선 측정 */}
        <SetupSteps current="placement" />
        <h1>{TITLE}</h1>
        <p>평면도에서 센서와 감독관 위치를 실제 설치 위치에 맞춰 주세요.</p>
      </header>
      <div className="grid-main placement-grid">
        <section className="card placement-canvas">
          {/* 평면도 머리: 고사실 · 좌석 수와 평면도 도구 */}
          <div className="placement-canvas-head">
            <p className="card-label">
              배치 현황 <span>{`${room.name} · 좌석 ${layout.seats.length}개`}</span>
            </p>
            {/* 평면도에서 한 편집을 한 단계씩 되돌린다. 저장 전 변경을 모두 버리는 초기화는 아래 저장 옆에 둔다 */}
            <button type="button" className="btn btn-sm" disabled={busy || history.length === 0} onClick={undo} title={`실행 취소 (${UNDO_KBD})`}>
              실행 취소
            </button>
          </div>
          <FloorPlan
            widthM={room.widthM}
            depthM={room.depthM}
            {...layoutPlanProps(layout)}
            seats={layout.seats}
            sensors={sensors}
            sensorNodes={nodes}
            zones={zones}
            draggable={{ sensor: !busy, zone: !busy }}
            onMoveEnd={() => {
              moving.current = false;
            }}
            focusSensorId={hovered ?? picked}
            onSensorPick={(id) => {
              setPicked(id);
              // 평면도에서 고른 센서가 목록 밖이면 목록만 그 줄까지 내린다
              document.querySelector(`.placement-sensor[data-sensor="${id}"]`)?.scrollIntoView({ block: 'nearest' });
            }}
            onMove={(kind, id, x, y) => {
              if (busy) return;
              // 끌기 한 번(누른 뒤 놓을 때까지)을 실행 취소 한 단계로
              if (!moving.current) record();
              moving.current = true;
              if (kind === 'sensor') setSensors((list) => list.map((s) => (String(s.sensorNodeId) === id ? { ...s, posXM: x, posYM: y } : s)));
              if (kind === 'zone')
                setZones((list) =>
                  list.map((z) => (z.zoneId === id ? { ...z, xM: round2(Math.min(x, room.widthM - z.wM)), yM: round2(Math.min(y, room.depthM - z.hM)) } : z)),
                );
            }}
          />
          {/* 평면도와 같은 색·테두리로 그린다 (index.css 의 .floor .sensor-dot / .proctor) */}
          <div className="placement-legend" aria-label="평면도 범례">
            <span className="legend-sensor">센서</span>
            <span className="legend-proctor">감독관 위치</span>
          </div>
          <p className="placement-hint">
            센서와 감독관 위치를 끌어서 옮겨요. 센서를 누르면 오른쪽 목록에서 같은 센서가 표시돼요. 잘못 옮겼으면 실행 취소({UNDO_KBD})로 한 단계씩 되돌려요.
          </p>
        </section>

        <section className="card placement-settings">
          <p className="card-label">
            위치 설정{' '}
            <span style={{ color: placedCount === total ? 'var(--green)' : undefined }}>
              {placedCount} / {total}
            </span>
          </p>
          {/* 센서 연결 화면과 오갈 수 있게. 저장 안 한 변경이 있으면 이탈 확인 창이 먼저 뜬다 */}
          <div className="placement-summary-row">
            <p className="placement-summary">
              센서 {sensors.length}개 · 감독관 위치 {proctor ? '지정됨' : '미지정'}
            </p>
            <Link to="/setup/sensors" className="btn btn-sm">
              연결 상태 보기 →
            </Link>
          </div>
          <fieldset disabled={busy} className="placement-fields">
            <ul className="placement-sensor-list" aria-label="센서 목록">
              {sensors.map((s) => {
                const bad = isBadHeight(s);
                const on = s.sensorNodeId === picked;
                return (
                  <li
                    key={s.sensorNodeId}
                    className={`kv placement-sensor ${on ? 'on' : ''}`}
                    aria-current={on ? 'true' : undefined}
                    onClick={() => setPicked(s.sensorNodeId)}
                    onPointerEnter={() => setHovered(s.sensorNodeId)}
                    onPointerLeave={() => setHovered(null)}
                    data-sensor={s.sensorNodeId}
                  >
                    <span className="placement-sensor-name">
                      <span className="placement-sensor-dot" />
                      {sensorName(s)}
                      {atMarker(s) && <span className="badge badge-green">마커</span>}
                    </span>
                    <span className="placement-sensor-height">
                      <label>
                        높이
                        <span className={`placement-height-field ${bad ? 'bad' : ''}`}>
                          <input
                            className="placement-height"
                            aria-label={`${sensorName(s)} 설치 높이 (m)`}
                            aria-invalid={bad}
                            title={`${MIN_SENSOR_HEIGHT_M}~${MAX_SENSOR_HEIGHT_M} m`}
                            value={s.heightM}
                            onFocus={() => {
                              setPicked(s.sensorNodeId);
                              heightStart.current = { sensors, zones };
                            }}
                            onBlur={commitHeight}
                            onChange={(e) => {
                              const h = Number(e.target.value);
                              if (Number.isNaN(h)) return;
                              // 포커스 없이 값이 바뀌어도(자동 입력 등) 입력 전 상태를 잡아 둔다
                              heightStart.current ??= { sensors, zones };
                              setHeight(s.sensorNodeId, h);
                            }}
                            type="number"
                            step="0.1"
                            min={MIN_SENSOR_HEIGHT_M}
                            max={MAX_SENSOR_HEIGHT_M}
                          />
                          m
                        </span>
                      </label>
                      {/* 높이가 맞을 때만 확인 표시 */}
                      <span className="placement-check">{!bad && <Check />}</span>
                      <button
                        type="button"
                        className="btn btn-sm placement-sensor-remove"
                        aria-label={`${sensorName(s)} 삭제`}
                        title={removable ? '이 센서를 쓰지 않아요' : `센서는 ${MIN_USED_SENSORS}개 이상 있어야 해요`}
                        disabled={!removable}
                        onClick={(e) => {
                          e.stopPropagation();
                          removeSensor(s.sensorNodeId);
                        }}
                      >
                        삭제
                      </button>
                    </span>
                  </li>
                );
              })}
            </ul>
            {heightError && (
              <p className="error-text placement-height-error" role="alert">
                {heightError}
              </p>
            )}
            {addable.length > 0 && (
              <div className="kv placement-sensor-add" style={{ alignItems: 'center', gap: 8 }}>
                <span className="muted" style={{ fontSize: 12 }}>
                  쓰지 않는 센서
                </span>
                <span style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {addable.map((n) => (
                    <button key={n.sensorNodeId} type="button" className="btn btn-sm" aria-label={`${n.name} 추가`} onClick={() => addSensor(n.sensorNodeId)}>
                      + {n.name}
                    </button>
                  ))}
                </span>
              </div>
            )}
            <div className="kv placement-proctor">
              <span style={{ color: 'var(--ink)', fontSize: 14, fontWeight: 600 }}>감독관 위치</span>
              {proctor ? (
                <span className="muted" style={{ fontSize: 12, display: 'flex', gap: 8, alignItems: 'center' }}>
                  {proctorSide} <Check />
                </span>
              ) : (
                // 감독관 위치가 없으면 기본 자리에 놓고, 평면도에서 끌어 옮기게 한다
                <button type="button" className="btn btn-sm btn-primary" onClick={placeProctor}>
                  감독관 위치 놓기
                </button>
              )}
            </div>
            <p className="muted placement-help">
              센서 높이는 바닥에서 잰 값이에요({MIN_SENSOR_HEIGHT_M}~{MAX_SENSOR_HEIGHT_M} m). 위치 추정에서 센서와 수험생 사이 거리를 계산할 때 써요.
              <br />
              설치하지 않은 센서는 삭제해 주세요. 남은 센서만 연결·위치 추정에 써요 (최소 {MIN_USED_SENSORS}개).
              {markerSensors.length > 0 && (
                <>
                  <br />
                  <b style={{ color: 'var(--ink)' }}>마커</b> 표시는 스캔 사진의 받침 시트로 찾은 위치예요. 실제 센서가 시트보다 높이 있으면 높이를 고쳐 주세요.
                </>
              )}
            </p>
          </fieldset>
        </section>
      </div>

      <div className="actions">
        <button type="button" className="btn" disabled={busy} onClick={goBack}>
          ← 이전 · 배치 확인
        </button>
        <div className="right">
          {saveError && (
            <p className="error-text" role="alert">
              {saveError}
            </p>
          )}
          {/* 저장과 짝인 "저장 전 변경 버리기". 드물게 쓰는 동작이라 글자 버튼으로 약하게. 바뀐 게 없으면 누를 수 없다 */}
          <button type="button" className="placement-reset" disabled={busy || !dirty} onClick={() => setResetOpen(true)}>
            초기화
          </button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>
            {busy ? '저장 중…' : '저장 · 센서 연결'}
          </button>
        </div>
      </div>

      {guard.dialog}
      <Modal
        open={resetOpen && !guard.blocked}
        title="저장한 상태로 초기화할까요?"
        className="placement-modal"
        onClose={() => setResetOpen(false)}
        actions={
          <>
            <button type="button" className="btn" onClick={() => setResetOpen(false)}>
              취소
            </button>
            <button type="button" className="btn btn-primary" onClick={revert}>
              초기화
            </button>
          </>
        }
      >
        <p>센서 목록·위치·높이와 감독관 위치가 마지막으로 저장한 값으로 돌아가요.</p>
        <p>저장한 뒤에 바꾼 내용은 사라져요.</p>
      </Modal>
    </Page>
  );
}
