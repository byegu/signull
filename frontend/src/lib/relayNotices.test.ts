import { expect, it } from 'vitest';
import { ProctorAlertCenter, InMemorySignalSource, ServerEventParser, parseActionNotice, type ActionNotice } from './signalAlerts';
import { actionToast } from './relayNotices';

const message = (action: Record<string, unknown>, roomId = '3') => ({
  messageId: 'm', type: 'ACTION_RECORDED', occurredAt: '2026-11-19T00:12:00Z',
  event: { eventId: '31', eventVersion: '5', roomId, roomName: '101호', examId: '2', severity: 'HIGH', status: 'OPEN', lastObservedAt: '2026-11-19T00:12:00Z' },
  action: { actionId: '9', actedAt: '2026-11-19T00:12:00Z', ...action },
});

it('조치 기록 메시지는 신호 알림이 아니라 조치 구독자에게만 간다. 배정 밖 고사실은 거른다', () => {
  const source = new InMemorySignalSource();
  const center = new ProctorAlertCenter(source, new ServerEventParser(), ['3']);
  const alerts: unknown[] = [];
  const notices: ActionNotice[] = [];
  center.subscribe((a) => alerts.push(a));
  center.onAction((n) => notices.push(n));
  center.start();
  source.emit(message({ actionType: 'HQ_ACK', note: '현장 전달: C3번 좌석 주변', actor: { role: 'ORG', name: '기관' } }));
  source.emit(message({ actionType: 'HQ_ACK', note: '현장 전달: 다른 방' }, '4'));
  expect(alerts).toEqual([]);
  expect(notices.map((n) => n.note)).toEqual(['현장 전달: C3번 좌석 주변']);
  expect(parseActionNotice({ type: 'EVENT_CREATED', event: {} })).toBeNull();
});

it('감독관은 본부 전달만, 본부는 현장 감독관의 확인·결과만 알림으로 받는다', () => {
  const relay = parseActionNotice(message({ actionType: 'HQ_ACK', note: '현장 전달(재전달): C3번 좌석 주변', actor: { role: 'ORG', name: '기관' } }))!;
  expect(actionToast(relay, 'proctor')).toMatchObject({ title: '본부 전달', sound: true });
  expect(actionToast(relay, 'proctor')?.description).toContain('C3번 좌석 주변');
  expect(actionToast(relay, 'hq_admin')).toBeNull();
  const result = parseActionNotice(message({ actionType: 'FIELD_RESULT', result: 'DEVICE_FOUND', note: 'AI 글래스', actor: { role: 'PROCTOR', name: 'test01' } }))!;
  expect(actionToast(result, 'hq_admin')).toEqual({ title: '현장 응답 · 기기 발견', description: '101호 · 감독관 test01 · AI 글래스', level: 'high', sound: true });
  expect(actionToast(result, 'proctor')).toBeNull();
  const ack = parseActionNotice(message({ actionType: 'PROCTOR_ACK', actor: { role: 'PROCTOR', name: 'test01' } }))!;
  expect(actionToast(ack, 'hq_admin')).toEqual({ title: '감독관 확인', description: '101호 · 감독관 test01이(가) 확인하고 현장을 보고 있어요', level: 'ok', sound: true });
  expect(actionToast(ack, 'proctor')).toBeNull();
  const memoOnly = parseActionNotice(message({ actionType: 'HQ_ACK', note: '메모', actor: { role: 'ORG', name: '기관' } }))!;
  expect(actionToast(memoOnly, 'proctor')).toBeNull();
});
