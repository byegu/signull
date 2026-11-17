import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { USE_MOCK, type User } from '../api';
import type { AlertLevel } from '../components/ui';
import { SERVICE_API, hasServiceToken, serviceToken } from '../api/service';
import { OPEN_RELAYS, actionToast } from '../lib/relayNotices';
import { InMemorySignalSource, ProctorAlertCenter, ServerEventParser, SseSignalSource, alertText, isNewOrEscalated, type SignalAlert } from '../lib/signalAlerts';
import { useToast } from './toastContext';

/**
 * 목업 감독관이 신호를 받는 길. 서버 계정 감독관은 아래 ProctorAlertListener 에서 서버 사건 스트림(SSE)을 쓴다.
 * 개발·목업에서는 브라우저 콘솔에서 window.signullSignal({...SignalInput}) 으로 알림을 띄워 볼 수 있다.
 */
export const proctorSignalSource = new InMemorySignalSource();
export const EVENT_STREAM_URL = '/api/v1/events/stream';
/** 사건 메시지를 받을 때마다 window 에 보내는 이벤트. 사건 목록 화면이 듣고 바로 다시 읽는다 */
export const EVENT_RECEIVED = 'signull:event-received';

declare global {
  interface Window {
    signullSignal?: (raw: unknown) => void;
  }
}
if (typeof window !== 'undefined' && (import.meta.env.DEV || USE_MOCK)) window.signullSignal = (raw) => proctorSignalSource.emit(raw);

let audio: AudioContext | null = null;

const SOUND_KEY = 'signull.alertSound';
/** 알림음 켜짐 여부. 이 브라우저에만 저장하고 기본은 켜짐 (저장소를 못 쓰면 이번 접속 동안만 기억) */
let soundOn = (() => {
  try {
    return localStorage.getItem(SOUND_KEY) !== 'off';
  } catch {
    return true;
  }
})();

/** 감독관 사이드바의 알림음 켜기/끄기. 켤 때 한 번 울려 소리를 확인시키고 브라우저 소리 차단도 풀어 둔다 */
export function AlertSoundToggle() {
  const [on, setOn] = useState(soundOn);
  // 스피커 아이콘 + "알림음" + 켜고 끄는 스위치. 켜짐/꺼짐은 스위치 모양과 aria-checked 로 알린다 (S15P31B104-112)
  return (
    <button
      type="button"
      className="side-sound"
      role="switch"
      aria-checked={on}
      onClick={() => {
        soundOn = !on;
        try {
          localStorage.setItem(SOUND_KEY, soundOn ? 'on' : 'off');
        } catch {
          // 저장 못 해도 이번 접속 동안은 적용된다
        }
        setOn(soundOn);
        if (soundOn) playAlertSound('info');
      }}
    >
      <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d="M2.5 6h2.2L8 3.2v9.6L4.7 10H2.5z" />
        {on ? <path d="M10.6 5.6a3.4 3.4 0 0 1 0 4.8M12.5 3.8a6 6 0 0 1 0 8.4" /> : <path d="M10.8 6.2l3.4 3.6M14.2 6.2l-3.4 3.6" />}
      </svg>
      <span className="side-sound-label">알림음</span>
      <span className="side-switch" aria-hidden />
    </button>
  );
}

/**
 * 알림음. 소리 파일 없이 Web Audio 로 짧게 울린다 (참고 1번 · 의심 2번 · 높음 3번 높은 음).
 * 브라우저는 사용자가 화면을 한 번도 누르지 않은 탭의 소리를 막는다. 로그인 클릭이 있어 보통 울리지만,
 * 새로고침 직후 아무것도 누르지 않았다면 첫 클릭 전까지 소리가 나지 않을 수 있다.
 */
export function playAlertSound(level: AlertLevel) {
  if (!soundOn) return;
  try {
    audio ??= new AudioContext();
    void audio.resume();
    const beeps = level === 'high' ? 3 : level === 'suspect' ? 2 : 1;
    for (let i = 0; i < beeps; i++) {
      const at = audio.currentTime + i * 0.25;
      const osc = audio.createOscillator();
      const gain = audio.createGain();
      osc.frequency.value = level === 'high' ? 1046 : 880;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.3, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.18);
      osc.connect(gain).connect(audio.destination);
      osc.start(at);
      osc.stop(at + 0.2);
    }
  } catch {
    // 소리를 못 내도 화면 알림은 그대로 뜬다
  }
}

/** 감독관·본부(서버 계정)로 로그인해 있는 동안 신호를 받아 오른쪽 위 알림으로 띄운다. 화면에는 아무것도 그리지 않는다 */
/** 알림을 누르면 갈 실시간 탐지 화면. 감독관은 그 배정 고사실, 본부는 그 사건(다른 시험이면 그 시험으로 바꾼다) */
export function alertLink(alert: SignalAlert, role: User['role']) {
  if (role === 'proctor') return `/live?${new URLSearchParams({ room: alert.roomId })}`;
  const q = new URLSearchParams({ room: alert.roomId, incident: alert.alertId });
  if (alert.examId) q.set('exam', alert.examId);
  return `/hq/live?${q}`;
}

export function ProctorAlertListener({ user }: { user: User }) {
  const toast = useToast();
  // navigate 는 화면을 옮길 때마다 바뀔 수 있다. 효과 의존성에 두면 스트림을 끊고 다시 붙으므로 ref 로 최신 값만 쓴다
  const nav = useNavigate();
  const navigate = useRef(nav);
  navigate.current = nav;
  const role = user.role;
  // 배정 고사실은 로그인 응답에 있다. 목업 감독관은 배정 정보가 없어 모든 고사실을 받는다.
  // 본부·기관 계정은 roomIds 가 비어 있고 서버가 이미 범위대로 보내므로 거르지 않는다
  const rooms = user.role === 'proctor' ? user.roomIds?.join(',') ?? null : null;
  useEffect(() => {
    const roomIds = rooms === null ? null : rooms.split(',').filter(Boolean);
    // 서버 계정으로 로그인했으면 서버 사건 스트림, 아니면 목업용 콘솔 입력을 받는다
    const center = SERVICE_API && hasServiceToken()
      ? new ProctorAlertCenter(new SseSignalSource(EVENT_STREAM_URL, serviceToken), new ServerEventParser(), roomIds)
      : new ProctorAlertCenter(proctorSignalSource, undefined, roomIds);
    const stopActions = center.onAction((notice) => {
      window.dispatchEvent(new Event(EVENT_RECEIVED));
      const text = actionToast(notice, role);
      if (!text) return;
      const link = role === 'proctor' ? null : `/hq/live?${new URLSearchParams({ room: notice.roomId, incident: notice.eventId, ...(notice.examId ? { exam: notice.examId } : {}) })}`;
      toast.show({ title: text.title, description: text.description, level: text.level, durationMs: role === 'proctor' ? 20000 : undefined,
        onClick: () => (link ? navigate.current(link) : window.dispatchEvent(new Event(OPEN_RELAYS))) });
      if (text.sound) playAlertSound(text.level === 'ok' ? 'info' : text.level);
    });
    const unsubscribe = center.subscribe((alert, previous) => {
      window.dispatchEvent(new Event(EVENT_RECEIVED));
      if (!isNewOrEscalated(alert, previous)) return;
      // 높음은 감독관이 놓치지 않게 더 오래 둔다 (누르면 바로 닫힌다)
      toast.show({ ...alertText(alert), level: alert.level, durationMs: alert.level === 'high' ? 20000 : undefined, onClick: () => navigate.current(alertLink(alert, role)) });
      playAlertSound(alert.level);
    });
    center.start();
    return () => {
      center.stop();
      unsubscribe();
      stopActions();
    };
  }, [rooms, toast, role]);
  return null;
}
