import { afterEach, describe, expect, it, vi } from 'vitest';
import { DefaultSignalParser, InMemorySignalSource, ProctorAlertCenter, ServerEventParser, SseSignalSource, alertText, isNewOrEscalated, readSseFrames, type SignalAlert, type SignalInput } from './signalAlerts';
import { alertLink } from '../app/proctorAlerts';

const input = (over: Partial<SignalInput> = {}): SignalInput => ({
  alertId: '301', version: 1, roomId: '1', level: 'suspect', detectedAt: '2026-11-10T01:55:10Z',
  seatLabel: 'C3', candidates: [{ seatLabel: 'C3', pct: 70 }, { seatLabel: 'C2', pct: 35 }], ...over,
});

function setup(roomIds: string[] | null = null) {
  const source = new InMemorySignalSource();
  const center = new ProctorAlertCenter(source, undefined, roomIds);
  const got: [SignalAlert, SignalAlert | null][] = [];
  center.subscribe((a, p) => got.push([a, p]));
  center.start();
  return { source, center, got };
}

describe('DefaultSignalParser', () => {
  const parser = new DefaultSignalParser();
  it('정상 신호를 읽고 빠진 선택값은 null·빈 배열로 둔다', () => {
    expect(parser.parse(input())).toMatchObject({ alertId: '301', seatLabel: 'C3', message: null });
    expect(parser.parse({ ...input(), seatLabel: undefined, candidates: undefined })).toMatchObject({ seatLabel: null, candidates: [] });
  });
  it('필수값이 없거나 형식이 틀리면 null', () => {
    for (const bad of [null, 'x', { ...input(), alertId: '' }, { ...input(), version: '1' }, { ...input(), level: 'HIGH' }, { ...input(), detectedAt: '어제' }, { ...input(), roomId: 1 }])
      expect(parser.parse(bad)).toBeNull();
  });
  it('후보 좌석 중 형식이 틀린 항목만 뺀다', () => {
    expect(parser.parse(input({ candidates: [{ seatLabel: 'A1', pct: 50 }, { seatLabel: '', pct: 1 } as never, { pct: 3 } as never] }))?.candidates).toEqual([{ seatLabel: 'A1', pct: 50 }]);
  });
});

describe('ProctorAlertCenter', () => {
  it('같은 사건의 같거나 낮은 version 은 버리고 높은 version 은 이전 알림과 함께 넘긴다', () => {
    const { source, got } = setup();
    source.emit(input());
    source.emit(input());
    source.emit(input({ version: 3, level: 'high' }));
    source.emit(input({ version: 2 }));
    expect(got.map(([a, p]) => [a.version, p?.version ?? null])).toEqual([[1, null], [3, 1]]);
  });
  it('배정 고사실이 아닌 신호와 읽을 수 없는 신호는 넘기지 않는다', () => {
    const { source, got } = setup(['1']);
    source.emit(input({ roomId: '2' }));
    source.emit({ garbage: true });
    source.emit(input({ alertId: '302' }));
    expect(got.map(([a]) => a.alertId)).toEqual(['302']);
  });
  it('stop 하면 더 받지 않고 start 를 두 번 불러도 한 번만 연결한다', () => {
    const { source, center, got } = setup();
    center.start();
    source.emit(input());
    expect(got).toHaveLength(1);
    center.stop();
    source.emit(input({ alertId: '999' }));
    expect(got).toHaveLength(1);
  });
});

describe('알림 표시 규칙', () => {
  const parse = (over: Partial<SignalInput> = {}) => new DefaultSignalParser().parse(input(over))!;
  it('처음 받은 사건과 등급이 오른 갱신만 다시 띄운다', () => {
    expect(isNewOrEscalated(parse(), null)).toBe(true);
    expect(isNewOrEscalated(parse({ version: 2 }), parse())).toBe(false);
    expect(isNewOrEscalated(parse({ version: 2, level: 'high' }), parse())).toBe(true);
  });
  it('종결된 사건은 처음 받아도 띄우지 않는다', () => {
    expect(isNewOrEscalated(parse({ closed: true }), null)).toBe(false);
  });
  it('문구가 없으면 후보 좌석으로 만든다', () => {
    expect(alertText(parse())).toEqual({ title: '의심 무선 신호', description: 'C3·C2번 좌석 주변을 확인해 주세요' });
    expect(alertText(parse({ message: '바로 확인', level: 'high' })).description).toBe('바로 확인');
    expect(alertText(parse({ candidates: [], seatLabel: null })).description).toBe('고사실 안을 확인해 주세요');
  });
});

const serverMessage = (event: Record<string, unknown> = {}) => ({
  messageId: 'm1', type: 'EVENT_CREATED', occurredAt: '2026-11-10T01:55:10Z',
  event: {
    eventId: '301', eventVersion: '4', revision: 3, sessionId: '101', roomId: '1', roomName: 'A실', severity: 'SUSPICIOUS', status: 'OPEN',
    dataKind: 'SYNTHETIC', firstObservedAt: '2026-11-10T01:55:02Z', lastObservedAt: '2026-11-10T01:55:10Z',
    seatCandidates: [{ seatId: 's-12', seatLabel: 'C3', score: 0.7 }, { seatId: 's-11', seatLabel: 'C2', score: 0.35 }], message: null, ...event,
  },
});

describe('ServerEventParser', () => {
  const parser = new ServerEventParser();
  it('서버 사건 메시지를 알림으로 읽는다', () => {
    expect(parser.parse(serverMessage())).toEqual({
      alertId: '301', version: 4, roomId: '1', level: 'suspect', detectedAt: '2026-11-10T01:55:10Z', seatLabel: 'C3',
      candidates: [{ seatLabel: 'C3', pct: 70 }, { seatLabel: 'C2', pct: 35 }], message: null, closed: false, roomName: 'A실', examId: null,
    });
    // 본부는 여러 고사실 알림을 받으므로 문구 앞에 고사실 이름이 붙는다
    expect(alertText(parser.parse(serverMessage({ examId: '2' }))!)).toEqual({ title: '의심 무선 신호', description: 'A실 · C3·C2번 좌석 주변을 확인해 주세요' });
    // 누르면 감독관은 그 고사실의 실시간 탐지, 본부는 그 시험·고사실·사건의 실시간 탐지 화면
    const alert = parser.parse(serverMessage({ roomId: '27', eventId: '9', examId: '2' }))!;
    expect(alertLink(alert, 'proctor')).toBe('/live?room=27');
    expect(alertLink(alert, 'hq_admin')).toBe('/hq/live?room=27&incident=9&exam=2');
    expect(parser.parse(serverMessage({ severity: 'HIGH', status: 'CLOSED', seatCandidates: null }))).toMatchObject({ level: 'high', closed: true, seatLabel: null, candidates: [] });
  });
  it('버전·등급·고사실이 형식에 안 맞으면 null', () => {
    for (const bad of [{ eventVersion: 4 }, { eventVersion: '-1' }, { eventVersion: '99999999999999999999' }, { severity: 'suspect' }, { roomId: null }])
      expect(parser.parse(serverMessage(bad))).toBeNull();
    expect(parser.parse({ type: 'EVENT_CREATED' })).toBeNull();
  });
});

describe('readSseFrames', () => {
  it('완성된 이벤트의 data 만 꺼내고 덜 온 끝부분은 남긴다', () => {
    expect(readSseFrames('retry: 3000\n\nevent: EVENT_CREATED\nid: 1\ndata: {"a":1}\n\n: ping\n\ndata: {"b"')).toEqual({ data: ['{"a":1}'], rest: 'data: {"b"' });
    expect(readSseFrames('data: x\r\ndata: y\r\n\r\n')).toEqual({ data: ['x\ny'], rest: '' });
  });
  it('조각 사이에서 끊긴 줄바꿈도 이어 붙여 읽는다', () => {
    const first = readSseFrames('data: {"a":1}\r');
    expect(first.data).toEqual([]);
    expect(readSseFrames(`${first.rest}\n\r\n`).data).toEqual(['{"a":1}']);
  });
});

describe('SseSignalSource', () => {
  afterEach(() => vi.unstubAllGlobals());
  const streamResponse = (chunks: string[]) =>
    new Response(new ReadableStream({ start(c) { chunks.forEach((s) => c.enqueue(new TextEncoder().encode(s))); c.close(); } }), { status: 200 });

  it('토큰을 헤더로 보내고 조각난 이벤트를 이어 받으며, 끊기면 다시 연결한다', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(streamResponse(['data: {"n"', ':1}\n\n: ping\n\n']))
      .mockResolvedValueOnce(streamResponse(['data: {"n":2}\n\n']))
      .mockResolvedValue(new Response(null, { status: 401 }));
    vi.stubGlobal('fetch', fetchMock);
    const got: unknown[] = [];
    const disconnect = new SseSignalSource('/s', () => 'tok', 1).connect((raw) => got.push(raw));
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect(got).toEqual([{ n: 1 }, { n: 2 }]);
    expect(fetchMock.mock.calls[0][1].headers).toMatchObject({ Authorization: 'Bearer tok', Accept: 'text/event-stream' });
    // 401 뒤에는 다시 연결하지 않는다
    await new Promise((r) => setTimeout(r, 30));
    expect(fetchMock).toHaveBeenCalledTimes(3);
    disconnect();
  });
});
