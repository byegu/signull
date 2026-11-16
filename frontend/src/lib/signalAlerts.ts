import type { AlertLevel } from '../components/ui';

/**
 * 탐지 신호 → 감독관 알림 (S15P31B104-32).
 * 신호가 어디서 어떤 모양으로 오는지(WebSocket·폴링·MQTT 중계, BE DTO)는 아직 정해지지 않았다.
 * 그래서 "받는 길"(SignalSource)과 "읽는 법"(SignalParser)을 갈아 끼울 수 있게 나누고,
 * 중복·고사실 필터·등급 상승 판단은 ProctorAlertCenter 한 곳에서만 한다.
 */

/** 기본 파서가 받는 신호 한 건. 실제 형식이 정해지면 그 형식용 SignalParser 를 새로 만들어 끼운다 */
export interface SignalInput {
  /** 같은 사건이면 같은 값 (BE eventId 예정) */
  alertId: string;
  /** 같은 사건의 갱신 순서. 클수록 최신. 같거나 낮으면 중복으로 버린다 */
  version: number;
  /** 고사실 ID (BE exam_room_id 문자열). 감독관 배정 고사실이 아니면 버린다 */
  roomId: string;
  level: AlertLevel;
  /** ISO 8601 (예: 2026-11-10T01:55:10Z) */
  detectedAt: string;
  /** 가장 유력한 좌석 (위치를 못 냈으면 생략/null) */
  seatLabel?: string | null;
  /** 후보 좌석과 가능성(0~100). 높은 순 */
  candidates?: SignalCandidate[];
  /** 감독관에게 그대로 보여 줄 문구. 없으면 좌석으로 만든다 */
  message?: string | null;
  /** 이미 종결된 사건이면 true. 처음 받아도 알림을 띄우지 않는다 */
  closed?: boolean;
  /** 고사실 이름·시험 ID. 서버 사건에만 있다 (알림 문구, 누르면 갈 화면) */
  roomName?: string | null;
  examId?: string | null;
}

export interface SignalCandidate {
  seatLabel: string;
  /** 0~100. 서버 사건은 상대 점수×100 이라 확률이 아니다 */
  pct: number;
}

/** 검증을 통과한 신호. 화면은 이것만 다룬다 */
export interface SignalAlert {
  alertId: string;
  version: number;
  roomId: string;
  level: AlertLevel;
  detectedAt: string;
  seatLabel: string | null;
  candidates: SignalCandidate[];
  message: string | null;
  closed: boolean;
  roomName?: string | null;
  examId?: string | null;
}

/** 신호를 받는 길. connect 가 돌려준 함수를 부르면 끊는다 */
export interface SignalSource {
  connect(onRaw: (raw: unknown) => void): () => void;
}

/** 받은 원본을 SignalAlert 로 읽는다. 읽을 수 없으면 null (알림을 띄우지 않는다) */
export interface SignalParser {
  parse(raw: unknown): SignalAlert | null;
}

/** 알림을 받는 쪽. previous 가 있으면 이미 받은 사건의 갱신이다 */
export type SignalAlertListener = (alert: SignalAlert, previous: SignalAlert | null) => void;

const LEVELS: readonly AlertLevel[] = ['info', 'suspect', 'high'];
const text = (v: unknown) => (typeof v === 'string' && v.trim() ? v : null);

/** SignalInput 형식을 읽는 기본 파서 */
export class DefaultSignalParser implements SignalParser {
  parse(raw: unknown): SignalAlert | null {
    if (!raw || typeof raw !== 'object') return null;
    const r = raw as Record<string, unknown>;
    const alertId = text(r.alertId), roomId = text(r.roomId), detectedAt = text(r.detectedAt);
    if (!alertId || !roomId || !detectedAt || Number.isNaN(Date.parse(detectedAt))) return null;
    if (typeof r.version !== 'number' || !Number.isFinite(r.version)) return null;
    if (!LEVELS.includes(r.level as AlertLevel)) return null;
    const candidates = Array.isArray(r.candidates)
      ? r.candidates.flatMap((c) => (text(c?.seatLabel) && typeof c?.pct === 'number' ? [{ seatLabel: c.seatLabel as string, pct: c.pct as number }] : []))
      : [];
    return { alertId, version: r.version, roomId, level: r.level as AlertLevel, detectedAt, seatLabel: text(r.seatLabel), candidates, message: text(r.message), closed: r.closed === true,
      roomName: text(r.roomName), examId: text(r.examId) };
  }
}

const SEVERITY: Record<string, AlertLevel> = { INFO: 'info', SUSPICIOUS: 'suspect', HIGH: 'high' };

/** 서버 사건 스트림 메시지({ type, event: {...} })를 읽는다. 형식은 docs/event-stream-sse.md */
export class ServerEventParser implements SignalParser {
  private readonly base = new DefaultSignalParser();
  parse(raw: unknown): SignalAlert | null {
    const e = raw && typeof raw === 'object' ? (raw as { event?: unknown }).event : null;
    if (!e || typeof e !== 'object') return null;
    const r = e as Record<string, unknown>;
    // 사건 버전은 십진 문자열. 한 사건의 버전은 조치 수만큼만 올라 2^53 을 넘지 않는다고 보고 숫자로 비교한다
    const version = typeof r.eventVersion === 'string' && /^\d+$/.test(r.eventVersion) ? Number(r.eventVersion) : NaN;
    if (!Number.isSafeInteger(version)) return null;
    const seats: Record<string, unknown>[] = Array.isArray(r.seatCandidates) ? r.seatCandidates.filter((c) => c && typeof c === 'object') : [];
    return this.base.parse({
      alertId: r.eventId,
      version,
      roomId: r.roomId,
      level: SEVERITY[r.severity as string],
      detectedAt: r.lastObservedAt,
      seatLabel: seats[0]?.seatLabel,
      candidates: seats.map((c) => ({ seatLabel: c.seatLabel, pct: typeof c.score === 'number' ? Math.round(c.score * 100) : null })),
      message: r.message,
      closed: r.status === 'CLOSED',
      roomName: r.roomName,
      examId: r.examId,
    });
  }
}

/** 사건에 조치가 기록됐다는 서버 메시지(ACTION_RECORDED). 본부 전달·감독관 확인·현장 결과를 화면이 바로 알게 한다 */
export interface ActionNotice {
  eventId: string;
  roomId: string;
  roomName: string | null;
  examId: string | null;
  actionType: string;
  result: string | null;
  note: string | null;
  actedAt: string | null;
  actorRole: string | null;
  actorName: string | null;
}

const str = (value: unknown) => (typeof value === 'string' && value ? value : null);

/** ACTION_RECORDED 메시지를 읽는다. 다른 메시지거나 형식이 틀리면 null. 형식은 docs/event-stream-sse.md */
export function parseActionNotice(raw: unknown): ActionNotice | null {
  if (!raw || typeof raw !== 'object' || (raw as { type?: unknown }).type !== 'ACTION_RECORDED') return null;
  const { event, action } = raw as { event?: Record<string, unknown>; action?: Record<string, unknown> };
  if (!event || typeof event !== 'object' || !action || typeof action !== 'object') return null;
  const eventId = str(event.eventId), roomId = str(event.roomId), actionType = str(action.actionType);
  if (!eventId || !roomId || !actionType) return null;
  const actor = action.actor && typeof action.actor === 'object' ? action.actor as Record<string, unknown> : {};
  return {
    eventId, roomId, actionType, roomName: str(event.roomName), examId: str(event.examId),
    result: str(action.result), note: str(action.note), actedAt: str(action.actedAt), actorRole: str(actor.role), actorName: str(actor.name),
  };
}

/** text/event-stream 조각을 이어 붙인 문자열에서 완성된 이벤트의 data 만 꺼낸다. 덜 온 끝부분은 rest 로 돌려준다 */
export function readSseFrames(buffer: string): { data: string[]; rest: string } {
  const frames = buffer.replace(/\r\n/g, '\n').split('\n\n');
  const rest = frames.pop() ?? '';
  const data = frames.flatMap((frame) => {
    // ': ping' 같은 주석·event·id·retry 줄은 쓰지 않는다 (메시지 type 은 data 안에 있다)
    const lines = frame.split('\n').filter((line) => line.startsWith('data:')).map((line) => line.slice(5).replace(/^ /, ''));
    return lines.length ? [lines.join('\n')] : [];
  });
  return { data, rest };
}

/**
 * 서버 사건 스트림(SSE)을 fetch 로 읽는 길. EventSource 는 Authorization 헤더를 못 붙이고 토큰을 URL 에 넣지 않기로 해서 직접 읽는다.
 * 끊기면 다시 연결하고, 4xx(로그인 만료·권한 없음·스트림 없음)는 다시 붙어도 같아서 멈춘다.
 * ponytail: 재연결 때 놓친 사건을 다시 읽지 않는다 — 사건 목록 API(EVENT-01)가 열리면 재연결 직후 목록으로 맞춘다
 */
export class SseSignalSource implements SignalSource {
  constructor(
    private readonly url: string,
    private readonly token: () => string | null,
    private readonly retryMs = 3_000,
    /** 서버가 20초마다 ': ping' 을 보낸다. 이만큼 아무것도 안 오면 끊긴 것으로 보고 다시 연결한다 */
    private readonly idleMs = 60_000,
  ) {}

  connect(onRaw: (raw: unknown) => void) {
    const stop = new AbortController();
    void (async () => {
      let delay = this.retryMs;
      while (!stop.signal.aborted) {
        const conn = new AbortController();
        const abort = () => conn.abort();
        stop.signal.addEventListener('abort', abort);
        let idle = setTimeout(abort, this.idleMs);
        try {
          const token = this.token();
          const res = await fetch(this.url, { headers: { Accept: 'text/event-stream', ...(token ? { Authorization: `Bearer ${token}` } : {}) }, signal: conn.signal, cache: 'no-store' });
          if (res.status >= 400 && res.status < 500 && res.status !== 408 && res.status !== 429) {
            console.warn(`[signal] 사건 스트림 ${res.status}: 다시 연결하지 않습니다`);
            return;
          }
          if (!res.ok || !res.body) throw new Error(`사건 스트림 ${res.status}`);
          delay = this.retryMs;
          const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
          let buffer = '';
          for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            clearTimeout(idle);
            idle = setTimeout(abort, this.idleMs);
            const { data, rest } = readSseFrames(buffer + value);
            buffer = rest;
            for (const d of data) {
              let raw: unknown = d;
              try {
                raw = JSON.parse(d);
              } catch {
                // JSON 이 아니면 그대로 넘겨 파서가 경고를 남기게 한다
              }
              onRaw(raw);
            }
          }
        } catch {
          // 끊김·네트워크 오류·서버 5xx 는 아래에서 다시 연결한다
        } finally {
          clearTimeout(idle);
          stop.signal.removeEventListener('abort', abort);
        }
        if (stop.signal.aborted) return;
        await new Promise((resolve) => setTimeout(resolve, delay));
        // 서버가 계속 실패하면 요청을 몰아 보내지 않게 1분까지 늘린다
        delay = Math.min(delay * 2, 60_000);
      }
    })();
    return () => stop.abort();
  }
}

/** 코드에서 직접 신호를 밀어 넣는 길. 목업·개발 확인·테스트용이고 실제 길이 정해지면 그 SignalSource 로 바꾼다 */
export class InMemorySignalSource implements SignalSource {
  private readonly receivers = new Set<(raw: unknown) => void>();
  connect(onRaw: (raw: unknown) => void) {
    this.receivers.add(onRaw);
    return () => void this.receivers.delete(onRaw);
  }
  emit(raw: unknown) {
    this.receivers.forEach((receive) => receive(raw));
  }
}

/**
 * 감독관 알림 센터. Source 에서 받은 원본을 Parser 로 읽고, 배정 고사실·중복을 걸러 구독자에게 넘긴다.
 * 중복 기준: 같은 alertId 의 version 이 이미 받은 것보다 같거나 낮으면 버린다 (재전송·순서 뒤바뀜).
 * ponytail: 받은 사건 기록은 메모리에만 둔다. 새로고침하면 진행 중 사건이 다시 알림으로 뜬다 — 사건 목록 API(26)가 생기면 그걸로 채운다
 */
export class ProctorAlertCenter {
  private readonly latest = new Map<string, SignalAlert>();
  private readonly listeners = new Set<SignalAlertListener>();
  private readonly actionListeners = new Set<(notice: ActionNotice) => void>();
  private disconnect: (() => void) | null = null;

  /** roomIds 가 null 이면 모든 고사실 (목업 감독관은 배정 정보가 없다) */
  constructor(
    private readonly source: SignalSource,
    private readonly parser: SignalParser = new DefaultSignalParser(),
    private readonly roomIds: readonly string[] | null = null,
  ) {}

  start() {
    this.disconnect ??= this.source.connect((raw) => this.receive(raw));
  }

  stop() {
    this.disconnect?.();
    this.disconnect = null;
  }

  subscribe(listener: SignalAlertListener) {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  }

  /** 조치 기록(ACTION_RECORDED)을 받는다. 신호 알림과 따로 다룬다 */
  onAction(listener: (notice: ActionNotice) => void) {
    this.actionListeners.add(listener);
    return () => void this.actionListeners.delete(listener);
  }

  /** 원본 한 건을 처리한다. 알림으로 넘겼으면 그 알림, 걸렀으면 null. 조치 기록은 onAction 구독자에게만 넘기고 null */
  receive(raw: unknown): SignalAlert | null {
    const notice = parseActionNotice(raw);
    if (notice) {
      // 조치 기록은 같은 사건의 새 신호가 아니다. 신호 알림으로 다시 띄우지 않는다
      if (!this.roomIds || this.roomIds.includes(notice.roomId)) this.actionListeners.forEach((listener) => listener(notice));
      return null;
    }
    const alert = this.parser.parse(raw);
    if (!alert) {
      // 형식이 안 맞으면 알림이 안 뜨는 것으로만 보이므로 원인을 콘솔에 남긴다
      console.warn('[signal] 읽을 수 없는 신호라 알림을 띄우지 않았습니다', raw);
      return null;
    }
    if (this.roomIds && !this.roomIds.includes(alert.roomId)) return null;
    const previous = this.latest.get(alert.alertId) ?? null;
    if (previous && alert.version <= previous.version) return null;
    this.latest.set(alert.alertId, alert);
    this.listeners.forEach((listener) => listener(alert, previous));
    return alert;
  }
}

/** 갱신 알림도 띄울지: 종결되지 않았고, 처음 받은 사건이거나 등급이 올라갔을 때만 */
export function isNewOrEscalated(alert: SignalAlert, previous: SignalAlert | null) {
  if (alert.closed) return false;
  return !previous || LEVELS.indexOf(alert.level) > LEVELS.indexOf(previous.level);
}

/** 감독관 알림 문구 */
export function alertText(alert: SignalAlert) {
  const title = alert.level === 'high' ? '높은 등급 무선 신호' : alert.level === 'suspect' ? '의심 무선 신호' : '무선 신호 참고';
  const seats = alert.candidates.length ? alert.candidates.map((c) => c.seatLabel).join('·') : alert.seatLabel;
  const what = alert.message ?? (seats ? `${seats}번 좌석 주변을 확인해 주세요` : '고사실 안을 확인해 주세요');
  // 본부는 여러 고사실 알림을 받으므로 어느 고사실인지 앞에 붙인다
  return { title, description: alert.roomName ? `${alert.roomName} · ${what}` : what };
}
