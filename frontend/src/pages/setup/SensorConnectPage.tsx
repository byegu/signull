import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, type RoomLayout, type SensorExcludeReason, type SensorExclusion, type SensorNode } from '../../api';
import { pollUsedRoomSensors } from '../../api/placementSync';
import { installNo, isServerProctor, loadProctorWorkspace, type ProctorWorkspace } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { Page } from '../../components/Shell';
import { SetupSteps } from '../../components/SetupSteps';
import { Modal } from '../../components/ui';
import { affectedSeats, EXCLUDE_REASONS } from '../../lib/sensorExclude';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './sensors.css';

// 빌드 때 infra/sensor-forwarder 를 묶어 싣는 파일 (frontend/sensor-agent-zip.ts 의 SENSOR_AGENT_ZIP 과 같은 경로)
const SENSOR_AGENT_DOWNLOAD = 'downloads/signull-sensor.zip';

const STATUS_LABEL = { online: '연결됨', offline: '응답 없음', connecting: '연결 중', delayed: '응답 지연' } as const;

function ago(iso: string | null, now: number) {
  if (!iso) return '기록 없음';
  const sec = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (sec < 60) return `${sec}초 전`;
  if (sec < 3600) return `${Math.floor(sec / 60)}분 전`;
  return `${Math.floor(sec / 3600)}시간 전`;
}

const isExcluded = (node: SensorNode) => node.status !== 'online' && !!node.excluded;
const statusText = (node: SensorNode) => (isExcluded(node) ? '제외됨' : STATUS_LABEL[node.status]);
const statusKey = (node: SensorNode) => (isExcluded(node) ? 'excluded' : node.status);
const reasonLabel = (node: SensorNode) => EXCLUDE_REASONS.find((item) => item.key === node.excluded?.reason)?.label;
/** 실물 센서를 찾을 때 쓰는 장치 표시 (OBS-B01 같은 장치 ID, 없으면 MAC 끝자리) */
const deviceTag = (node: SensorNode) => (node.nodeUid ? `장치 ${node.nodeUid}` : `MAC ··:${node.macSuffix}`);
/** 목록 순서: 응답 없는 센서 → 지연·연결 중 → 제외 → 연결됨 */
const ORDER = { offline: 0, delayed: 1, connecting: 1, excluded: 2, online: 3 } as const;

/**
 * 저장된 설치 좌표로 위치 안내를 만든다. 좌표가 없으면 미입력으로 둔다(실험실 배치 안내를 추정해 넣지 않는다).
 * 원점은 고사실 FRONT_LEFT(앞-왼쪽), y 가 커질수록 뒤
 */
export function placementHint(layout: RoomLayout | null | undefined, room: { widthM: number; depthM: number } | null | undefined, sensorNodeId: number): string {
  const p = layout?.sensors.find((s) => s.sensorNodeId === sensorNodeId);
  if (!p || !room) return '설치 위치 미입력';
  return `${p.posYM < room.depthM / 2 ? '앞' : '뒤'} ${p.posXM < room.widthM / 2 ? '왼쪽' : '오른쪽'}`;
}
const NO_POSITION = '설치 위치 미입력';

export function SensorConnectPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const selectedRoomId = params.get('room') || undefined;
  const { user } = useAuth();
  // 서버 감독관: service-api 고사실 센서(현장 노트북 전달기가 올린 상태). 그 밖(목업 로그인)은 실제 센서와 연결할 수 없다 (S15P31B104-197)
  const managed = isServerProctor(user);
  const home = useAsync(() => (managed ? loadProctorWorkspace(selectedRoomId) : api.getHome()));
  const [serverNodes, setServerNodes] = useState<SensorNode[]>([]);
  // B-07a 제외는 서버 계약이 없어 이 화면에서만 기억한다. 다시 연결되면 isExcluded 가 자동으로 풀린다
  const [exclusions, setExclusions] = useState<Record<number, SensorExclusion>>({});
  const [pollError, setPollError] = useState<string | null>(null);
  // 센서 상태는 1초마다 자동으로 다시 읽는다. 마지막으로 읽은 때를 보여 줘 화면이 멈춘 게 아님을 알린다
  const [checkedAt, setCheckedAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [activeId, setActiveId] = useState<number | null>(null);
  // 상세를 펼친 센서. 상세는 그 줄 아래에 줄 전체 폭으로 연다
  const [detailId, setDetailId] = useState<number | null>(null);
  const [excluding, setExcluding] = useState(false);
  const [excludeOpen, setExcludeOpen] = useState(false);
  const [reason, setReason] = useState<SensorExcludeReason>('power');
  const [error, setError] = useState<string | null>(null);

  // [목업] heartbeat 구독. 실제 센서 연결로 바꾸면서 주석으로 남긴다 (S15P31B104-197)
  // useEffect(() => api.subscribeSensors(setNodes), []);
  const roomId = managed ? (home.data as ProctorWorkspace | null)?.serverRoom.roomId : undefined;
  useEffect(() => {
    if (!roomId) return;
    // 센서·구역 지정에서 뺀(사용 안 함) 센서는 목록과 연결 조건에서 뺀다 (S15P31B104-199)
    return pollUsedRoomSensors(
      roomId,
      (next) => {
        setServerNodes(next);
        setPollError(null);
        setCheckedAt(Date.now());
      },
      (err) => setPollError(errorMessage(err)),
    );
  }, [roomId]);
  const layout = home.data?.layout;
  const room = home.data?.room;
  const nodes = useMemo(() => {
    const list = serverNodes.map((node) => ({
      ...node,
      positionHint: placementHint(layout, room, node.sensorNodeId),
      excluded: node.status === 'online' ? null : (exclusions[node.sensorNodeId] ?? null),
    }));
    // 이름이 같은 센서는 (2)·(3)을 붙여 구분한다 (센서·구역 지정과 같다)
    const seen = new Map<string, number>();
    return list.map((node) => {
      const k = (seen.get(node.name) ?? 0) + 1;
      seen.set(node.name, k);
      return k > 1 ? { ...node, name: `${node.name} (${k})` } : node;
    });
  }, [serverNodes, exclusions, layout, room]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const online = nodes.filter((node) => node.status === 'online').length;
  const allOnline = nodes.length > 0 && online === nodes.length;
  // 등록된 센서가 있는데 하나도 응답하지 않으면 센서보다 현장 노트북 프로그램 쪽 문제다
  const noSignal = nodes.length > 0 && online === 0 && nodes.every((node) => node.status !== 'delayed' && node.status !== 'connecting');
  // B-07a 끊긴 센서 하나는 빼고 진행할 수 있다. 둘 이상 빠지면 위치 추정이 어려워 막는다
  const excluded = nodes.filter(isExcluded);
  const missing = nodes.filter((node) => node.status !== 'online' && !node.excluded);
  const ready = nodes.length > 0 && missing.length === 0 && excluded.length <= 1;
  const skipTarget = missing.length === 1 && excluded.length === 0 && missing[0].status === 'offline' ? missing[0] : null;
  const skipSeats = skipTarget && layout ? affectedSeats(layout, skipTarget.sensorNodeId) : [];
  // 크게 보여 줄 센서: 직접 고른 센서가 목록에 있으면 그대로, 없으면 미연결 → 제외 → 나머지 순
  const selectedNode = nodes.find((node) => node.sensorNodeId === activeId) ?? missing[0] ?? excluded[0] ?? nodes[0];
  const sorted = [...nodes].sort((a, b) => ORDER[statusKey(a)] - ORDER[statusKey(b)]);
  const busy = excluding;

  const exclude = async () => {
    if (!skipTarget || excluding) return;
    setExcluding(true);
    setError(null);
    try {
      // [목업] await api.excludeSensor(skipTarget.sensorNodeId, reason);
      // 세션 센서 제외 API(/sessions/{id}/sensor-exclusions)는 아직 501 이라 화면에서만 뺀다
      setExclusions((prev) => ({ ...prev, [skipTarget.sensorNodeId]: { reason, excludedAt: new Date().toISOString() } }));
      setExcludeOpen(false);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setExcluding(false);
    }
  };

  const openExclude = () => {
    setReason('power');
    setError(null);
    setExcludeOpen(true);
  };

  const heading = allOnline
    ? '센서가 모두 응답하고 있어요.'
    : noSignal
      ? '센서 신호가 들어오지 않아요. 현장 노트북 프로그램부터 확인해 주세요.'
      : ready
        ? '제외한 센서를 확인하고 다음 단계로 진행해 주세요.'
        : '응답하지 않는 센서부터 확인해 주세요.';
  const download = `${import.meta.env.BASE_URL}${SENSOR_AGENT_DOWNLOAD}`;
  const autoCheck = (
    <p className="sensor-auto" role="status">
      1초마다 자동으로 확인하고 있어요{checkedAt !== null && ` · 마지막 확인 ${ago(new Date(checkedAt).toISOString(), now)}`}
    </p>
  );

  return (
    <Page crumbs={['감독관', '센서 연결']} className="sensor-connect-page">
      <header className="setup-heading sensor-heading">
        {/* 고사실 등록과 같은 단계 표시. 시험 준비 03 센서·구역 지정 → 04 센서 연결 → 05 기준선 측정 */}
        <SetupSteps current="sensors" />
        <h1>센서 연결</h1>
        <p>{heading}</p>
      </header>
      {home.error && (
        <p className="error-text" role="alert">
          {home.error}
        </p>
      )}
      {!managed && (
        <p className="error-text" role="alert">
          실제 센서 상태는 서버 감독관 로그인에서만 볼 수 있어요. 감독관 코드로 다시 로그인해 주세요.
        </p>
      )}
      {pollError && (
        <p className="error-text" role="alert">
          센서 상태를 불러오지 못했어요 · {pollError}
        </p>
      )}

      <div className="sensor-connect-grid">
        <section className={`card sensor-main ${allOnline ? 'all-online' : ''}`}>
          <h2>{allOnline ? `센서 ${online}개 연결됨` : `연결 상태 · ${online} / ${nodes.length}`}</h2>
          {nodes.length === 0 ? (
            <p role="status">센서 응답을 기다리고 있어요.</p>
          ) : noSignal ? (
            // 응답 0개: 센서 하나하나가 아니라 신호를 올리는 노트북 프로그램부터 안내한다
            <div className="sensor-focus sensor-nosignal">
              <h3>센서 신호가 하나도 들어오지 않아요</h3>
              <ol className="sensor-check">
                <li>현장 노트북 바탕화면의 ‘Signull 센서 연결’ 창이 켜져 있는지 확인해 주세요.</li>
                <li>처음 쓰는 노트북(Windows, Python 3 필요)이면 프로그램을 받아 압축을 풀고 install.cmd 를 더블클릭하세요. 처음 열 때 이 화면에 로그인한 이름과 개인 접속 코드를 넣어요.</li>
                <li>창이 켜져 있는데도 응답이 없으면 센서 전원과 표시등을 확인해 주세요.</li>
              </ol>
              <div className="sensor-main-actions">
                {managed && (
                  <a className="btn btn-primary" href={download} download>
                    노트북 프로그램 받기
                  </a>
                )}
                {autoCheck}
              </div>
            </div>
          ) : allOnline ? (
            <p>모든 센서의 응답을 확인했어요.</p>
          ) : (
            selectedNode && <SensorFocus node={selectedNode} now={now} online={online} autoCheck={autoCheck} />
          )}

          {nodes.length > 0 && (
            <>
              {/* 센서를 빼거나 위치를 고치는 곳은 앞 단계(03 센서·구역 지정). 아래 "이전" 버튼으로 간다 */}
              <p className="sensor-small sensor-list-label">센서별 상태 · 응답 없는 센서가 위에 있어요</p>
              <ul className="sensor-list" aria-label="센서별 상태">
                {sorted.map((node) => {
                  const on = !allOnline && !noSignal && selectedNode?.sensorNodeId === node.sensorNodeId;
                  return (
                    <li key={node.sensorNodeId} className={`sensor-row is-${statusKey(node)} ${on ? 'on' : ''}`}>
                      <button
                        type="button"
                        className="sensor-row-main"
                        aria-pressed={on}
                        disabled={excluding || allOnline || noSignal}
                        onClick={() => setActiveId(node.sensorNodeId)}
                      >
                        <span className="sensor-row-dot" aria-hidden />
                        <b>{node.name}</b>
                        {/* 받침마다 BLE(B)·와이파이(W) 센서가 함께 있어 어느 받침인지 붙인다 (S15P31B104-197) */}
                        {installNo(node.name) !== null && <span className="sensor-row-stand">받침 {installNo(node.name)}</span>}
                        <span className="sensor-row-status">{statusText(node)}</span>
                        <span className="sensor-row-seen">마지막 응답 {ago(node.lastSeenAt, now)}</span>
                      </button>
                      <button
                        type="button"
                        className="sensor-row-toggle"
                        aria-expanded={detailId === node.sensorNodeId}
                        aria-controls={`sensor-detail-${node.sensorNodeId}`}
                        onClick={() => setDetailId((id) => (id === node.sensorNodeId ? null : node.sensorNodeId))}
                      >
                        {detailId === node.sensorNodeId ? '접기' : '상세'}
                      </button>
                      {detailId === node.sensorNodeId && (
                        <dl className="sensor-row-detail" id={`sensor-detail-${node.sensorNodeId}`}>
                          {/* 끊긴 센서의 마지막 값은 지금 값처럼 보일 수 있어 연결된 센서만 보여 준다 */}
                          <dt>신호 세기</dt>
                          <dd>{node.status === 'online' && node.lastRssi !== null ? `${node.lastRssi} dBm` : '연결되면 표시돼요'}</dd>
                          <dt>장치</dt>
                          <dd>{node.nodeUid ?? `MAC ··:${node.macSuffix}`}</dd>
                          {node.positionHint !== NO_POSITION && (
                            <>
                              <dt>설치 위치</dt>
                              <dd>{node.positionHint}</dd>
                            </>
                          )}
                          {isExcluded(node) && (
                            <>
                              <dt>제외</dt>
                              <dd>{reasonLabel(node)} · 다시 연결되면 자동 포함</dd>
                            </>
                          )}
                        </dl>
                      )}
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </section>

        <aside className="sensor-side">
          <section className="card">
            {ready ? (
              <>
                <h2>다음으로 할 일</h2>
                <p>시험 전 빈 교실에서 기준선을 측정해요. 기준선은 시험 당일 측정해도 돼요.</p>
              </>
            ) : (
              <>
                <h2>연결 안내</h2>
                <p>이 고사실에서 쓰는 센서가 모두 연결돼야 다음 단계로 넘어갈 수 있어요.</p>
                <p>설치하지 않은 센서가 목록에 있으면 이전 단계(센서·구역 지정)에서 빼 주세요.</p>
              </>
            )}
            <p className="sensor-small">센서 교체나 계속되는 문제는 운영팀에 문의해 주세요.</p>
          </section>
          {/* 신호가 하나도 없을 때는 왼쪽 큰 카드에서 안내하므로 여기서는 접어 둔다 */}
          {managed && !noSignal && (
            <details className="card sensor-agent">
              <summary>현장 노트북 프로그램</summary>
              <p>센서 신호는 노트북의 ‘Signull 센서 연결’ 창이 받아 서버로 보내요. 창을 켜 둔 채 이 화면에서 확인하세요.</p>
              <p className="sensor-small">
                처음 쓰는 노트북(Windows, Python 3 필요)이면 받아서 압축을 풀고 install.cmd 를 더블클릭하세요. 처음 열 때 이 화면에 로그인한 이름과 개인 접속 코드를 넣어요.
              </p>
              <a className="btn" href={download} download>
                노트북 프로그램 받기
              </a>
            </details>
          )}
        </aside>
      </div>

      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="button" className="btn" disabled={excluding} onClick={() => navigate('/setup/placement')}>
          이전 · 센서·구역 지정
        </button>
        <div className="right">
          <span className="sensor-small" role="status">
            {online} / {nodes.length} 연결됨
            {excluded.length > 0 && ` · ${excluded.map((node) => node.name).join('·')} 제외`}
          </span>
          {skipTarget && (
            <button type="button" className="btn" disabled={busy} onClick={openExclude}>
              {skipTarget.name} 빼고 진행
            </button>
          )}
          {/* 다음 버튼은 이 자리에 두고 준비 상태에 따라 켜고 끈다 */}
          <button type="button" className="btn btn-primary" disabled={!ready || excluding} onClick={() => navigate('/setup/baseline')}>
            다음 · 기준선 측정
          </button>
        </div>
      </div>

      {skipTarget && (
        <Modal
          open={excludeOpen}
          className="sensor-modal"
          title={`${skipTarget.name} 없이 진행할까요?`}
          onClose={() => !excluding && setExcludeOpen(false)}
          actions={
            <>
              <button type="button" className="btn" disabled={excluding} onClick={() => setExcludeOpen(false)}>
                취소
              </button>
              <button type="button" disabled={excluding} className="btn btn-primary" style={{ background: 'var(--orange)', borderColor: 'var(--orange)' }} onClick={exclude}>
                {excluding ? '처리 중…' : `${skipTarget.name} 빼고 진행`}
              </button>
            </>
          }
        >
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          <p style={{ margin: 0 }}>
            {skipTarget.name}
            {skipTarget.positionHint !== NO_POSITION && `(${skipTarget.positionHint})`}가 맡던 구역의 탐지 정확도가 낮아져요.
          </p>
          <ul style={{ margin: '12px 0 0', padding: '12px 16px 12px 30px', background: 'var(--orange-soft)', borderRadius: 10, color: 'var(--ink)', fontSize: 13 }}>
            <li>영향 받는 좌석: {skipSeats.length ? `${skipSeats.join('·')} 근처` : '배치를 확정하면 보여요'}</li>
            <li>본부 대시보드에 ‘센서 {nodes.length - 1}/{nodes.length} · {skipTarget.name} 제외’로 표시돼요</li>
            <li>나중에 {skipTarget.name}가 연결되면 자동으로 다시 포함돼요</li>
          </ul>
          <p style={{ margin: '14px 0 6px', color: 'var(--ink)', fontSize: 13 }}>사유 (리포트에 남아요)</p>
          <div className="chips" role="radiogroup" aria-label="센서를 빼는 사유">
            {EXCLUDE_REASONS.map((r) => (
              <button key={r.key} type="button" role="radio" disabled={excluding} aria-checked={reason === r.key} className={reason === r.key ? 'on' : ''} onClick={() => setReason(r.key)}>
                {r.label}
              </button>
            ))}
          </div>
        </Modal>
      )}
    </Page>
  );
}

/** 크게 보여 주는 센서 한 개. 연결되지 않은 센서일 때만 점검 안내를 보여 준다. 상태는 자동으로 다시 확인한다 */
function SensorFocus({ node, now, online, autoCheck }: { node: SensorNode; now: number; online: number; autoCheck: ReactNode }) {
  const connected = node.status === 'online';
  return (
    <div className={`sensor-focus ${connected ? 'connected' : ''}`}>
      <h3>
        {node.name} · {isExcluded(node) ? '제외하고 진행 중' : STATUS_LABEL[node.status]}
      </h3>
      <p>
        마지막 응답 {ago(node.lastSeenAt, now)} · {deviceTag(node)}
        {node.positionHint !== NO_POSITION && ` · ${node.positionHint}`} · 센서 {online}개 응답 중
        {connected && node.lastRssi !== null && ` · 신호 세기 ${node.lastRssi} dBm`}
      </p>
      {!connected && (
        <>
          <ol className="sensor-check">
            <li>센서 전원과 표시등을 확인해 주세요.</li>
            <li>현장 노트북에서 바탕화면의 ‘Signull 센서 연결’ 창이 켜져 있는지 확인해 주세요.</li>
            <li>다시 확인해도 응답이 없으면 운영팀에 센서 교체를 요청해 주세요.</li>
          </ol>
          <div className="sensor-main-actions">{autoCheck}</div>
        </>
      )}
    </div>
  );
}
