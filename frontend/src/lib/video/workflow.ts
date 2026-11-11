import { analyzeRoomVideo, type VideoJob, type VideoLayoutRequest, type VideoLayoutResult } from '../../api/layout';
import { ApiError } from '../../api/types';
import { errorMessage } from '../useAsync';
import { extractFrames, MAX_SECONDS, type VideoFrames } from './frames';

export const MAX_VIDEO_MB = 1024;
const initial = () => ({
  roomScope: null as string | null,
  clip: null as { file: File; url: string } | null,
  frames: null as VideoFrames | null,
  extracting: null as { done: number; total: number } | null,
  thumbs: [] as string[],
  room: { w: '', d: '', h: '' },
  desk: { w: '', d: '', h: '' },
  grid: { rows: '', cols: '', pairs: false },
  name: '',
  job: null as VideoJob | null,
  analyzing: false,
  saving: false,
  error: null as string | null,
  result: null as VideoLayoutResult | null,
  stale: false,
  /** 결과를 만들 때 쓴 입력값(좌석·교실·책상) 요약. 지금 입력과 다를 때만 "다시 분석" 안내를 띄운다 (S15P31B104-112) */
  analyzedInputs: null as string | null,
});
export type VideoWorkflowState = ReturnType<typeof initial>;

/** 로그인된 앱이 소유하는 영상 작업. 화면 구독 해제는 취소와 다르다. 파일·결과는 메모리에만 둔다. */
export class VideoWorkflow {
  private state = initial();
  private listeners = new Set<() => void>();
  private extractor: AbortController | null = null;
  private aborter: AbortController | null = null;
  private saver: AbortController | null = null;
  private urls = new Set<string>();
  private readonly analyzeVideo: typeof analyzeRoomVideo;
  private readonly extract: typeof extractFrames;

  constructor(deps: { analyze?: typeof analyzeRoomVideo; extract?: typeof extractFrames } = {}) {
    this.analyzeVideo = deps.analyze ?? analyzeRoomVideo;
    this.extract = deps.extract ?? extractFrames;
  }

  getSnapshot = () => this.state;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  private update(patch: Partial<VideoWorkflowState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((listener) => listener());
  }
  set<K extends keyof VideoWorkflowState>(key: K, value: VideoWorkflowState[K] | ((previous: VideoWorkflowState[K]) => VideoWorkflowState[K])) {
    this.update({ [key]: typeof value === 'function' ? value(this.state[key]) : value });
  }
  bindRoom(scope: string) {
    if (scope === this.state.roomScope) return;
    this.dispose();
    this.update({ roomScope: scope });
  }
  handleScopeFailure(error: unknown) {
    // 통신 장애는 배정 해제의 근거가 아니다. 화면만 가리고 재조회할 수 있게 작업을 보존한다.
    if (error instanceof ApiError && [401, 403, 404].includes(error.status)) this.dispose();
    return errorMessage(error);
  }
  private releaseUrls() {
    this.urls.forEach((url) => URL.revokeObjectURL(url));
    this.urls.clear();
  }
  private objectUrl(blob: Blob) {
    const url = URL.createObjectURL(blob);
    this.urls.add(url);
    return url;
  }
  dispose = () => {
    this.extractor?.abort();
    this.aborter?.abort();
    this.saver?.abort();
    this.saver = null;
    this.extractor = this.aborter = null;
    this.releaseUrls();
    this.update(initial());
  };
  removeClip = () => {
    const { roomScope, room, desk, grid, name } = this.state;
    this.dispose();
    this.update({ roomScope, room, desk, grid, name });
  };
  cancelAnalysis = () => {
    this.aborter?.abort();
    this.aborter = null;
    this.update({ analyzing: false, job: null });
  };
  /** 저장은 작업 신호로 구분해 방 A→B→A 또는 새 로그인 뒤의 늦은 응답도 적용하지 않는다. */
  save = async (persist: (signal: AbortSignal) => Promise<void>): Promise<boolean> => {
    if (this.state.saving || !this.state.result || !this.state.roomScope) return false;
    const ctl = new AbortController();
    this.saver = ctl;
    this.update({ saving: true, error: null });
    try {
      await persist(ctl.signal);
      if (ctl.signal.aborted || this.saver !== ctl) return false;
      this.saver = null;
      this.removeClip();
      return true;
    } catch (err) {
      if (!ctl.signal.aborted && this.saver === ctl) this.update({ error: errorMessage(err) });
      return false;
    } finally {
      if (this.saver === ctl) {
        this.saver = null;
        this.update({ saving: false });
      }
    }
  };
  pickFile = async (file: File | undefined) => {
    if (!file || !this.state.roomScope || this.state.analyzing || this.state.saving) return;
    this.update({ error: null });
    if (!file.type.startsWith('video/')) {
      this.update({ error: '영상 파일(MP4·MOV)만 올릴 수 있어요.' });
      return;
    }
    if (file.size > MAX_VIDEO_MB * 1024 * 1024) {
      this.update({ error: `${MAX_VIDEO_MB / 1024}GB 이하 영상만 올릴 수 있어요. ${MAX_SECONDS / 60}분 안으로 찍어 주세요.` });
      return;
    }
    this.removeClip();
    const ctl = new AbortController();
    this.extractor = ctl;
    this.update({ clip: { file, url: this.objectUrl(file) }, extracting: { done: 0, total: 0 } });
    try {
      const frames = await this.extract(file, {
        signal: ctl.signal,
        onProgress: (done, total) => { if (!ctl.signal.aborted) this.update({ extracting: { done, total } }); },
      });
      if (ctl.signal.aborted) return;
      const step = Math.max(1, Math.floor(frames.keyframes.length / 6));
      const thumbs = frames.keyframes.filter((_, i) => i % step === 0).slice(0, 6).map((k) => this.objectUrl(frames.frames[k]));
      this.update({ frames, thumbs });
    } catch (err) {
      if (!ctl.signal.aborted) this.update({ error: errorMessage(err) });
    } finally {
      if (!ctl.signal.aborted) {
        this.extractor = null;
        this.update({ extracting: null });
      }
    }
  };
  analyze = async (request: VideoLayoutRequest) => {
    if (this.state.analyzing || this.state.saving || this.state.extracting || !this.state.roomScope) return;
    const ctl = new AbortController();
    this.aborter = ctl;
    this.update({ analyzing: true, error: null, result: null, job: null });
    try {
      const result = await this.analyzeVideo(request, {
        signal: ctl.signal,
        onProgress: (job) => { if (!ctl.signal.aborted) this.update({ job }); },
      });
      if (ctl.signal.aborted) return;
      if (!result.twin.seats.length) throw new Error('책상을 찾지 못했어요. 책상이 화면에 크게 들어오게 다시 찍어 주세요.');
      this.update({ result, stale: false });
    } catch (err) {
      if (!ctl.signal.aborted) this.update({ error: errorMessage(err) });
    } finally {
      if (!ctl.signal.aborted) {
        this.aborter = null;
        this.update({ analyzing: false });
      }
    }
  };
}
