import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type SensorPlacement, type Zone } from '../../api';
import { FloorPlan, layoutPlanProps } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { defaultSensorPlacements, defaultZones, round2, withMarkerSensors } from '../../lib/grid';
import { buildTwin } from '../../lib/scan';
import { loadDraft } from '../../lib/scan/draftStore';
import { errorMessage, useAsync } from '../../lib/useAsync';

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
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const l = home.data?.layout;
    if (!l) return;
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

  if (home.data && (!room || !layout))
    return (
      <Page crumbs={['감독관', '고사실']}>
        <SetupHead step={3} title="센서 · 구역 지정" done={0} />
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
  if (!room || !layout) return <Page crumbs={['감독관', '고사실']}><p className="muted">{home.error ?? '불러오는 중…'}</p></Page>;

  const collection = zones.find((z) => z.zoneType === 'collection');
  const proctor = zones.find((z) => z.zoneType === 'proctor');
  const placedCount = sensors.length + (collection ? 1 : 0) + (proctor ? 1 : 0);
  const total = nodes.length + 2;

  const save = async () => {
    // 설치 높이는 입력칸 범위(0~5 m) 안이어야 저장한다
    const badHeight = sensors.find((s) => !(s.heightM >= 0 && s.heightM <= 5));
    if (badHeight) {
      const name = nodes.find((n) => n.sensorNodeId === badHeight.sensorNodeId)?.name ?? `S${badHeight.anchorNo}`;
      setError(`${name} 설치 높이는 0~5 m 사이로 적어 주세요`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.savePlacement(sensors, zones);
      navigate('/setup/baseline');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const proctorSide = proctor ? (proctor.xM + proctor.wM / 2 > room.widthM / 2 ? '교탁 우측' : '교탁 좌측') : '-';

  return (
    <Page crumbs={['감독관', '고사실', room.name]}>
      <SetupHead step={3} title="센서 · 구역 지정" roomName={room.name} />
      <div className="grid-main">
        <section className="card">
          <p className="card-label">
            FLOOR <span>{drawing ? '수거함 구역을 끌어서 그리세요' : 'DRAG NODES & ZONES'}</span>
          </p>
          <FloorPlan
            widthM={room.widthM}
            depthM={room.depthM}
            {...layoutPlanProps(layout)}
            seats={layout.seats}
            sensors={sensors}
            sensorNodes={nodes}
            zones={zones}
            draggable={{ sensor: true, zone: true }}
            drawing={drawing}
            onMove={(kind, id, x, y) => {
              if (kind === 'sensor') setSensors((list) => list.map((s) => (String(s.sensorNodeId) === id ? { ...s, posXM: x, posYM: y } : s)));
              if (kind === 'zone')
                setZones((list) =>
                  list.map((z) => (z.zoneId === id ? { ...z, xM: round2(Math.min(x, room.widthM - z.wM)), yM: round2(Math.min(y, room.depthM - z.hM)) } : z)),
                );
            }}
            onDraw={(r) => {
              setZones((list) => [...list.filter((z) => z.zoneType !== 'collection'), { zoneId: 'z-collection', zoneType: 'collection', label: '수거함', ...r }]);
              setDrawing(false);
            }}
          />
        </section>

        <section className="card">
          <p className="card-label">
            PLACEMENT{' '}
            <span style={{ color: placedCount === total ? 'var(--green)' : undefined }}>
              {placedCount} / {total}
            </span>
          </p>
          {sensors.map((s) => {
            const node = nodes.find((n) => n.sensorNodeId === s.sensorNodeId);
            return (
              <div className="kv" key={s.sensorNodeId} style={{ alignItems: 'center', gap: 8 }}>
                <span style={{ color: 'var(--ink)', fontSize: 14, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span style={{ width: 6, height: 6, borderRadius: 3, background: 'var(--blue)' }} />
                  {node?.name ?? `S${s.anchorNo}`}
                  {atMarker(s) && <span className="badge badge-green">마커</span>}
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }} className="muted">
                  {s.posXM.toFixed(1)}, {s.posYM.toFixed(1)} m · 높이
                  <input
                    aria-label={`${node?.name} 설치 높이`}
                    value={s.heightM}
                    onChange={(e) => {
                      const h = Number(e.target.value);
                      if (!Number.isNaN(h)) setSensors((list) => list.map((x) => (x.sensorNodeId === s.sensorNodeId ? { ...x, heightM: h } : x)));
                    }}
                    style={{ width: 56, padding: '3px 6px', border: '1px solid var(--line)', borderRadius: 6, fontSize: 12 }}
                    type="number"
                    step="0.1"
                    min="0"
                    max="5"
                  />
                  <Check />
                </span>
              </div>
            );
          })}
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
            {markerSensors.length > 0 && (
              <>
                <br />
                <b style={{ color: 'var(--ink)' }}>마커</b> 표시는 스캔 사진의 받침 시트로 찾은 위치예요. 실제 센서가 시트보다 높이 있으면 높이를 고쳐 주세요.
              </>
            )}
          </p>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className={`btn btn-sm ${drawing ? 'btn-primary' : ''}`} onClick={() => setDrawing((d) => !d)}>
              {drawing ? '그리기 취소' : '구역 다시 그리기'}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setSensors(withMarkerSensors(defaultSensorPlacements(room.widthM, room.depthM, nodes.map((n) => n.sensorNodeId)), markerSensors));
                // 스캔에서 온 문·고정 구역 등은 두고 수거함·감독관만 기본 위치로
                const scanned = zones.filter((z) => z.zoneType !== 'collection' && z.zoneType !== 'proctor');
                setZones([...scanned, ...defaultZones(room.widthM, room.depthM, layout.seats, scanned, layout.deskWM, layout.deskDM)]);
              }}
            >
              초기화
            </button>
          </div>
        </section>
      </div>

      <div className="actions">
        <button type="button" className="btn" onClick={() => navigate('/setup/sensors')}>
          ← 이전
        </button>
        <div className="right">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>
            {busy ? '저장 중…' : '저장 · 기준선 →'}
          </button>
        </div>
      </div>
    </Page>
  );
}
