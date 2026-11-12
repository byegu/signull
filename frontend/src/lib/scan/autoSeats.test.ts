import { describe, expect, it } from 'vitest';
import test3 from './__fixtures__/classroom-test3.json';
import test4 from './__fixtures__/classroom-test4.json';
import separatedDesks from './samples/classroom-3x3.json';
import { DESK_D, DESK_W } from '../grid';
import { buildTwin, chairForward, deskStats, EMPTY_EDITS, expandAutoSeats, parseScan, scanToTwin, type ScanEdits, type TwinDraft } from '.';

// 픽스처: 같은 교실(의자 19개)을 책상·의자 배치를 바꿔 가며 스캔한 room.json 에서 coreModel 만 뺀 것
// - samples/classroom-3x3 (103_test_2): 1인용 책상 9개 + 붙은 테이블
// - classroom-test3 (103_test_3): 책상 대부분이 붙어 큰 테이블로 잡히고, 일체형 의자는 의자로만 잡힘
// - classroom-test4 (103_test_4): 의자를 책상에서 빼 둔 상태. 4m 테이블에 의자 1개
// 기대 좌석 수는 실제 의자 수(19)와 1~3석 이내

const edits = (e: Partial<ScanEdits>): ScanEdits => ({ ...EMPTY_EDITS, ...e });
const minSeatGap = (t: TwinDraft) => {
  let min = Infinity;
  t.seats.forEach((a, i) => t.seats.slice(i + 1).forEach((b) => (min = Math.min(min, Math.hypot(a.posXM - b.posXM, a.posYM - b.posYM)))));
  return min;
};
const count = (t: TwinDraft, auto?: string) => t.plan.objects.filter((o) => o.role === 'seat' && o.auto === auto).length;

describe('책상·의자 쌍 통계', () => {
  it('딸린 책상은 모두 의자 앞(+z) 쪽에 있다', () => {
    for (const raw of [separatedDesks, test3, test4]) {
      const scan = parseScan(raw);
      const byId = new Map(scan.objects.map((o) => [o.id, o]));
      for (const c of scan.objects.filter((o) => o.category === 'chair')) {
        const t = byId.get(c.parentId ?? '');
        if (t?.category !== 'table') continue;
        const [fx, fy] = chairForward(c.yaw);
        expect((t.cx - c.cx) * fx + (t.cy - c.cy) * fy).toBeGreaterThan(0);
      }
    }
  });

  it('쌍의 중앙값으로 거리·크기를 잡고, 쌍이 없으면 표준 책상', () => {
    const s = deskStats(parseScan(test4).objects);
    expect(s.pairs).toBeGreaterThan(5);
    expect(s.offset).toBeCloseTo(0.27, 1);
    expect(s.w).toBeCloseTo(0.8, 1);
    expect(deskStats([])).toMatchObject({ offset: 0.3, w: DESK_W, d: DESK_D, pairs: 0 });
  });
});

describe('자동 좌석 (좌석 기준 자동)', () => {
  it.each([
    ['test_2', separatedDesks, { seats: 17, desk: 9, split: 7, chair: 1 }],
    ['test_3', test3, { seats: 18, desk: 4, split: 9, chair: 5 }],
    ['test_4', test4, { seats: 17, desk: 7, split: 8, chair: 2 }],
  ])('%s: 스캔된 책상 + 나눈 조각 + 의자 앞 책상', (_, raw, want) => {
    const t = scanToTwin(parseScan(raw));
    expect(t.seatBasis).toBe('desk');
    expect({ seats: t.seats.length, desk: count(t), split: count(t, 'split'), chair: count(t, 'chair') }).toEqual(want);
    // 좌석끼리 겹치지 않는다
    expect(minSeatGap(t)).toBeGreaterThan(0.3);
  });

  it('나눈 조각은 의자마다 하나, 원래 테이블 안에 있고 서로 겹치지 않는다', () => {
    const scan = parseScan(test3);
    const out = expandAutoSeats(scan);
    const pieces = out.objects.filter((o) => o.auto === 'split');
    for (const id of new Set(pieces.map((p) => p.sourceId!))) {
      const ps = pieces.filter((p) => p.sourceId === id);
      const table = scan.objects.find((o) => o.id === id)!;
      const kids = scan.objects.filter((o) => o.category === 'chair' && o.parentId === id);
      expect(ps).toHaveLength(kids.length);
      // 의자는 새 조각에 딸린 것으로 바뀐다
      for (const k of kids) expect(ps.map((p) => p.id)).toContain(out.objects.find((o) => o.id === k.id)!.parentId);
      // 조각 면적 합은 테이블 면적 이하
      expect(ps.reduce((sum, p) => sum + p.w * p.d, 0)).toBeLessThanOrEqual(table.w * table.d + 1e-6);
    }
  });

  it('의자가 일부에만 있는 긴 테이블은 남는 부분을 고정 구역으로 둔다', () => {
    const t = scanToTwin(parseScan(test4));
    const rest = t.plan.objects.filter((o) => o.auto === 'rest');
    expect(rest.length).toBeGreaterThan(0);
    expect(rest.every((o) => o.role === 'fixed')).toBe(true);
    expect(t.zones.filter((z) => z.zoneType === 'fixed')).toHaveLength(3);
  });

  it('책상 없는 의자 앞(+z)에 책상을 만들고 경고한다', () => {
    const scan = parseScan(test3);
    const made = expandAutoSeats(scan).objects.filter((o) => o.auto === 'chair');
    expect(made).toHaveLength(5);
    for (const d of made) {
      const c = scan.objects.find((o) => o.id === d.sourceId)!;
      const [fx, fy] = chairForward(c.yaw);
      expect((d.cx - c.cx) * fx + (d.cy - c.cy) * fy).toBeGreaterThan(0.1);
      expect(d.yaw).toBe(c.yaw);
    }
    expect(scanToTwin(scan).warnings.some((w) => w.includes('의자 5개 앞에 책상'))).toBe(true);
  });

  it('수납장에 딸린 의자는 자동 좌석에서 뺀다', () => {
    const scan = parseScan(test3);
    const byId = new Map(scan.objects.map((o) => [o.id, o]));
    const teacher = scan.objects.filter((o) => o.category === 'chair' && byId.get(o.parentId ?? '')?.category === 'storage');
    expect(teacher.length).toBeGreaterThan(0);
    const out = expandAutoSeats(scan).objects;
    for (const c of teacher) expect(out.some((o) => o.sourceId === c.id)).toBe(false);
  });

  it('같은 의자를 두 번 잡으면 좌석은 하나', () => {
    const scan = parseScan(test4);
    const before = scanToTwin(scan).seats.length;
    const chair = expandAutoSeats(scan).objects.find((o) => o.auto === 'chair')!;
    const orig = scan.objects.find((o) => o.id === chair.sourceId)!;
    const dup = { ...orig, id: `${orig.id}-dup`, cx: orig.cx + 0.1 };
    expect(scanToTwin({ ...scan, objects: [...scan.objects, dup] }).seats).toHaveLength(before);
  });

  it('좌석 기준을 스캔된 책상만으로 바꾸면 자동으로 만들지 않는다', () => {
    const t = scanToTwin(parseScan(test4), { seatBasis: 'desk' });
    expect(t.plan.objects.some((o) => o.auto)).toBe(false);
    expect(t.seats).toHaveLength(7);
  });
});

describe('자동 좌석 수정', () => {
  const scan = parseScan(test4);
  const base = buildTwin(scan, EMPTY_EDITS);

  it('수정 기록이 없으면 scanToTwin 자동 결과와 같다', () => {
    expect(base.seats).toEqual(scanToTwin(scan).seats);
  });

  it('자동 나누기를 끄면 그 테이블은 통째로 고정 구역이 된다', () => {
    const piece = base.plan.objects.find((o) => o.auto === 'split')!;
    const n = base.plan.objects.filter((o) => o.auto === 'split' && o.sourceId === piece.sourceId).length;
    const t = buildTwin(scan, edits({ noAutoSplit: [piece.sourceId!] }));
    expect(t.seats).toHaveLength(base.seats.length - n);
    expect(t.plan.objects.find((o) => o.id === piece.sourceId)?.role).toBe('fixed');
    expect(t.plan.objects.some((o) => o.sourceId === piece.sourceId)).toBe(false);
  });

  it('만든 책상을 지우면 다시 생기지 않는다', () => {
    const made = base.plan.objects.find((o) => o.auto === 'chair')!;
    const t = buildTwin(scan, edits({ objects: { [made.id]: { deleted: true } } }));
    expect(t.seats).toHaveLength(base.seats.length - 1);
    expect(t.plan.objects.some((o) => o.auto === 'chair' && o.sourceId === made.sourceId)).toBe(false);
  });

  it('직접 나누기한 테이블은 자동으로 나누지 않는다', () => {
    const piece = base.plan.objects.find((o) => o.auto === 'split')!;
    const t = buildTwin(scan, edits({ splits: { [piece.sourceId!]: { cols: 2, rows: 1 } } }));
    expect(t.plan.objects.some((o) => o.auto && o.sourceId === piece.sourceId)).toBe(false);
    expect(t.plan.objects.filter((o) => o.id.startsWith(`${piece.sourceId}:`) && !o.auto)).toHaveLength(2);
  });
});
