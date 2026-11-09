import { afterEach, describe, expect, it } from 'vitest';
import { createMemoryRouter } from 'react-router-dom';
import { shouldBlockLeave, type EditState } from './unsavedChanges';

describe('이탈 차단 기준', () => {
  it.each([
    [{ dirty: false, busy: false }, false],
    [{ dirty: true, busy: false }, true],
    [{ dirty: false, busy: true }, true],
    [{ dirty: true, busy: true }, true],
  ] as const)('%o 이면 차단 %s', (state, blocked) => {
    expect(shouldBlockLeave(state)).toBe(blocked);
  });
});

/**
 * 화면 훅(UnsavedChangesGuard)과 같은 방식으로 데이터 라우터에 차단 함수를 걸고 흐름을 확인한다.
 * 화면 렌더링 없이 라우터만 쓰므로 확인 창 표시·버튼 연결은 브라우저에서 따로 확인한다.
 */
describe('편집 화면 이탈 흐름 (메모리 라우터)', () => {
  const KEY = 'guard';
  let router: ReturnType<typeof createMemoryRouter>;
  let edit: EditState;

  const setup = (initialEntries = ['/setup/placement'], initialIndex = initialEntries.length - 1) => {
    edit = { dirty: false, busy: false };
    router = createMemoryRouter(
      ['/', '/setup/placement', '/setup/baseline'].map((path) => ({ path, element: null })),
      { initialEntries, initialIndex },
    );
    router.getBlocker(KEY, () => shouldBlockLeave(edit));
  };
  const blocker = () => router.state.blockers.get(KEY);
  const path = () => router.state.location.pathname;
  /** 훅의 정리 규칙: 막힌 상태에서 차단 조건이 사라지면 이동 요청을 취소한다. */
  const releaseIfSettled = () => {
    const b = blocker();
    if (b?.state === 'blocked' && !shouldBlockLeave(edit)) b.reset?.();
  };

  afterEach(() => router.dispose());

  it('변경이 없으면 막지 않고 이동한다', async () => {
    setup();
    await router.navigate('/');
    expect(path()).toBe('/');
    expect(blocker()?.state ?? 'unblocked').toBe('unblocked');
  });

  it('변경이 있으면 막고, 계속 편집하면 제자리에 남는다', async () => {
    setup();
    edit.dirty = true;
    await router.navigate('/');
    expect(blocker()?.state).toBe('blocked');
    expect(path()).toBe('/setup/placement');

    blocker()?.reset?.();
    expect(blocker()?.state).toBe('unblocked');
    expect(path()).toBe('/setup/placement');
  });

  it('변경 취소하고 이동을 고르면 원래 가려던 곳으로 간다', async () => {
    setup();
    edit.dirty = true;
    await router.navigate('/');
    blocker()?.proceed?.();
    // proceed 는 이동을 비동기로 다시 시작한다
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(path()).toBe('/');
  });

  it('브라우저 뒤로 가기(POP)도 막는다', async () => {
    setup(['/', '/setup/placement']);
    edit.dirty = true;
    await router.navigate(-1);
    expect(blocker()?.state).toBe('blocked');
    expect(path()).toBe('/setup/placement');
  });

  it('원래 값으로 되돌리면 남아 있던 이동 요청을 취소하고 이후 이동은 막지 않는다', async () => {
    setup();
    edit.dirty = true;
    await router.navigate('/');
    edit.dirty = false;
    releaseIfSettled();
    expect(blocker()?.state).toBe('unblocked');
    expect(path()).toBe('/setup/placement');

    await router.navigate('/');
    expect(path()).toBe('/');
  });

  it('저장 중 이동은 막고, 저장이 끝나면 요청을 취소한 뒤 저장 흐름의 이동은 통과한다', async () => {
    setup();
    edit = { dirty: true, busy: true };
    await router.navigate('/');
    expect(blocker()?.state).toBe('blocked');

    // 저장 성공: 기준값 갱신(dirty=false)과 busy 해제
    edit = { dirty: false, busy: false };
    releaseIfSettled();
    expect(path()).toBe('/setup/placement');

    await router.navigate('/setup/baseline');
    expect(path()).toBe('/setup/baseline');
  });

  it('저장에 실패하면 미저장 상태로 계속 막는다', async () => {
    setup();
    edit = { dirty: true, busy: true };
    await router.navigate('/');
    edit = { dirty: true, busy: false };
    releaseIfSettled();
    expect(blocker()?.state).toBe('blocked');
    expect(path()).toBe('/setup/placement');
  });
});
