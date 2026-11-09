import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type SensorExcludeReason, type SensorNode } from '../../api';
import { Page } from '../../components/Shell';
import { Modal } from '../../components/ui';
import { affectedSeats, EXCLUDE_REASONS } from '../../lib/sensorExclude';
import { errorMessage, useAsync } from '../../lib/useAsync';
import './sensors.css';

const STATUS_LABEL = { online: '연결됨', offline: '확인 필요', connecting: '연결 중' } as const;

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

export function SensorConnectPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const [nodes, setNodes] = useState<SensorNode[]>([]);
  const [now, setNow] = useState(() => Date.now());
  const [activeId, setActiveId] = useState<number | null>(null);
  const [pending, setPending] = useState<number | null>(null);
  const [excluding, setExcluding] = useState(false);
  const [excludeOpen, setExcludeOpen] = useState(false);
  const [reason, setReason] = useState<SensorExcludeReason>('power');
  const [error, setError] = useState<string | null>(null);

  // heartbeat 실시간 구독 (실서버: WebSocket)
  useEffect(() => api.subscribeSensors(setNodes), []);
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
  const layout = home.data?.layout;
  const skipSeats = skipTarget && layout ? affectedSeats(layout, skipTarget.sensorNodeId) : [];
  // 크게 보여 줄 센서: 직접 고른 센서가 목록에 있으면 그대로, 없으면 미연결 → 제외 → 나머지 순
  const selectedNode = nodes.find((node) => node.sensorNodeId === activeId) ?? missing[0] ?? excluded[0] ?? nodes[0];
  const busy = pending !== null || excluding;

  const reconnect = async (node: SensorNode) => {
    if (busy) return;
    setPending(node.sensorNodeId);
    setError(null);
    try {
      await api.reconnectSensor(node.sensorNodeId);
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
      await api.excludeSensor(skipTarget.sensorNodeId, reason);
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
              <div className="sensor-status-chips">
                {nodes.map((node) => (
                  <button
                    key={node.sensorNodeId}
                    type="button"
                    aria-pressed={selectedNode?.sensorNodeId === node.sensorNodeId}
                    disabled={excluding}
                    onClick={() => setActiveId(node.sensorNodeId)}
                  >
                    {node.name} {statusText(node)}
                  </button>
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
                      MAC ··:{node.macSuffix}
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
            <li>다시 연결해도 응답이 없으면 운영팀에 센서 교체를 요청해 주세요.</li>
          </ol>
          <div className="sensor-main-actions">
            <button type="button" className="btn btn-primary" disabled={busy || node.status === 'connecting'} onClick={() => onReconnect(node)}>
              {connecting ? '연결 중…' : `${node.name} 다시 연결`}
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
