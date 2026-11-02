import { describe, expect, it } from 'vitest';
import type { CornerPoint, LayoutResult } from '../../api/layout';
import { DESK_FORWARD, seatParts } from '../grid';
import { refsReady, refsStatus } from './refs';
import { filledSeats, photoSeats, seatTemplate, toScanLayoutInput } from './toLayout';

const desk = (id: string, x: number, y: number, yaw = 0) => ({
  object_id: id,
  type: 'desk' as const,
  pose: { x, y, z: 0, yaw_deg: yaw },
  size: { width: 0.8, depth: 0.65, height: 0.75 },
  confidence: 0.9,
});
const seat = (row: number, col: number, deskId: string) => ({
  seat_id: `R${row}-C${col}`,
  label: `${String.fromCharCode(64 + row)}${col}`,
  row,
  col,
  desk_id: deskId,
  confidence: 0.9,
  detected: true,
});

const desks = [desk('desk-001', 2, 2), desk('desk-002', 3.13, 2.05, 12)];
const result: LayoutResult = {
  room: { w: 8.04, d: 6.5, h: 2.8 },
  room_estimated: true,
  desk: { w: 0.8, d: 0.65, h: 0.75 },
  template: null,
  twin: {
    objects: [...desks, { type: 'door' }],
    seats: [seat(1, 1, 'desk-001'), seat(1, 2, 'desk-002')],
    layout: { rows: 1, cols: 2 },
  },
  photos: [],
  warnings: [],
  score: 0.9,
  elapsed: 3,
};

describe('사진 바닥 기준', () => {
  it('모서리만 쓰면 3곳 이상이어야 한다', () => {
    expect(refsStatus([[1, 1], [2, 2], null, null], []).ok).toBe(false);
    expect(refsStatus([[1, 1], [2, 2], [3, 3], null], []).ok).toBe(true);
  });

  it('벽선 점은 벽마다 2점까지만 센다', () => {
    const two: CornerPoint[] = [[1, 1], [2, 2], null, null];
    const sameWall = [1, 2, 3].map((k) => ({ wall: 'back' as const, uv: [k, k] as [number, number] }));
    expect(refsStatus(two, sameWall)).toMatchObject({ ok: true, eq: 6 });
    expect(refsStatus([[1, 1], null, null, null], sameWall).ok).toBe(false);
  });

  it('보이는 모서리로 이미 정해진 벽선 점은 덜 센다', () => {
    const front = [1, 2].map((k) => ({ wall: 'front' as const, uv: [k, 0] as [number, number] }));
    const left = [1, 2].map((k) => ({ wall: 'left' as const, uv: [0, k] as [number, number] }));
    // 앞-왼쪽·앞-오른쪽 모서리가 보이면 칠판 벽선은 이미 정해져 있다
    expect(refsStatus([[1, 1], [2, 2], null, null], front)).toMatchObject({ ok: false, eq: 4 });
    // 왼쪽 벽은 앞-왼쪽 모서리 하나만 걸쳐 있어 점 2개 중 1개만 새 정보
    expect(refsStatus([[1, 1], [2, 2], null, null], left)).toMatchObject({ ok: false, eq: 5 });
    expect(refsStatus([[1, 1], [2, 2], null, null], [...left, ...front, { wall: 'back', uv: [5, 5] }])).toMatchObject({ ok: true, eq: 6 });
  });

  it('모서리 4칸을 다 정해야(건너뛰기 포함) 준비된 것으로 본다', () => {
    expect(refsReady([[1, 1], [2, 2], [3, 3]], [])).toBe(false);
    expect(refsReady([[1, 1], [2, 2], [3, 3], null], [])).toBe(true);
  });
});

describe('사진 분석 결과 → 고사실 배치', () => {
  it('좌석 좌표는 책상+의자 세트 중심: 평면도에 다시 그리면 책상 중심이 검출 위치와 같다', () => {
    const seats = photoSeats(result);
    expect(seats.map((s) => s.label)).toEqual(['A1', 'A2']);
    expect(seats[0]).toMatchObject({ posXM: 2, posYM: 2 + Math.round(DESK_FORWARD * 100) / 100, rowNo: 1, colNo: 1, rotDeg: 0 });
    seats.forEach((s, i) => {
      const center = seatParts(s, 0.65).desk;
      expect(center[0]).toBeCloseTo(desks[i].pose.x, 1);
      expect(center[1]).toBeCloseTo(desks[i].pose.y, 1);
    });
    expect(seats[1].rotDeg).toBe(12);
  });

  it('기존 importScanLayout 형식으로 넘긴다 (교실 크기·책상 규격은 분석에 쓴 값)', () => {
    const input = toScanLayoutInput(result, '교육장 A');
    expect(input).toMatchObject({ name: '교육장 A', widthM: 8.04, depthM: 6.5, deskWM: 0.8, deskDM: 0.65, deskHM: 0.75, heightM: 2.8, walls: [], zones: [] });
    expect(input.seats).toHaveLength(2);
  });

  it('책상을 못 찾은 좌석은 뺀다', () => {
    const broken = { ...result, twin: { ...result.twin, seats: [...result.twin.seats, seat(2, 1, 'desk-999')] } };
    expect(photoSeats(broken)).toHaveLength(2);
  });
});

describe('좌석 배치(행·열) 입력', () => {
  it('둘 다 비우면 보내지 않는다 (검출 위치 그대로)', () => {
    expect(seatTemplate('', ' ', false)).toEqual({ template: null });
  });

  it('행·열·짝꿍을 숫자로 보낸다', () => {
    expect(seatTemplate('5', '6', true)).toEqual({ template: { rows: 5, cols: 6, pairs: true } });
    expect(seatTemplate('4', '7', false)).toEqual({ template: { rows: 4, cols: 7, pairs: false } });
  });

  it('하나만 넣었거나 범위를 벗어나면 안내한다', () => {
    expect(seatTemplate('5', '', false)).toHaveProperty('error');
    expect(seatTemplate('0', '6', false)).toHaveProperty('error');
    expect(seatTemplate('27', '6', false)).toHaveProperty('error');
    expect(seatTemplate('5', '31', false)).toHaveProperty('error');
  });

  it('짝꿍은 한 행 좌석 수가 짝수여야 한다', () => {
    expect(seatTemplate('5', '7', true)).toEqual({ error: '짝꿍 배치는 한 행 좌석 수가 짝수여야 해요' });
  });

  it('격자로 채운 칸(검출 안 됨)을 센다', () => {
    const filled = { ...seat(2, 1, 'desk-001'), detected: false };
    expect(filledSeats(result)).toBe(0);
    expect(filledSeats({ ...result, twin: { ...result.twin, seats: [...result.twin.seats, filled] } })).toBe(1);
  });
});
