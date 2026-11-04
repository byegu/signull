import { describe, expect, it } from 'vitest';
import meetingRoom from './__fixtures__/meeting-room.json';
import separatedDesks from './samples/classroom-3x3.json';
import { parseScan, scanTextToTwin, scanToTwin, ScanParseError } from '.';
import { DESK_FORWARD } from '../grid';

// 픽스처: OpenPlan3D(RoomPlan) 실제 스캔 room.json 에서 coreModel(바이너리)만 뺀 것
// - meeting-room (103_test_1): 책상이 붙어 큰 테이블 4개로 잡힌 회의실형, 의자 16개
// - samples/classroom-3x3 (103_test_2): 1인용 책상 9개 + 붙은 큰 테이블, 의자 19개 (화면의 예시 스캔으로도 쓴다)
// 스캔된 책상만(desk) 기대값은 같은 스캔을 Python 시제품 변환기로 돌린 결과와 맞춘 것

type FrontOpt = 'auto' | 'top' | 'bottom' | 'left' | 'right';
const twin = (raw: unknown, front?: FrontOpt) => scanToTwin(parseScan(raw), { front });
const deskOnly = (raw: unknown, front?: FrontOpt) => scanToTwin(parseScan(raw), { front, seatBasis: 'desk' });

describe('RoomPlan 어댑터', () => {
  it('room.json 을 공통 스캔 결과로 바꾼다', () => {
    const scan = parseScan(separatedDesks);
    expect(scan.scanner).toBe('roomplan');
    expect(scan.walls).toHaveLength(16);
    expect(scan.doors).toHaveLength(1);
    expect(scan.windows).toHaveLength(3);
    expect(scan.objects.filter((o) => o.category === 'table')).toHaveLength(12);
    expect(scan.objects.filter((o) => o.category === 'chair')).toHaveLength(19);
  });

  it('room.json 이 아닌 JSON 은 이유를 담아 거부한다', () => {
    expect(() => parseScan({ hello: 'world' })).toThrow(ScanParseError);
    expect(() => parseScan({ hello: 'world' })).toThrow(/지원하는 스캔 파일이 아니에요/);
    expect(() => parseScan([1, 2, 3])).toThrow(ScanParseError);
    expect(() => scanTextToTwin('not json')).toThrow(/JSON 파일이 아니거나/);
  });

  it('벽이 없거나 물체 좌표가 깨지면 거부한다', () => {
    expect(() => parseScan({ walls: [], objects: [] })).toThrow(/벽이 하나도/);
    const broken = { ...separatedDesks, objects: [{ category: { table: {} }, dimensions: [1, 1, 1] }] };
    expect(() => parseScan(broken)).toThrow(/objects\[0\]의 위치/);
  });
});

describe('회의실형 스캔 (책상 붙음)', () => {
  const t = twin(meetingRoom);

  it('TV 가 붙은 벽을 칠판 쪽(위)으로 판별한다', () => {
    expect(t.front).toBe('top');
    expect(t.frontDetected).toBe(true);
    expect(t.room).toEqual({ widthM: 8.94, depthM: 7.85, heightM: 2.73 });
  });

  it('큰 테이블 4개를 딸린 의자마다 나눠 의자 16개 = 16석', () => {
    expect(t.seatBasis).toBe('desk');
    expect(t.seats).toHaveLength(16);
    expect(t.plan.objects.filter((o) => o.role === 'seat').every((o) => o.auto === 'split')).toBe(true);
    // 책상·의자 쌍이 없는 스캔이라 조각 크기는 표준 책상 이하
    expect(t.desk.wM).toBeLessThanOrEqual(0.65);
    expect(t.warnings.some((w) => w.includes('붙은 테이블 4개'))).toBe(true);
  });

  it('의자가 없는 테이블 부분 2곳은 고정 구역, 문 1개는 문 구역', () => {
    expect(t.zones.filter((z) => z.zoneType === 'fixed')).toHaveLength(2);
    expect(t.plan.objects.filter((o) => o.auto === 'rest').every((o) => o.role === 'fixed')).toBe(true);
    const door = t.zones.find((z) => z.zoneType === 'door')!;
    expect(door.xM).toBeCloseTo(0.2);
    expect(door.wM).toBeCloseTo(0.84);
  });
});

describe('분리형 스캔, 스캔된 책상만 (책상 9개)', () => {
  const t = deskOnly(separatedDesks);

  it('책상 하나를 좌석 하나로 3×3 배치를 만든다', () => {
    expect(t.front).toBe('top');
    expect(t.seatBasis).toBe('desk');
    expect(t.seats.map((s) => s.label)).toEqual(['A1', 'A2', 'A3', 'B1', 'B2', 'B3', 'C1', 'C2', 'C3']);
    expect(Math.max(...t.seats.map((s) => s.rowNo ?? 0))).toBe(3);
    // 좌석 좌표는 책상+의자 세트 중심: 책상 중심(5.19, 3.56)에서 뒤로 0.22m
    const b2 = t.seats.find((s) => s.label === 'B2')!;
    expect(b2.posXM).toBeCloseTo(5.19, 1);
    expect(b2.posYM).toBeCloseTo(3.56 + DESK_FORWARD, 1);
    expect(t.seats.every((s) => s.confidence === 'high')).toBe(true);
  });

  it('고정 구역 3개, 경고 없음', () => {
    const fixed = t.zones.filter((z) => z.zoneType === 'fixed');
    expect(fixed).toHaveLength(3);
    expect(fixed[0]).toMatchObject({ xM: 4.28, yM: 6.7, wM: 1.7, hM: 1.27 });
    expect(t.warnings).toEqual([]);
  });

  it('좌석 책상 크기는 중앙값으로 통일하고, 각도는 스캔 그대로 둔다', () => {
    expect(t.desk.wM).toBeGreaterThanOrEqual(0.4);
    expect(t.desk.dM).toBeGreaterThanOrEqual(0.3);
    expect(Math.round(t.desk.wM * 20)).toBeCloseTo(t.desk.wM * 20, 6);
    for (const s of t.seats) expect(Math.abs(s.rotDeg)).toBeLessThanOrEqual(90);
    // 실제 스캔이라 모든 책상이 정확히 0°는 아니다
    expect(t.seats.some((s) => s.rotDeg !== 0)).toBe(true);
  });

  it('문·창문·장애물도 구역으로 나오고 벽 윤곽이 있다', () => {
    expect(t.zones.filter((z) => z.zoneType === 'window')).toHaveLength(3);
    expect(t.zones.filter((z) => z.zoneType === 'door')).toHaveLength(1);
    expect(t.zones.some((z) => z.zoneType === 'obstacle')).toBe(true);
    expect(t.walls).toHaveLength(16);
  });

  it('3D 보기용 높이를 바닥 기준 실측으로 낸다', () => {
    expect(t.room.heightM).toBeCloseTo(2.61, 2);
    expect(t.desk.hM).toBeGreaterThanOrEqual(0.7);
    expect(t.desk.hM).toBeLessThanOrEqual(0.9);
    const door = t.zones.find((z) => z.zoneType === 'door')!;
    expect(door.zM).toBeLessThan(0.05);
    expect(door.heightM).toBeCloseTo(2.05, 1);
    for (const w of t.zones.filter((z) => z.zoneType === 'window')) {
      // 창턱은 바닥 위, 창문 위 끝은 천장 아래
      expect(w.zM).toBeGreaterThan(0.3);
      expect(w.zM! + w.heightM!).toBeLessThanOrEqual(t.room.heightM + 0.05);
    }
    // 벽에 걸린 TV 는 바닥에서 떠 있다
    const tv = t.zones.find((z) => z.zoneType === 'obstacle' && z.label === 'TV·칠판')!;
    expect(tv.zM).toBeGreaterThan(0.5);
    for (const f of t.zones.filter((z) => z.zoneType === 'fixed')) expect(f.heightM).toBeGreaterThan(0.5);
  });

  it('세로 좌표가 없는 예전 스캔은 바닥 0, 창턱 0.9m 로 본다', () => {
    const scan = parseScan(separatedDesks);
    const strip = <T extends { yCenter?: number }>(x: T) => ({ ...x, yCenter: undefined });
    const old = scanToTwin(
      { ...scan, walls: scan.walls.map(strip), windows: scan.windows.map(strip), doors: scan.doors.map(strip), objects: scan.objects.map(strip) },
      { seatBasis: 'desk' },
    );
    expect(old.zones.filter((z) => z.zoneType === 'window').every((w) => w.zM === 0.9)).toBe(true);
    expect(old.zones.find((z) => z.zoneType === 'door')!.zM).toBe(0);
  });

  it('좌석은 모두 교실 안쪽에 있다', () => {
    for (const s of t.seats) {
      expect(s.posXM).toBeGreaterThan(0);
      expect(s.posXM).toBeLessThan(t.room.widthM);
      expect(s.posYM).toBeGreaterThan(0);
      expect(s.posYM).toBeLessThan(t.room.depthM);
    }
  });
});

describe('칠판 방향 직접 지정', () => {
  it('왼쪽을 칠판으로 지정하면 가로·세로가 바뀌고 좌석 수는 같다', () => {
    const top = deskOnly(separatedDesks, 'top');
    const left = deskOnly(separatedDesks, 'left');
    expect(left.frontDetected).toBe(false);
    expect(left.room.widthM).toBe(top.room.depthM);
    expect(left.room.depthM).toBe(top.room.widthM);
    expect(left.seats).toHaveLength(9);
  });

  it('반대쪽(아래)을 칠판으로 지정하면 앞뒤 행 순서가 뒤집힌다', () => {
    const top = deskOnly(separatedDesks, 'top');
    const bottom = deskOnly(separatedDesks, 'bottom');
    const frontRowTop = top.seats.filter((s) => s.rowNo === 1).map((s) => s.sourceObjectId).sort();
    const backRowBottom = bottom.seats.filter((s) => s.rowNo === 3).map((s) => s.sourceObjectId).sort();
    expect(backRowBottom).toEqual(frontRowTop);
  });

  it('TV 가 없으면 위쪽으로 가정하고 경고한다', () => {
    const noTv = { ...separatedDesks, objects: separatedDesks.objects.filter((o) => !('television' in o.category)) };
    const t = twin(noTv);
    expect(t.front).toBe('top');
    expect(t.frontDetected).toBe(false);
    expect(t.warnings.some((w) => w.includes('칠판(TV)'))).toBe(true);
  });
});
