import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type SensorNode } from '../../api';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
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
      </div>
      {error && <p className="error-text">{error}</p>}
      <div className="actions">
        <button type="button" className="btn" onClick={() => navigate('/setup/layout')}>
          ← 이전
        </button>
        <div className="right">
          <span style={{ fontSize: 12, fontWeight: 600, color: allOnline ? 'var(--green)' : 'var(--orange)' }}>
            {online} / {nodes.length} ONLINE
          </span>
          <button type="button" className="btn btn-primary" disabled={!allOnline} onClick={() => navigate('/setup/placement')}>
            다음 · 센서·구역 →
          </button>
        </div>
      </div>
    </Page>
  );
}
