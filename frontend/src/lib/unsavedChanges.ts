/** 편집 화면의 이탈 차단 기준. 화면 쪽 훅(UnsavedChangesGuard)이 이 값으로 라우터 차단을 걸고 푼다. */
export type EditState = { dirty: boolean; busy: boolean };

/**
 * 저장하지 않은 변경이 있거나 저장 중이면 이동을 막는다.
 * 막힌 상태에서 이 값이 false가 되면(저장 완료·원래 값 복원) 훅이 이동 요청을 취소하고, 이동은 화면의 저장 흐름에 맡긴다.
 */
export function shouldBlockLeave({ dirty, busy }: EditState): boolean {
  return dirty || busy;
}
