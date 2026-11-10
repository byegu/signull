import { describe, expect, it } from 'vitest';
import { DefaultSignalParser, InMemorySignalSource, ProctorAlertCenter, alertText, isNewOrEscalated, type SignalAlert, type SignalInput } from './signalAlerts';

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
  it('문구가 없으면 후보 좌석으로 만든다', () => {
    expect(alertText(parse())).toEqual({ title: '의심 무선 신호', description: 'C3·C2번 좌석 주변을 확인해 주세요' });
    expect(alertText(parse({ message: '바로 확인', level: 'high' })).description).toBe('바로 확인');
    expect(alertText(parse({ candidates: [], seatLabel: null })).description).toBe('고사실 안을 확인해 주세요');
  });
});
