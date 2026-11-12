import { describe, expect, it } from 'vitest';
import type { SetupStep, SetupStepKey, StepState } from '../api';
import { afterLayoutSave, preparationCard, registrationCard, setupProgress } from './setupProgress';

const steps = (states: Partial<Record<SetupStepKey, StepState>>): SetupStep[] =>
  (['room', 'layout', 'placement', 'sensors', 'baseline'] as const).map((key) => ({ key, state: states[key] ?? 'todo', summary: '' }));

describe('고사실 등록·시험 준비 진행', () => {
  it('영상만 등록하고 배치를 저장하지 않았으면 등록 미완료이고 02 배치가 다음 단계다', () => {
    const p = setupProgress(steps({ room: 'done' }));
    expect(p.registered).toBe(false);
    expect(p.registrationDone).toBe(1);
    expect(p.nextRegistration?.key).toBe('layout');
  });

  it('배치까지 저장하면 센서를 안 했어도 등록 완료이고, 시험 준비는 0 / 2 에 03 부터 이어진다 (05 기준선은 숨김)', () => {
    const p = setupProgress(steps({ room: 'done', layout: 'done' }));
    expect(p.registered).toBe(true);
    expect(p.nextRegistration).toBeNull();
    expect([p.preparationDone, p.preparationTotal]).toEqual([0, 2]);
    expect(p.preparationStarted).toBe(false);
    expect(p.nextPreparation?.key).toBe('placement');
  });

  it('센서 미연결 경고(warn)는 등록 완료를 가리지 않고, 시험 준비의 다음 단계로 남는다', () => {
    const p = setupProgress(steps({ room: 'done', layout: 'done', placement: 'done', sensors: 'warn' }));
    expect(p.registered).toBe(true);
    expect(p.nextPreparation?.key).toBe('sensors');
  });

  it('앞 단계가 끝난 만큼 다음 준비 단계로 넘어가고, 다 끝나면 이어갈 단계가 없다', () => {
    // 03 센서·구역 지정 → 04 센서 연결 (S15P31B104-199). 05 기준선은 서버 연동 전이라 숨김 (S15P31B104-200)
    const mid = setupProgress(steps({ room: 'done', layout: 'done', placement: 'done' }));
    expect(mid.preparationStarted).toBe(true);
    expect(mid.nextPreparation?.key).toBe('sensors');
    // 기준선을 안 했어도 03·04 를 마치면 준비가 끝난다
    const all = setupProgress(steps({ room: 'done', layout: 'done', sensors: 'done', placement: 'done' }));
    expect(all.preparationDone).toBe(2);
    expect(all.nextPreparation).toBeNull();
  });

  it('다시 모델링해 배치 확인이 풀리면 준비 단계 상태와 상관없이 등록 미완료로 돌아간다', () => {
    const p = setupProgress(steps({ room: 'done', sensors: 'done', baseline: 'done' }));
    expect(p.registered).toBe(false);
    expect(p.nextRegistration?.key).toBe('layout');
  });

  it('단계 정보가 빠져 있으면 등록 완료로 보지 않는다', () => {
    expect(setupProgress([]).registered).toBe(false);
  });
});

const REGISTERED = { room: 'done', layout: 'done' } as const;

describe('홈 고사실 등록 카드', () => {
  it('첫 진입은 영상 등록만 안내하고 다시 등록 링크는 두지 않는다', () => {
    const c = registrationCard(steps({}));
    expect(c.primary).toEqual({ label: '영상 등록하기', path: '/setup/room' });
    expect(c.secondary).toBeNull();
    expect(c.tone).toBeNull();
  });

  it('영상만 등록했으면 배치 확인으로 보내고, 영상 다시 등록은 보조로 둔다', () => {
    const c = registrationCard(steps({ room: 'done' }));
    expect(c.primary?.path).toBe('/setup/layout');
    expect(c.secondary).toEqual({ label: '영상 다시 등록', path: '/setup/room' });
  });

  it('등록을 마치면 센서 경고가 있어도 등록 완료로 배치 확인·편집을 제공한다', () => {
    const c = registrationCard(steps({ ...REGISTERED, sensors: 'warn' }));
    expect(c.tone).toBe('done');
    expect(c.title).toBe('고사실 등록을 마쳤어요');
    expect(c.primary).toEqual({ label: '배치 확인·편집', path: '/setup/layout' });
    expect(c.secondary?.path).toBe('/setup/room');
  });
});

describe('홈 시험 준비 카드 (분기 우선순위)', () => {
  it('등록 전에는 등록 버튼을 겹쳐 두지 않고 안내만 하며, 센서 경고도 강조하지 않는다', () => {
    for (const s of [steps({}), steps({ room: 'done', sensors: 'warn' })]) {
      const c = preparationCard(s, ['S2']);
      expect(c.primary).toBeNull();
      expect(c.secondary).toBeNull();
      expect(c.tone).toBeNull();
      expect(c.title).toBe('고사실 등록 후 진행해요');
    }
  });

  it('등록 직후(준비 시작 전)에는 시험 준비 시작하기로 03 센서·구역 지정에 들어간다', () => {
    const c = preparationCard(steps(REGISTERED));
    expect(c.primary).toEqual({ label: '시험 준비 시작하기', path: '/setup/placement' });
    expect(c.tone).toBeNull();
  });

  it('센서 경고는 등록 뒤 시작 전이어도 시험 준비 카드에서 이름과 함께 먼저 보인다', () => {
    const c = preparationCard(steps({ ...REGISTERED, sensors: 'warn' }), ['S2', 'S3']);
    expect(c.tone).toBe('warn');
    expect(c.title).toBe('센서 S2·S3가 응답하지 않아요');
    expect(c.primary).toEqual({ label: '센서 상태 확인', path: '/setup/sensors' });
  });

  it('경고 센서 이름이 없으면 단계 안내 문구로 대신한다', () => {
    const c = preparationCard(steps({ ...REGISTERED, sensors: 'warn' }));
    expect(c.title).toBe('센서를 연결해 주세요');
  });

  it('경고가 기준선만 남은 상태보다 먼저다', () => {
    const c = preparationCard(steps({ ...REGISTERED, sensors: 'warn', placement: 'done' }), ['S2']);
    expect(c.tone).toBe('warn');
  });

  it('진행 중이면 첫 미완료 단계로 시험 준비 계속하기', () => {
    const c = preparationCard(steps({ ...REGISTERED, sensors: 'done' }));
    expect(c.primary).toEqual({ label: '시험 준비 계속하기', path: '/setup/placement' });
    expect(c.title).toBe('센서와 구역 위치를 지정해 주세요');
  });

  it('03·04 를 마치면 기준선을 안 했어도 준비 완료로 안내하고, 기준선으로 보내지 않는다 (05 숨김)', () => {
    const c = preparationCard(steps({ ...REGISTERED, sensors: 'done', placement: 'done' }));
    expect(c.title).toBe('시험 전 준비를 마쳤어요');
    expect(c.tone).toBe('done');
    expect(c.primary?.path).not.toBe('/setup/baseline');
  });

  it('준비를 모두 마치면 센서 연결 상태 보기와 탐지 시험 경로를 준다', () => {
    const c = preparationCard(steps({ ...REGISTERED, sensors: 'done', placement: 'done', baseline: 'done' }));
    expect(c.tone).toBe('done');
    expect(c.primary).toEqual({ label: '센서 연결 상태 보기', path: '/setup/sensors' });
    expect(c.secondary).toEqual({ label: '탐지 시험 해보기', path: '/setup/detect-test' });
  });

  it('다시 모델링해 등록이 풀리면 준비 단계가 끝나 있어도 등록 후 진행 안내로 돌아간다', () => {
    const c = preparationCard(steps({ room: 'done', sensors: 'done', placement: 'done', baseline: 'done' }));
    expect(c.title).toBe('고사실 등록 후 진행해요');
    expect(c.primary).toBeNull();
  });
});

describe('배치 저장 뒤 안내', () => {
  it('저장 뒤 다시 읽은 상태로 첫 미완료 준비 단계를 이어간다', () => {
    expect(afterLayoutSave(steps({ ...REGISTERED, sensors: 'done' }))).toEqual({ status: 'continue', nextPath: '/setup/placement' });
  });

  it('다시 읽은 상태에서 준비가 모두 끝났을 때만 준비 완료로 안내한다', () => {
    expect(afterLayoutSave(steps({ ...REGISTERED, sensors: 'done', placement: 'done', baseline: 'done' }))).toEqual({ status: 'allDone' });
  });

  it('저장 뒤 상태 조회에 실패하면 이전 값으로 짐작하지 않고 unknown 이다', () => {
    expect(afterLayoutSave(null)).toEqual({ status: 'unknown' });
  });

  it('다시 읽은 상태에서 등록이 풀려 있으면(다른 곳에서 재모델링 등) 준비 단계로 안내하지 않고 unknown 이다', () => {
    expect(afterLayoutSave(steps({ room: 'done' }))).toEqual({ status: 'unknown' });
    expect(afterLayoutSave(steps({ room: 'done', sensors: 'done', placement: 'done', baseline: 'done' }))).toEqual({ status: 'unknown' });
  });
});
