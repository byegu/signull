import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, type RoomLayout, type SensorExcludeReason, type SensorExclusion, type SensorNode } from '../../api';
import { isServerProctor, loadProctorWorkspace, pollRoomSensors, type ProctorWorkspace } from '../../api/service';
import { useAuth } from '../../app/authContext';
import { Page } from '../../components/Shell';
import { Modal } from '../../components/ui';
import { affectedSeats, EXCLUDE_REASONS } from '../../lib/sensorExclude';
import { groupByStand } from '../../lib/sensorStands';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './sensors.css';

// 빌드 때 infra/sensor-forwarder 를 묶어 싣는 파일 (frontend/sensor-agent-zip.ts 의 SENSOR_AGENT_ZIP 과 같은 경로)
const SENSOR_AGENT_DOWNLOAD = 'downloads/signull-sensor.zip';

const STATUS_LABEL = { online: '연결됨', offline: '확인 필요', connecting: '연결 중', delayed: '응답 지연' } as const;

function ago(iso: string | null, now: number) {
  if (!iso) return '—';
  const sec = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (sec < 60) return `${sec}초 전`;
  if (sec < 3600) return `${Math.floor(sec / 60)}분 전`;
  return `${Math.floor(sec / 3600)}시간 전`;
}

const isExcluded = (node: SensorNode) => node.status !== 'online' && !!node.excluded;
const statusText = (node: SensorNode) => (isExcluded(node) ? '제외됨' : STATUS_LABEL[node.status]);
const reasonLabel = (node: SensorNode) => EXCLUDE_REASONS.find((item) => item.key === node.excluded?.reason)?.label;

/**
 * 저장된 설치 좌표로 위치 안내를 만든다. 좌표가 없으면 미입력으로 둔다(실험실 배치 안내를 추정해 넣지 않는다).
 * 원점은 고사실 FRONT_LEFT(앞-왼쪽), y 가 커질수록 뒤
 */
export function placementHint(layout: RoomLayout | null | undefined, room: { widthM: number; depthM: number } | null | undefined, sensorNodeId: number): string {
  const p = layout?.sensors.find((s) => s.sensorNodeId === sensorNodeId);
  if (!p || !room) return '설치 위치 미입력';
  return `${p.posYM < room.depthM / 2 ? '앞' : '뒤'} ${p.posXM < room.widthM / 2 ? '왼쪽' : '오른쪽'}`;
}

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
  const [refresh, setRefresh] = useState(0);
  const [pollError, setPollError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [activeId, setActiveId] = useState<number | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const [excluding, setExcluding] = useState(false);
  const [excludeOpen, setExcludeOpen] = useState(false);
  const [reason, setReason] = useState<SensorExcludeReason>('power');
  const [error, setError] = useState<string | null>(null);

  // [목업] heartbeat 구독. 실제 센서 연결로 바꾸면서 주석으로 남긴다 (S15P31B104-197)
  // useEffect(() => api.subscribeSensors(setNodes), []);
  const roomId = managed ? (home.data as ProctorWorkspace | null)?.serverRoom.roomId : undefined;
  useEffect(() => {
    if (!roomId) return;
    return pollRoomSensors(
      roomId,
      (next) => {
        setServerNodes(next);
        setPollError(null);
      },
      (err) => setPollError(errorMessage(err)),
    );
  }, [roomId, refresh]);
  const layout = home.data?.layout;
  const room = home.data?.room;
  const nodes = useMemo(
    () =>
      serverNodes.map((node) => ({
        ...node,
        positionHint: placementHint(layout, room, node.sensorNodeId),
        excluded: node.status === 'online' ? null : (exclusions[node.sensorNodeId] ?? null),
      })),
    [serverNodes, exclusions, layout, room],
  );
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const online = nodes.filter((node) => node.status === 'online').length;
  const allOnline = nodes.length > 0 && online === nodes.length;
  // B-07a 끊긴 센서 하나는 빼고 진행할 수 있다. 둘 이상 빠지면 위치 추정이 어려워 막는다
  const excluded = nodes.filter(isExcluded);
  const missing = nodes.filter((node) => node.status !== 'online' && !node.excluded);
  const ready = nodes.length > 0 && missing.length === 0 && excluded.length <= 1;
  const skipTarget = missing.length === 1 && excluded.length === 0 && missing[0].status === 'offline' ? missing[0] : null;
  const skipSeats = skipTarget && layout ? affectedSeats(layout, skipTarget.sensorNodeId) : [];
  // 크게 보여 줄 센서: 직접 고른 센서가 목록에 있으면 그대로, 없으면 미연결 → 제외 → 나머지 순
  const selectedNode = nodes.find((node) => node.sensorNodeId === activeId) ?? missing[0] ?? excluded[0] ?? nodes[0];
  const busy = pending !== null || excluding;

  const reconnect = async (node: SensorNode) => {
    if (busy) return;
    setPending(node.sensorNodeId);
    setError(null);
    try {
      // [목업] await api.reconnectSensor(node.sensorNodeId);
      // 실제 센서는 서버가 다시 연결시킬 수 없다(명령 계약 없음). 전원·노트북 수집기를 확인한 뒤 상태를 바로 다시 읽는다
      setRefresh((n) => n + 1);
      await new Promise((resolve) => setTimeout(resolve, 1000));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPending(null);
    }
  };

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

  const heading = allOnline ? '센서가 모두 응답하고 있어요.' : ready ? '제외한 센서를 확인하고 다음 단계로 진행해 주세요.' : '응답하지 않는 센서부터 확인해 주세요.';

  return (
    <Page crumbs={['감독관', '센서 연결']} className="sensor-connect-page">
      <header className="setup-heading sensor-heading">
        <h1>센서 연결</h1>
        <p>{heading}</p>
        <nav aria-label="준비 단계">01 영상 · 02 배치 · 03 센서 · 04 구역 · 05 기준선</nav>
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
          <h2>{allOnline ? `센서 ${online}개 연결됨` : '연결 상태'}</h2>
          {nodes.length === 0 ? (
            <p role="status">센서 응답을 기다리고 있어요.</p>
          ) : allOnline ? (
            <>
              <p>모든 센서의 응답을 확인했어요.</p>
              <div className="sensor-online-list">
                {nodes.map((node) => (
                  <div key={node.sensorNodeId}>
                    <b>{node.name}</b>
                    <span>연결됨</span>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <>
              {selectedNode && <SensorFocus node={selectedNode} now={now} online={online} pending={pending} busy={busy} onReconnect={reconnect} />}
              <p className="sensor-small">센서별 연결 상태</p>
              {/* 받침마다 BLE(B)·와이파이(W) 센서가 함께 있어 받침별로 묶어 보여 준다 */}
              <div className="sensor-stands">
                {groupByStand(nodes).map((group) => (
                  <div key={group.stand ?? 'etc'} className="sensor-stand">
                    <span className="sensor-stand-name">{group.stand === null ? '기타' : `받침 ${group.stand}`}</span>
                    <div className="sensor-status-chips">
                      {group.nodes.map((node) => (
                        <button
                          key={node.sensorNodeId}
                          type="button"
                          className={`st-${isExcluded(node) ? 'excluded' : node.status}`}
                          aria-pressed={selectedNode?.sensorNodeId === node.sensorNodeId}
                          disabled={excluding}
                          onClick={() => setActiveId(node.sensorNodeId)}
                        >
                          <b>{node.name}</b> {statusText(node)}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              {excluded.map((node) => (
                <p key={node.sensorNodeId} className="sensor-excluded">
                  {node.name} 제외 · {reasonLabel(node)} · 다시 연결되면 자동 포함
                </p>
              ))}
            </>
          )}
        </section>

        <aside className="sensor-side">
          <section className="card">
            {ready ? (
              <>
                <h2>다음으로 할 일</h2>
                <p>
                  평면도에서 센서 위치를 확인하고
                  <br />
                  수거함과 감독관 구역을 지정해요.
                </p>
              </>
            ) : (
              <>
                <h2>연결 안내</h2>
                <p>센서가 모두 연결돼야 다음 단계로 넘어갈 수 있어요.</p>
                <p>끝내 연결되지 않는 센서가 하나뿐이면, 그 센서 하나만 빼고 진행할 수 있어요.</p>
              </>
            )}
            <p className="sensor-small">문제가 지속되면 운영팀에 문의해 주세요.</p>
          </section>
          {managed && (
            <section className="card">
              <h2>현장 노트북 프로그램</h2>
              <p>센서 신호는 노트북의 ‘Signull 센서 연결’ 창이 받아 서버로 보내요. 창을 켜 둔 채 이 화면에서 확인하세요.</p>
              <p className="sensor-small">
                처음 쓰는 노트북(Windows, Python 3 필요)이면 받아서 압축을 풀고 install.cmd 를 더블클릭하세요. 처음 열 때 이 화면에 로그인한 이름과 개인 접속 코드를 넣어요.
              </p>
              <a className="btn" href={`${import.meta.env.BASE_URL}${SENSOR_AGENT_DOWNLOAD}`} download>
                노트북 프로그램 받기
              </a>
            </section>
          )}
          <section className="card">
            <h2>센서별 마지막 응답</h2>
            <ul className="sensor-response-list">
              {nodes.map((node) => (
                <li key={node.sensorNodeId} className={node.status !== 'online' ? 'needs-check' : ''}>
                  <b>{node.name}</b> {node.positionHint} · {ago(node.lastSeenAt, now)}
                  <details>
                    <summary>상세 정보</summary>
                    <p>
                      {/* 끊긴 센서의 마지막 값은 지금 값처럼 보일 수 있어 연결된 센서만 보여 준다 */}
                      신호 세기 {node.status === 'online' && node.lastRssi !== null ? `${node.lastRssi} dBm` : '연결되면 표시돼요'}
                      <br />
                      {node.nodeUid ? `장치 ${node.nodeUid}` : `MAC ··:${node.macSuffix}`}
                    </p>
                  </details>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>

      {error && (
        <p className="error-text" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="button" className="btn" disabled={excluding} onClick={() => navigate('/setup/layout')}>
          이전 · 배치 확인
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
          <button type="button" className="btn btn-primary" disabled={!ready || excluding} onClick={() => navigate('/setup/placement')}>
            다음 · 센서와 구역 지정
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
            {skipTarget.name}({skipTarget.positionHint})가 맡던 구역의 탐지 정확도가 낮아져요.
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

/** 크게 보여 주는 센서 한 개. 연결되지 않은 센서일 때만 점검 안내와 다시 연결 버튼을 보여 준다 */
function SensorFocus({
  node,
  now,
  online,
  pending,
  busy,
  onReconnect,
}: {
  node: SensorNode;
  now: number;
  online: number;
  pending: number | null;
  busy: boolean;
  onReconnect(node: SensorNode): void;
}) {
  const connected = node.status === 'online';
  const connecting = node.status === 'connecting' || pending === node.sensorNodeId;
  return (
    <div className={`sensor-focus ${connected ? 'connected' : ''}`}>
      <h3>
        {node.name} · {node.positionHint} {isExcluded(node) ? '제외하고 진행 중' : STATUS_LABEL[node.status]}
      </h3>
      <p>
        마지막 응답 {ago(node.lastSeenAt, now)} · 센서 {online}개 응답 중
        {connected && node.lastRssi !== null && ` · 신호 세기 ${node.lastRssi} dBm`}
      </p>
      {!connected && (
        <>
          <ol className="sensor-check">
            <li>센서 전원과 표시등을 확인해 주세요.</li>
            <li>현장 노트북에서 바탕화면의 ‘Signull 센서 연결’ 창이 켜져 있는지 확인해 주세요.</li>
            <li>다시 확인해도 응답이 없으면 운영팀에 센서 교체를 요청해 주세요.</li>
          </ol>
          <div className="sensor-main-actions">
            <button type="button" className="btn btn-primary" disabled={busy || node.status === 'connecting'} onClick={() => onReconnect(node)}>
              {connecting ? '확인 중…' : `${node.name} 다시 확인`}
            </button>
            {/* B-07b 센서 교체는 API 가 아직 없어 화면에서 하지 않는다. 가짜 후보·완료 상태를 만들지 않는다 */}
            <span className="sensor-replace-note">
              센서 교체는 운영팀에 요청해 주세요 <span className="badge badge-gray">센서 교체 기능 준비 중</span>
            </span>
          </div>
        </>
      )}
    </div>
  );
}
