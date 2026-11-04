import type { Api } from './client';
import { ApiError, type BaselineEvent, type DetectionTestEvent, type SensorNode } from './types';
import { getToken } from './token';

/**
 * 실제 백엔드용 구현. 경로는 BE 와 합의 전 초안이다 — 바뀌면 여기만 고친다.
 * 실시간은 WebSocket(/api/ws/...)으로 받는다고 가정한다.
 */
async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const token = getToken();
  const res = await fetch(`/api${path}`, {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let message = `요청에 실패했어요 (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === 'string') message = data.detail;
      else if (typeof data?.message === 'string') message = data.message;
    } catch {
      // 본문이 JSON 이 아니면 기본 메시지
    }
    throw new ApiError(res.status, message);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

function socket<T>(path: string, onMessage: (data: T) => void, params: Record<string, string> = {}): () => void {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  const query = new URLSearchParams({ ...params, token: getToken() ?? '' });
  const ws = new WebSocket(`${proto}://${location.host}/api/ws${path}?${query}`);
  ws.onmessage = (e) => onMessage(JSON.parse(e.data) as T);
  return () => ws.close();
}

export const httpApi: Api = {
  login: (name, code) => request('POST', '/auth/login', { name, code }),
  logout: () => request('POST', '/auth/logout'),
  me: () => request('GET', '/me'),
  updateMe: (input) => request('PATCH', '/me', input),
  accessCode: () => request('GET', '/me/access-code'),
  loginHistory: () => request('GET', '/me/login-history'),
  requestCodeReissue: () => request('POST', '/me/access-code/reissue-request'),

  getHome: () => request('GET', '/proctor/home'),
  importScanLayout: (input) => request('PUT', '/proctor/room/scan', input),
  getLayout: () => request('GET', '/proctor/room/layout'),
  getRoomCloud: () => request('GET', '/proctor/room/cloud'),
  saveLayout: (layout) => request('PUT', '/proctor/room/layout', layout),

  listSensors: () => request('GET', '/proctor/sensors'),
  reconnectSensor: (id) => request('POST', `/proctor/sensors/${id}/reconnect`),
  excludeSensor: (id, reason) => request('POST', `/proctor/sensors/${id}/exclude`, { reason }),
  subscribeSensors: (onChange) => socket<SensorNode[]>('/sensors', onChange),
  savePlacement: (sensors, zones) => request('PUT', '/proctor/room/placement', { sensors, zones }),

  getBaseline: () => request('GET', '/proctor/baseline'),
  startBaseline: (type, onEvent) => socket<BaselineEvent>('/baseline', onEvent, { type }),
  allowDevice: (shortIdentifier, reason) => request('POST', '/proctor/baseline/allowed-devices', { shortIdentifier, reason }),
  completeBaseline: () => request('POST', '/proctor/baseline/complete'),
  startDetectionTest: (onEvent) => socket<DetectionTestEvent>('/detection-test', onEvent),
};

/** 리포트 API(api/report/http.ts)도 같은 요청 함수를 쓴다 */
export { request };
