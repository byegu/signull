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
}

export interface SignalCandidate {
  seatLabel: string;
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
    return { alertId, version: r.version, roomId, level: r.level as AlertLevel, detectedAt, seatLabel: text(r.seatLabel), candidates, message: text(r.message) };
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

  /** 원본 한 건을 처리한다. 알림으로 넘겼으면 그 알림, 걸렀으면 null */
  receive(raw: unknown): SignalAlert | null {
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

/** 갱신 알림도 띄울지: 처음 받은 사건이거나 등급이 올라갔을 때만 */
export function isNewOrEscalated(alert: SignalAlert, previous: SignalAlert | null) {
  return !previous || LEVELS.indexOf(alert.level) > LEVELS.indexOf(previous.level);
}

/** 감독관 알림 문구 */
export function alertText(alert: SignalAlert) {
  const title = alert.level === 'high' ? '높은 등급 무선 신호' : alert.level === 'suspect' ? '의심 무선 신호' : '무선 신호 참고';
  const seats = alert.candidates.length ? alert.candidates.map((c) => c.seatLabel).join('·') : alert.seatLabel;
  return { title, description: alert.message ?? (seats ? `${seats}번 좌석 주변을 확인해 주세요` : '고사실 안을 확인해 주세요') };
}
