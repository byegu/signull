/**
 * 재배포 뒤 열어 둔 탭에서 늦게 불러오는 파일(예: 3D 보기 Room3D-<해시>.js)을 못 받는 경우.
 * 배포가 옛 파일을 지우고, nginx 는 없는 파일 대신 index.html 을 돌려줘서 모듈 불러오기가 실패한다.
 * 새로고침하면 새 index.html 이 새 파일 이름을 알려 주므로 한 번 새로고침한다.
 */

const KEY = 'signull:stale-chunk-reload';
/** 이 시간 안에 또 실패하면 새로고침을 반복하지 않고 안내 화면에 맡긴다 (ms) */
const RETRY_GAP_MS = 10_000;

/** 브라우저마다 문구가 다르다: Chrome / Safari / Firefox, Vite CSS 미리 불러오기 */
const PATTERNS = [
  /Failed to fetch dynamically imported module/i,
  /Importing a module script failed/i,
  /error loading dynamically imported module/i,
  /Unable to preload CSS/i,
];

/** 늦게 불러오는 파일을 못 받아서 난 오류인지 */
export function isStaleChunkError(error: unknown): boolean {
  const message = error instanceof Error ? error.message : typeof error === 'string' ? error : '';
  return PATTERNS.some((p) => p.test(message));
}

type Store = Pick<Storage, 'getItem' | 'setItem'>;

/**
 * 한 번만 새로고침한다. 방금(RETRY_GAP_MS 안) 새로고침했는데 또 실패했으면 false — 서버 문제일 수 있어 반복하지 않는다.
 * 저장소를 못 쓰는 환경(사생활 보호 모드 등)에서는 반복을 막을 수 없으므로 새로고침하지 않는다.
 */
export function reloadOnce(now = Date.now(), store: Store | null = safeSession(), reload: () => void = () => window.location.reload()): boolean {
  if (!store) return false;
  try {
    const last = Number(store.getItem(KEY) ?? 0);
    if (now - last < RETRY_GAP_MS) return false;
    store.setItem(KEY, String(now));
  } catch {
    return false;
  }
  reload();
  return true;
}

function safeSession(): Store | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}
