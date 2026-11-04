import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type SensorExcludeReason, type SensorNode } from '../../api';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { Modal } from '../../components/ui';
import { affectedSeats, EXCLUDE_REASONS } from '../../lib/sensorExclude';
import { errorMessage, useAsync } from '../../lib/useAsync';

const STATUS_LABEL = { online: 'ONLINE', offline: 'OFFLINE', connecting: 'CONNECTING' } as const;

function ago(iso: string | null, now: number) {
  if (!iso) return '—';
  const sec = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ago`;
  return `${Math.floor(sec / 3600)}h ago`;
}

export function SensorConnectPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const [nodes, setNodes] = useState<SensorNode[]>([]);
  const [now, setNow] = useState(() => Date.now());
  const [error, setError] = useState<string | null>(null);

  // heartbeat 실시간 구독 (실서버: WebSocket)
  useEffect(() => api.subscribeSensors(setNodes), []);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const online = nodes.filter((n) => n.status === 'online').length;
  const allOnline = nodes.length > 0 && online === nodes.length;
  const roomName = home.data?.room?.name;

  // B-07a 끊긴 센서 하나는 빼고 진행할 수 있다. 둘 이상 빠지면 위치 추정이 어려워 막는다
  const [excludeOpen, setExcludeOpen] = useState(false);
  const [reason, setReason] = useState<SensorExcludeReason>('power');
  const excluded = nodes.filter((n) => n.status !== 'online' && n.excluded);
  const missing = nodes.filter((n) => n.status !== 'online' && !n.excluded);
  const ready = nodes.length > 0 && missing.length === 0 && excluded.length <= 1;
  const skipTarget = missing.length === 1 && excluded.length === 0 && missing[0].status === 'offline' ? missing[0] : null;
  const layout = home.data?.layout;
  const skipSeats = skipTarget && layout ? affectedSeats(layout, skipTarget.sensorNodeId) : [];
  const exclude = async () => {
    if (!skipTarget) return;
    setError(null);
    try {
      await api.excludeSensor(skipTarget.sensorNodeId, reason);
      setExcludeOpen(false);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <Page crumbs={['감독관', '고사실', roomName ?? '새 고사실']}>
      <SetupHead step={2} title="센서 연결" roomName={roomName} />
      <div className="node-grid">
        {nodes.map((n) => (
          <section key={n.sensorNodeId} className={`card node ${n.status !== 'online' ? 'offline' : ''}`}>
            <div className="node-top">
              <span>NODE · {n.positionHint}</span>
              <span className={`node-status ${n.status}`}>{STATUS_LABEL[n.status]}</span>
            </div>
            <h3>{n.name}</h3>
            <div className="kv">
              <span>RSSI</span>
              <span>{n.status === 'online' && n.lastRssi !== null ? `${n.lastRssi} dBm` : '—'}</span>
            </div>
            <div className="kv">
              <span>MAC</span>
              <span>··:{n.macSuffix}</span>
            </div>
            <div className="kv">
              <span>LAST SEEN</span>
              <span>{ago(n.lastSeenAt, now)}</span>
            </div>
            {n.status !== 'online' && n.excluded && (
              <p className="muted" style={{ margin: '4px 0 0', fontSize: 12 }}>
                빼고 진행 중 · {EXCLUDE_REASONS.find((r) => r.key === n.excluded?.reason)?.label} · 다시 연결되면 자동 포함
              </p>
            )}
            <div className="node-foot">
              {n.status === 'online' ? (
                <span className="link" style={{ textDecoration: 'none', color: 'var(--green)', fontSize: 13 }}>
                  연결 확인됨
                </span>
              ) : (
                <button
                  type="button"
                  className="btn btn-danger btn-block"
                  disabled={n.status === 'connecting'}
                  onClick={async () => {
                    setError(null);
                    try {
                      await api.reconnectSensor(n.sensorNodeId);
                    } catch (err) {
                      setError(errorMessage(err));
                    }
                  }}
                >
                  {n.status === 'connecting' ? '연결 중…' : '다시 연결'}
                </button>
              )}
            </div>
          </section>
        ))}
      </div>
      <div className="notice">
        <b>RULE</b>
        {nodes.length}개 노드가 모두 온라인이어야 다음 단계로 넘어갈 수 있어요. 위치 지정은 다음 단계에서 배치도 위에 합니다.
        {' '}끝내 안 되는 센서 하나는 빼고 진행할 수 있어요.
      </div>
      {error && <p className="error-text">{error}</p>}
      <div className="actions">
        <button type="button" className="btn" onClick={() => navigate('/setup/layout')}>
          ← 이전
        </button>
        <div className="right">
          <span style={{ fontSize: 12, fontWeight: 600, color: allOnline ? 'var(--green)' : 'var(--orange)' }}>
            {online} / {nodes.length} ONLINE
            {excluded.length > 0 && ` · ${excluded.map((n) => n.name).join('·')} 제외`}
          </span>
          {skipTarget && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                setReason('power');
                setExcludeOpen(true);
              }}
            >
              {skipTarget.name} 빼고 진행
            </button>
          )}
          <button type="button" className="btn btn-primary" disabled={!ready} onClick={() => navigate('/setup/placement')}>
            다음 · 센서·구역 →
          </button>
        </div>
      </div>
      {skipTarget && (
        <Modal
          open={excludeOpen}
          title={`${skipTarget.name} 없이 진행할까요?`}
          onClose={() => setExcludeOpen(false)}
          actions={
            <>
              <button type="button" className="btn" onClick={() => setExcludeOpen(false)}>
                취소
              </button>
              <button type="button" className="btn btn-primary" style={{ background: 'var(--orange)', borderColor: 'var(--orange)' }} onClick={exclude}>
                {skipTarget.name} 빼고 진행
              </button>
            </>
          }
        >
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
              <button key={r.key} type="button" role="radio" aria-checked={reason === r.key} className={reason === r.key ? 'on' : ''} onClick={() => setReason(r.key)}>
                {r.label}
              </button>
            ))}
          </div>
        </Modal>
      )}
    </Page>
  );
}
