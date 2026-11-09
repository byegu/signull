import { afterEach, describe, expect, it, vi } from 'vitest';
import { VideoWorkflow } from './workflow';
import fixture from '../../api/mock/fixtures/room103.json';
import type { VideoLayoutResult, VideoJob, VideoLayoutRequest } from '../../api/layout';
import { ApiError } from '../../api/types';

const result = fixture as unknown as VideoLayoutResult;
const req: VideoLayoutRequest = { frames: [], keyframes: [], room: { w: null, d: null, h: 2.7 }, desk: { w: 0.6, d: 0.4, h: 0.7 }, template: null };
afterEach(() => vi.unstubAllGlobals());

function controlled() {
  let complete!: (value: VideoLayoutResult) => void;
  let progress!: (job: VideoJob) => void;
  let signal!: AbortSignal;
  const analyze = vi.fn((_req: VideoLayoutRequest, options: { signal?: AbortSignal; onProgress?: (job: VideoJob) => void } = {}) => {
    signal = options.signal!;
    progress = options.onProgress!;
    return new Promise<VideoLayoutResult>((resolve) => { complete = resolve; });
  });
  const workflow = new VideoWorkflow({ analyze });
  workflow.bindRoom('A');
  return { workflow, analyze, complete: () => complete(result), progress: () => progress({ status: 'running', step: '추적 중', progress: 0.5, result: null, error: null }), signal: () => signal };
}

describe('영상 작업의 앱 수명', () => {
  it('복귀 시 배정 조회의 일시 오류는 분석을 보존하고 권한 해제는 폐기한다', async () => {
    const c = controlled();
    const run = c.workflow.analyze(req);
    c.workflow.handleScopeFailure(new ApiError(500, 'temporary'));
    expect(c.signal().aborted).toBe(false);
    expect(c.workflow.getSnapshot().analyzing).toBe(true);
    c.workflow.handleScopeFailure(new ApiError(403, 'unassigned'));
    expect(c.signal().aborted).toBe(true);
    c.complete();
    await run;
    expect(c.workflow.getSnapshot().result).toBeNull();
  });

  it('저장 도중 방을 A에서 B로 바꿨다가 A로 돌아와도 이전 저장은 현재 결과를 지우지 않는다', async () => {
    const c = controlled();
    const analysis = c.workflow.analyze(req);
    c.complete();
    await analysis;
    let complete!: () => void;
    let signal!: AbortSignal;
    const saved = c.workflow.save(async (s) => { signal = s; await new Promise<void>((resolve) => { complete = resolve; }); });
    c.workflow.bindRoom('B');
    c.workflow.bindRoom('A');
    c.workflow.set('name', '새 작업');
    expect(signal.aborted).toBe(true);
    complete();
    expect(await saved).toBe(false);
    expect(c.workflow.getSnapshot()).toMatchObject({ name: '새 작업', saving: false });
  });

  it('저장 실패는 결과를 보존하며 재시도 성공 후에는 중복 저장하지 않는다', async () => {
    const c = controlled();
    const analysis = c.workflow.analyze(req);
    c.complete();
    await analysis;
    expect(await c.workflow.save(async () => { throw new Error('저장 실패'); })).toBe(false);
    expect(c.workflow.getSnapshot()).toMatchObject({ result, error: '저장 실패', saving: false });
    let writes = 0;
    const persist = async () => { writes++; };
    expect(await c.workflow.save(persist)).toBe(true);
    expect(await c.workflow.save(persist)).toBe(false);
    expect(writes).toBe(1);
    expect(c.workflow.getSnapshot()).toMatchObject({ result: null, clip: null, saving: false });
  });
  it('화면 구독을 해제해도 작업을 유지하고 복귀 시 진행률과 결과를 제공한다', async () => {
    const c = controlled();
    const leave = c.workflow.subscribe(() => undefined);
    const run = c.workflow.analyze(req);
    leave();
    c.progress();
    expect(c.signal().aborted).toBe(false);
    expect(c.workflow.getSnapshot()).toMatchObject({ analyzing: true, job: { progress: 0.5 } });
    c.workflow.subscribe(() => undefined);
    c.complete();
    await run;
    expect(c.workflow.getSnapshot()).toMatchObject({ analyzing: false, result });
  });

  it('실행 중 다시 눌러도 분석 작업을 중복 제출하지 않는다', async () => {
    const c = controlled();
    const run = c.workflow.analyze(req);
    await c.workflow.analyze(req);
    expect(c.analyze).toHaveBeenCalledTimes(1);
    c.complete();
    await run;
  });

  it('화면 구독이 없어도 프레임 준비를 완료하고 교체된 영상의 늦은 응답을 무시한다', async () => {
    let complete!: (value: { frames: Blob[]; keyframes: number[]; duration: number }) => void;
    let signal!: AbortSignal;
    let created = 0;
    vi.stubGlobal('URL', { createObjectURL: () => `blob:${++created}`, revokeObjectURL: vi.fn() });
    const workflow = new VideoWorkflow({ extract: async (_file, options) => {
      signal = options!.signal!;
      return new Promise((resolve) => { complete = resolve; });
    } });
    workflow.bindRoom('A');
    const leave = workflow.subscribe(() => undefined);
    const run = workflow.pickFile(new File(['video'], 'first.mp4', { type: 'video/mp4' }));
    leave();
    expect(signal.aborted).toBe(false);
    complete({ frames: [new Blob(['frame'])], keyframes: [0], duration: 20 });
    await run;
    expect(workflow.getSnapshot()).toMatchObject({ extracting: null, frames: { duration: 20 }, thumbs: ['blob:2'] });
    const second = workflow.pickFile(new File(['next'], 'second.mp4', { type: 'video/mp4' }));
    workflow.removeClip();
    complete({ frames: [new Blob(['late'])], keyframes: [0], duration: 30 });
    await second;
    expect(workflow.getSnapshot()).toMatchObject({ clip: null, frames: null, thumbs: [], extracting: null });
  });

  it.each(['cancel', 'dispose', 'room'] as const)('%s 후 늦은 완료나 진행률은 상태를 되살리지 않는다', async (action) => {
    const c = controlled();
    const run = c.workflow.analyze(req);
    if (action === 'room') c.workflow.bindRoom('B');
    else if (action === 'cancel') c.workflow.cancelAnalysis();
    else c.workflow.dispose();
    expect(c.signal().aborted).toBe(true);
    c.progress();
    c.complete();
    await run;
    expect(c.workflow.getSnapshot()).toMatchObject({ analyzing: false, result: null, job: null });
  });

  it('배정이 바뀌면 파일과 입력·결과를 폐기하고 미리보기 URL도 해제한다', async () => {
    const revoke = vi.fn();
    vi.stubGlobal('URL', { createObjectURL: () => 'blob:clip', revokeObjectURL: revoke });
    const workflow = new VideoWorkflow({ extract: async () => ({ frames: [], keyframes: [], duration: 20 }) });
    workflow.bindRoom('A');
    await workflow.pickFile(new File(['video'], 'room.mp4', { type: 'video/mp4' }));
    workflow.set('name', 'A교실');
    workflow.bindRoom('B');
    expect(workflow.getSnapshot()).toMatchObject({ roomScope: 'B', clip: null, frames: null, name: '', result: null });
    expect(revoke).toHaveBeenCalledWith('blob:clip');
  });
});
