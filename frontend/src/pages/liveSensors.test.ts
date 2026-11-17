import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ProctorLiveRoom } from '../api/proctorHome';
import type { RoomLayout, SensorNode, SensorPlacement } from '../api/types';
import { pollLatest } from '../lib/pollLatest';

const roomSensors = vi.fn();
vi.mock('../api/service', () => ({ roomSensors: (...args: unknown[]) => roomSensors(...args) }));
const { liveSensorsLoader, withLiveSensors } = await import('./liveSensors');

const node = (id: number, status: SensorNode['status']): SensorNode => ({ sensorNodeId: id, name: `S${id}`, positionHint: '', macSuffix: '', status, lastRssi: null, lastSeenAt: null });
const place = (id: number): SensorPlacement => ({ sensorNodeId: id, anchorNo: id, posXM: id, posYM: 1, heightM: 1 });
const room = (layout: RoomLayout | null): ProctorLiveRoom => ({ rooms: [{ roomId: 'r1', name: '1실' }], roomId: 'r1', name: '1실', widthM: 8, depthM: 6, layout, sensors: [node(1, 'online')] });
const layout = { versionNo: 1, seats: [], zones: [], sensors: [place(1)] } as unknown as RoomLayout;

afterEach(() => { vi.useRealTimers(); roomSensors.mockReset(); });

describe('실시간 탐지 센서 갱신 (LR-12)', () => {
  it('5초마다 고사실 센서를 다시 읽고, 화면을 떠나면(stop) 더 읽지 않는다', async () => {
    vi.useFakeTimers();
    roomSensors.mockResolvedValue({ nodes: [], placements: [] });
    const seen: unknown[] = [];
    const polling = pollLatest(liveSensorsLoader('r1'), (v) => seen.push(v), () => {});
    await vi.advanceTimersByTimeAsync(0);
    expect(roomSensors).toHaveBeenCalledTimes(1);
    expect(roomSensors.mock.calls[0][0]).toBe('r1');
    await vi.advanceTimersByTimeAsync(5000);
    await vi.advanceTimersByTimeAsync(5000);
    expect(roomSensors).toHaveBeenCalledTimes(3);
    polling.stop();
    await vi.advanceTimersByTimeAsync(20000);
    expect(roomSensors).toHaveBeenCalledTimes(3);
    expect(seen).toHaveLength(3);
  });

  it('고사실이 없으면 서버에 묻지 않는다', async () => {
    await expect(liveSensorsLoader(null)(new AbortController().signal)).resolves.toBeNull();
    expect(roomSensors).not.toHaveBeenCalled();
  });

  it('다시 읽은 연결 상태·배치로 화면 자료를 바꾸고, 아직 없으면 처음 자료를 쓴다', () => {
    const first = room(layout);
    expect(withLiveSensors(first, null)).toBe(first);
    const next = withLiveSensors(first, { nodes: [node(1, 'offline'), node(2, 'offline')], placements: [place(1), place(2)] });
    expect(next.sensors.map((s) => s.status)).toEqual(['offline', 'offline']);
    expect(next.layout?.sensors).toEqual([place(1), place(2)]);
    expect(first.sensors[0].status).toBe('online');
  });

  it('배치가 없는 고사실은 연결 상태만 바꾼다', () => {
    const next = withLiveSensors(room(null), { nodes: [node(1, 'offline')], placements: [place(1)] });
    expect(next.layout).toBeNull();
    expect(next.sensors[0].status).toBe('offline');
  });
});
