import { useEffect, useMemo, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, useNavigate } from 'react-router-dom';
import { api, type RoomLayout, type SensorPlacement, type Zone } from '../../api';
import { FloorPlan, layoutPlanProps } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupSteps } from '../../components/SetupSteps';
import { SetupHead } from '../../components/Stepper';
import { Modal } from '../../components/ui';
import { useUnsavedChangesGuard } from '../../components/UnsavedChangesGuard';
import { defaultSensorPlacements, defaultZones, round2, withMarkerSensors } from '../../lib/grid';
import { buildTwin } from '../../lib/scan';
import { loadDraft } from '../../lib/scan/draftStore';
import { badHeightSensors, heightErrorText, isBadHeight, isPlacementChanged } from '../../lib/placement';
import { errorMessage, useAsync } from '../../lib/useAsync';
import { addSensorPlacement, canRemoveSensor, MIN_USED_SENSORS, removeSensorPlacement, unplacedSensors } from '../../lib/sensorUse';
import './placement.css';

const TITLE = '센서·구역 지정';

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
  const [sensors, setSensors] = useState<SensorPlacement[]>([]);
  const [zones, setZones] = useState<Zone[]>([]);
  const [drawing, setDrawing] = useState(false);
  // 높이 오류는 저장을 눌렀을 때부터 보여 주고, 값이 모두 맞으면 사라진다. 서버 저장 오류는 따로 둔다
  const [checkHeights, setCheckHeights] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [baseline, setBaseline] = useState<Pick<RoomLayout, 'sensors' | 'zones'> | null>(null);
  const [resetOpen, setResetOpen] = useState(false);

  useEffect(() => {
    const l = home.data?.layout;
    if (!l) return;
    setBaseline(l);
    setSensors(l.sensors);
    setZones(l.zones);
  }, [home.data]);

  const room = home.data?.room;
  const layout = home.data?.layout;
  const nodes = home.data?.sensors ?? [];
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

  if (home.data && (!room || !layout))
    return (
      <Page crumbs={['감독관', TITLE]}>
        <SetupHead step={3} title={TITLE} done={0} />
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
  if (!room || !layout)
    return (
      <Page crumbs={['감독관', TITLE]}>
        <p className="muted">{home.error ?? '불러오는 중…'}</p>
      </Page>
    );

  const collection = zones.find((z) => z.zoneType === 'collection');
  const proctor = zones.find((z) => z.zoneType === 'proctor');
  const placedCount = sensors.length + (collection ? 1 : 0) + (proctor ? 1 : 0);
  const total = sensors.length + 2;
  const sensorName = (s: SensorPlacement) => nodes.find((n) => n.sensorNodeId === s.sensorNodeId)?.name ?? `S${s.anchorNo}`;
  const heightError = checkHeights ? heightErrorText(badSensors.map(sensorName)) : null;

  /** 높이를 바꾼다. 저장 때 띄운 높이 오류는 잘못된 센서가 하나도 남지 않을 때만 내린다 */
  const setHeight = (id: number, heightM: number) => {
    const next = sensors.map((x) => (x.sensorNodeId === id ? { ...x, heightM } : x));
    setSensors(next);
    if (checkHeights && badHeightSensors(next).length === 0) setCheckHeights(false);
  };

  /** 센서를 뺀다. 최소 센서 수는 남기고, 남은 센서 높이가 모두 맞으면 높이 오류를 내린다 */
  const removeSensor = (id: number) => {
    const next = removeSensorPlacement(sensors, id);
    setSensors(next);
    if (checkHeights && badHeightSensors(next).length === 0) setCheckHeights(false);
  };
  const addSensor = (id: number) =>
    setSensors(addSensorPlacement(sensors, id, nodes.map((n) => n.sensorNodeId), room.widthM, room.depthM));
  const removable = canRemoveSensor(sensors);
  const addable = unplacedSensors(nodes, sensors);

  const save = async () => {
    if (badSensors.length > 0) {
      setCheckHeights(true);
      return;
    }
    setBusy(true);
    setSaveError(null);
    try {
      await api.savePlacement(sensors, zones);
      // 다음 화면으로 이동하기 전에 차단 조건을 해제한다.
      flushSync(() => {
        setBaseline({ sensors, zones });
        setBusy(false);
      });
      navigate('/setup/baseline');
    } catch (err) {
      setSaveError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const goBack = () => {
    if (busy) return;
    navigate('/setup/sensors');
  };

  /** 센서는 기본 위치(마커로 찾은 센서는 그 자리)로, 스캔에서 온 문·고정 구역 등은 두고 수거함·감독관만 기본 위치로 */
  const reset = () => {
    setSensors(withMarkerSensors(defaultSensorPlacements(room.widthM, room.depthM, nodes.map((n) => n.sensorNodeId)), markerSensors));
    const scanned = zones.filter((z) => z.zoneType !== 'collection' && z.zoneType !== 'proctor');
    setZones([...scanned, ...defaultZones(room.widthM, room.depthM, layout.seats, scanned, layout.deskWM, layout.deskDM)]);
    setDrawing(false);
    setResetOpen(false);
    // 기본 위치의 높이는 모두 범위 안이라 남은 높이 오류도 내린다
    setCheckHeights(false);
  };

  const proctorSide = proctor ? (proctor.xM + proctor.wM / 2 > room.widthM / 2 ? '교탁 우측' : '교탁 좌측') : '-';

  return (
    <Page crumbs={['감독관', TITLE]} className="placement-page">
      <header className="setup-heading placement-heading">
        {/* 고사실 등록과 같은 단계 표시. 시험 준비 03 센서 연결 → 04 센서·구역 지정 → 05 기준선 측정 */}
        <SetupSteps current="placement" />
        <h1>{TITLE}</h1>
        <p>평면도에서 센서와 구역을 실제 설치 위치에 맞춰 주세요.</p>
      </header>
      <div className="grid-main placement-grid">
        <section className="card placement-canvas">
          <p className="card-label">
            배치 현황 <span>{drawing ? '수거함 구역을 끌어서 그려 주세요' : `${room.name} · 좌석 ${layout.seats.length}개`}</span>
          </p>
          <FloorPlan
            widthM={room.widthM}
            depthM={room.depthM}
            {...layoutPlanProps(layout)}
            seats={layout.seats}
            sensors={sensors}
            sensorNodes={nodes}
            zones={zones}
            draggable={{ sensor: !busy, zone: !busy }}
            drawing={drawing && !busy}
            onMove={(kind, id, x, y) => {
              if (busy) return;
              if (kind === 'sensor') setSensors((list) => list.map((s) => (String(s.sensorNodeId) === id ? { ...s, posXM: x, posYM: y } : s)));
              if (kind === 'zone')
                setZones((list) =>
                  list.map((z) => (z.zoneId === id ? { ...z, xM: round2(Math.min(x, room.widthM - z.wM)), yM: round2(Math.min(y, room.depthM - z.hM)) } : z)),
                );
            }}
            onDraw={(r) => {
              if (busy) return;
              setZones((list) => [...list.filter((z) => z.zoneType !== 'collection'), { zoneId: 'z-collection', zoneType: 'collection', label: '수거함', ...r }]);
              setDrawing(false);
            }}
          />
          {/* 평면도와 같은 색·테두리로 그린다 (index.css 의 .floor .sensor-dot / .zone / .proctor) */}
          <div className="placement-legend" aria-label="평면도 범례">
            <span className="legend-sensor">센서</span>
            <span className="legend-collection">수거함 구역</span>
            <span className="legend-proctor">감독관 위치</span>
          </div>
          <p className="placement-hint">센서와 구역을 끌어서 옮기고, 수거함 구역은 다시 그릴 수 있어요.</p>
        </section>

        <section className="card placement-settings">
          <p className="card-label">
            위치 설정{' '}
            <span style={{ color: placedCount === total ? 'var(--green)' : undefined }}>
              {placedCount} / {total}
            </span>
          </p>
          <p className="placement-summary">
            센서 {sensors.length}개 · 구역 {[collection, proctor].filter(Boolean).length}개
          </p>
          <fieldset disabled={busy} className="placement-fields">
            {sensors.map((s) => (
              <div className="kv" key={s.sensorNodeId} style={{ alignItems: 'center', gap: 8 }}>
                <span style={{ color: 'var(--ink)', fontSize: 14, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ width: 6, height: 6, borderRadius: 3, background: 'var(--blue)' }} />
                  {sensorName(s)}
                  {atMarker(s) && <span className="badge badge-green">마커</span>}
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }} className="muted">
                  {s.posXM.toFixed(1)}, {s.posYM.toFixed(1)} m · 높이
                  <input
                    aria-label={`${sensorName(s)} 설치 높이`}
                    aria-invalid={checkHeights && isBadHeight(s)}
                    value={s.heightM}
                    onChange={(e) => {
                      const h = Number(e.target.value);
                      if (!Number.isNaN(h)) setHeight(s.sensorNodeId, h);
                    }}
                    style={{ width: 56, padding: '3px 6px', border: `1px solid ${checkHeights && isBadHeight(s) ? 'var(--red)' : 'var(--line)'}`, borderRadius: 6, fontSize: 12 }}
                    type="number"
                    step="0.1"
                    min="0"
                    max="5"
                  />
                  <Check />
                  <button
                    type="button"
                    className="btn btn-sm placement-sensor-remove"
                    aria-label={`${sensorName(s)} 삭제`}
                    title={removable ? '이 센서를 쓰지 않아요' : `센서는 ${MIN_USED_SENSORS}개 이상 있어야 해요`}
                    disabled={!removable}
                    onClick={() => removeSensor(s.sensorNodeId)}
                  >
                    삭제
                  </button>
                </span>
              </div>
            ))}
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
            <div className="kv">
              <span style={{ color: 'var(--ink)', fontSize: 14, fontWeight: 600 }}>수거함 구역</span>
              <span className="muted" style={{ fontSize: 12, display: 'flex', gap: 8, alignItems: 'center' }}>
                {collection ? `${collection.wM.toFixed(1)} × ${collection.hM.toFixed(1)} m` : '없음'} {collection && <Check />}
              </span>
            </div>
            <div className="kv">
              <span style={{ color: 'var(--ink)', fontSize: 14, fontWeight: 600 }}>감독관 위치</span>
              <span className="muted" style={{ fontSize: 12, display: 'flex', gap: 8, alignItems: 'center' }}>
                {proctorSide} {proctor && <Check />}
              </span>
            </div>
            <p className="muted" style={{ fontSize: 12, lineHeight: 1.6, margin: '10px 0 16px' }}>
              센서 높이는 바닥에서 잰 값이에요. 위치 추정에서 센서와 수험생 사이 거리를 계산할 때 써요.
              <br />
              설치하지 않은 센서는 삭제해 주세요. 남은 센서만 연결·위치 추정에 써요 (최소 {MIN_USED_SENSORS}개).
              {markerSensors.length > 0 && (
                <>
                  <br />
                  <b style={{ color: 'var(--ink)' }}>마커</b> 표시는 스캔 사진의 받침 시트로 찾은 위치예요. 실제 센서가 시트보다 높이 있으면 높이를 고쳐 주세요.
                </>
              )}
            </p>
            {heightError && (
              <p className="error-text" role="alert">
                {heightError}
              </p>
            )}
            <div className="placement-tools">
              <button type="button" className={`btn btn-sm ${drawing ? 'btn-primary' : ''}`} onClick={() => setDrawing((d) => !d)}>
                {drawing ? '그리기 취소' : '구역 다시 그리기'}
              </button>
              <button type="button" className="btn btn-sm" onClick={() => setResetOpen(true)}>
                초기화
              </button>
            </div>
          </fieldset>
        </section>
      </div>

      <div className="actions">
        <button type="button" className="btn" disabled={busy} onClick={goBack}>
          ← 이전
        </button>
        <div className="right">
          {saveError && (
            <p className="error-text" role="alert">
              {saveError}
            </p>
          )}
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>
            {busy ? '저장 중…' : '저장 · 기준선'}
          </button>
        </div>
      </div>

      {guard.dialog}
      <Modal
        open={resetOpen && !guard.blocked}
        title="센서와 구역을 기본 위치로 되돌릴까요?"
        className="placement-modal"
        onClose={() => setResetOpen(false)}
        actions={
          <>
            <button type="button" className="btn" onClick={() => setResetOpen(false)}>
              취소
            </button>
            <button type="button" className="btn btn-primary" onClick={reset}>
              초기화
            </button>
          </>
        }
      >
        <p>센서와 수거함·감독관 구역이 기본 위치로 돌아가요.</p>
        <p>문·고정 구역 등 영상에서 찾은 구역은 그대로 두고, 저장하기 전까지는 반영되지 않아요.</p>
      </Modal>
    </Page>
  );
}
