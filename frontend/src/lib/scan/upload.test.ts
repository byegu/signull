/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import meetingRoom from './__fixtures__/meeting-room.json';
import separatedDesks from './samples/classroom-3x3.json';
import { DESK_FORWARD, DESK_W } from '../grid';
import { buildTwin, EMPTY_EDITS, hasEdits, loadScanFile, newObject, parseScan, splitTable, type ScanEdits } from '.';

// ZIP 픽스처: meeting-room.json 을 OpenPlan3D Full Dataset 구조(manifest + payload)로 묶은 것과
// manifest 없이 deflate 로 묶은 것, room.json 이 없는 것
const zipBlob = (name: string) => new Blob([readFileSync(new URL(`./__fixtures__/${name}`, import.meta.url))]);
const textBlob = (v: unknown) => new Blob([typeof v === 'string' ? v : JSON.stringify(v)]);

describe('스캔 파일 읽기', () => {
  it('Full Dataset ZIP 에서 manifest 가 가리키는 room.json 만 꺼낸다', async () => {
    const { scan, entryName } = await loadScanFile(zipBlob('openplan3d-full-dataset.zip'));
    expect(entryName).toBe('payload/file_00002.json');
    expect(scan.walls).toHaveLength(12);
  });

  it('manifest 가 없으면 JSON 내용으로 room.json 을 찾는다 (deflate 압축)', async () => {
    const { scan, entryName } = await loadScanFile(zipBlob('deflate-no-manifest.zip'));
    expect(entryName).toBe('scan/room.json');
    expect(scan.objects.length).toBeGreaterThan(0);
  });

  it('room.json 하나도 그대로 받는다', async () => {
    const { scan, entryName } = await loadScanFile(textBlob(separatedDesks));
    expect(entryName).toBeNull();
    expect(scan.walls).toHaveLength(16);
  });

  it('room.json 이 없는 ZIP, 엉뚱한 파일은 안내 문구로 거부한다', async () => {
    await expect(loadScanFile(zipBlob('no-room-json.zip'))).rejects.toThrow(/ZIP 안에서 스캔 결과/);
    await expect(loadScanFile(textBlob('hello'))).rejects.toThrow(/JSON 파일이 아니거나/);
    await expect(loadScanFile(textBlob({ a: 1 }))).rejects.toThrow(/지원하는 스캔 파일이 아니에요/);
  });
});

describe('수정 기록 적용', () => {
  const meeting = parseScan(meetingRoom);
  const separated = parseScan(separatedDesks);
  const edits = (e: Partial<ScanEdits>): ScanEdits => ({ ...EMPTY_EDITS, ...e });

  it('수정 기록이 비어 있으면 자동 판정과 같다', () => {
    const t = buildTwin(separated, EMPTY_EDITS);
    expect(hasEdits(EMPTY_EDITS)).toBe(false);
    expect(hasEdits(edits({ noAutoSplit: ['x'] }))).toBe(true);
    // 책상 9 + 붙은 테이블 나눈 조각 7 + 의자 앞 책상 1
    expect(t.seats).toHaveLength(17);
    expect(t.zones.filter((z) => z.zoneType === 'fixed')).toHaveLength(2);
  });

  it('큰 테이블을 가로 4 × 세로 2 로 나누면 8석이 책상 기준으로 바뀐다 (스캔된 책상만)', () => {
    const big = meeting.objects.filter((o) => o.category === 'table').reduce((a, b) => (b.w * b.d > a.w * a.d ? b : a));
    const t = buildTwin(meeting, edits({ seatBasis: 'desk', splits: { [big.id]: { cols: 4, rows: 2 } } }));
    expect(t.seatBasis).toBe('desk');
    expect(t.seats).toHaveLength(8);
    expect(t.seats.every((s) => s.sourceObjectId.startsWith(`${big.id}:`))).toBe(true);
    expect(t.zones.filter((z) => z.zoneType === 'fixed')).toHaveLength(3);
  });

  it('나눈 조각은 원래 테이블 면적을 나눠 갖고 높이는 물려받는다', () => {
    const big = meeting.objects.find((o) => o.category === 'table')!;
    const pieces = splitTable(big, 3, 2);
    expect(pieces).toHaveLength(6);
    expect(pieces.every((p) => p.h === big.h && p.yCenter === big.yCenter)).toBe(true);
    const area = pieces.reduce((sum, p) => sum + p.w * p.d, 0);
    expect(area).toBeCloseTo(big.w * big.d);
  });

  it('좌석 책상을 지우거나 장애물로 바꾸면 좌석에서 빠진다', () => {
    const base = buildTwin(separated, EMPTY_EDITS);
    const [a, b] = base.seats.map((s) => s.sourceObjectId);
    const t = buildTwin(separated, edits({ objects: { [a]: { deleted: true }, [b]: { role: 'obstacle' } } }));
    expect(t.seats).toHaveLength(base.seats.length - 2);
    expect(t.zones.some((z) => z.zoneType === 'obstacle' && z.zoneId === `obstacle-${b}`)).toBe(true);
    expect(t.plan.objects.some((o) => o.id === a)).toBe(false);
  });

  it('고정 구역 테이블을 좌석으로 지정할 수 있다', () => {
    const fixedId = buildTwin(separated, EMPTY_EDITS).plan.objects.find((o) => o.role === 'fixed')!.id;
    const t = buildTwin(separated, edits({ objects: { [fixedId]: { role: 'seat' } } }));
    expect(t.seats).toHaveLength(18);
    expect(t.zones.filter((z) => z.zoneType === 'fixed')).toHaveLength(1);
  });

  it('종류를 사물함으로 바꾸면 장애물이 된다', () => {
    const id = buildTwin(separated, EMPTY_EDITS).seats[0].sourceObjectId;
    const t = buildTwin(separated, edits({ objects: { [id]: { category: 'storage' } } }));
    expect(t.seats).toHaveLength(16);
    expect(t.zones.find((z) => z.zoneId === `obstacle-${id}`)?.label).toBe('사물함');
  });

  it('기타로 바꾸면 붙인 이름이 장애물 라벨이 되고, 비우면 기타', () => {
    const [a, b] = buildTwin(separated, EMPTY_EDITS).seats.map((s) => s.sourceObjectId);
    const t = buildTwin(separated, edits({ objects: { [a]: { category: 'other', name: '  정수기  ' }, [b]: { category: 'other', name: '' } } }));
    expect(t.zones.find((z) => z.zoneId === `obstacle-${a}`)?.label).toBe('정수기');
    expect(t.zones.find((z) => z.zoneId === `obstacle-${b}`)?.label).toBe('기타');
    // 다른 종류로 바꾸면 이름은 쓰지 않는다
    const back = buildTwin(separated, edits({ objects: { [a]: { category: 'storage', name: '정수기' } } }));
    expect(back.zones.find((z) => z.zoneId === `obstacle-${a}`)?.label).toBe('사물함');
  });

  it('교실 좌표에 추가한 책상은 그 위치에 좌석으로 생긴다 (칠판 방향을 바꿔도 같은 자리)', () => {
    const base = buildTwin(separated, edits({ front: 'left' }));
    const desk = newObject(base.frame, 'table', 1.5, 1.2);
    const t = buildTwin(separated, edits({ front: 'left', added: [desk] }));
    const placed = t.plan.objects.find((o) => o.id === desk.id)!;
    expect(placed.cx).toBeCloseTo(1.5, 2);
    expect(placed.cy).toBeCloseTo(1.2, 2);
    // 좌석 좌표는 그 책상 뒤에 의자를 붙인 세트의 중심
    const seat = t.seats.find((s) => s.sourceObjectId === desk.id)!;
    expect(seat.posXM).toBeCloseTo(1.5, 1);
    expect(seat.posYM).toBeCloseTo(1.2 + DESK_FORWARD, 1);
    // 추가한 책상은 바닥에 놓인다 (아래 끝 = 바닥)
    expect(desk.yCenter! - desk.h / 2).toBeCloseTo(base.frame.floorY, 6);
    // 추가한 책상은 교실 축과 나란하다
    const corners = t.plan.objects.find((o) => o.id === desk.id)!.corners;
    expect(corners[1][0] - corners[0][0]).toBeCloseTo(DESK_W, 2);
  });

  it('좌석 기준을 의자로 바꿀 수 있다', () => {
    const t = buildTwin(meeting, edits({ seatBasis: 'chair' }));
    expect(t.seatBasis).toBe('chair');
    expect(t.seats).toHaveLength(8);
  });

  it('벽마다 칠판으로 지정할 때의 방향이 있고, 그 방향으로 바꾸면 그 벽이 y=0 이 된다', () => {
    const t = buildTwin(separated, EMPTY_EDITS);
    const wall = t.plan.walls.find((w) => w.side === 'right')!;
    const turned = buildTwin(separated, edits({ front: wall.side }));
    const same = turned.plan.walls.find((w) => w.id === wall.id)!;
    expect(Math.max(same.a[1], same.b[1])).toBeLessThan(0.3);
  });
});
