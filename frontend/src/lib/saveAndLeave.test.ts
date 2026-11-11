import { afterEach, describe, expect, it } from 'vitest';
import { createMemoryRouter } from 'react-router-dom';
import { shouldBlockLeave, type EditState } from './unsavedChanges';

/**
 * 이탈 확인 창의 "저장하고 이동" 흐름 (S15P31B104-194).
 * UnsavedChangesGuard 와 같은 방식으로 데이터 라우터에 차단 함수를 걸고,
 * 저장으로 변경이 없어진 뒤에도 막아 둔 이동을 이어 가는지 확인한다.
 */
describe('저장하고 이동 (메모리 라우터)', () => {
  const KEY = 'guard';
  let router: ReturnType<typeof createMemoryRouter>;
  let edit: EditState;
  const blocker = () => router.state.blockers.get(KEY);
  const path = () => router.state.location.pathname;

  const setup = () => {
    edit = { dirty: false, busy: false };
    router = createMemoryRouter(
      ['/', '/setup/layout'].map((p) => ({ path: p, element: null })),
      { initialEntries: ['/setup/layout'] },
    );
    router.getBlocker(KEY, () => shouldBlockLeave(edit));
  };
  /** 훅의 saveAndLeave 와 같은 순서: 저장 중 표시 → 저장 → 성공이면 이동, 실패면 취소 */
  const saveAndLeave = async (ok: boolean) => {
    edit.busy = true;
    edit = { dirty: !ok, busy: false };
    if (ok) blocker()?.proceed?.();
    else blocker()?.reset?.();
    await new Promise((resolve) => setTimeout(resolve, 0));
  };

  afterEach(() => router.dispose());

  it('저장에 성공하면 원래 가려던 곳으로 간다', async () => {
    setup();
    edit.dirty = true;
    await router.navigate('/');
    expect(blocker()?.state).toBe('blocked');
    await saveAndLeave(true);
    expect(path()).toBe('/');
  });

  it('저장에 실패하면 제자리에 남고 변경도 그대로 막는다', async () => {
    setup();
    edit.dirty = true;
    await router.navigate('/');
    await saveAndLeave(false);
    expect(path()).toBe('/setup/layout');
    expect(blocker()?.state).toBe('unblocked');
    await router.navigate('/');
    expect(blocker()?.state).toBe('blocked');
  });
});
