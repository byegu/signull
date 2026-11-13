import type { SetupStep, SetupStepKey } from '../api/types';

/** 고사실 등록: 01 영상 · 02 배치. 배치를 확인·저장하면 등록 완료 */
export const REGISTRATION_STEPS: readonly SetupStepKey[] = ['room', 'layout'];
/** 시험 준비: 03 센서·구역 · 04 센서 연결 · 05 기준선. 쓸 센서를 먼저 정해야 연결 확인 대상이 정해진다. 등록 뒤 이어서 하거나 나중에 진행한다 */
// 05 기준선 측정은 서버 연동 전(목업)이라 흐름·진행 수(n / 2)에서 뺀다 (S15P31B104-200). 단계 상태 자체는 그대로 둔다.
// 그래서 /setup/baseline 에서 점검을 완료해도 홈 진행 수·카드에는 반영되지 않는다 (의도). 되살릴 때는 아래 baseline 분기도 함께 본다
export const PREPARATION_STEPS: readonly SetupStepKey[] = ['placement', 'sensors'];

export const SETUP_STEP_PATH: Record<SetupStepKey, string> = {
  room: '/setup/room',
  layout: '/setup/layout',
  sensors: '/setup/sensors',
  placement: '/setup/placement',
  baseline: '/setup/baseline',
};

export interface SetupProgress {
  /** 01·02 가 모두 끝났는지 (판정은 서버/목업의 단계 상태 그대로) */
  registered: boolean;
  registrationDone: number;
  registrationTotal: number;
  preparationDone: number;
  preparationTotal: number;
  /** 시험 준비 단계를 하나라도 마쳤는지 */
  preparationStarted: boolean;
  /** 순서상 아직 안 끝난 첫 단계. 없으면 null */
  nextRegistration: SetupStep | null;
  nextPreparation: SetupStep | null;
}

/** 단계를 아직 안 끝냈을 때 "다음에 할 일" 제목 */
export const STEP_ACTION: Record<SetupStepKey, string> = {
  room: '교실 영상을 등록해 주세요',
  layout: '좌석 배치를 확인해 주세요',
  sensors: '센서를 연결해 주세요',
  placement: '센서와 구역 위치를 지정해 주세요',
  baseline: '기준선을 측정해 주세요',
};

export interface HomeAction {
  label: string;
  path: string;
}

/** 홈 카드 머리: 지금 상태 안내와 그 카드의 주요 버튼 */
export interface HomeCard {
  /** 강조할 상태 머리말. warn 은 빨간 강조, done 은 완료 표시. 없으면 머리말 없음 */
  tone: 'warn' | 'done' | null;
  label: string | null;
  title: string;
  description: string;
  primary: HomeAction | null;
  secondary: HomeAction | null;
}

const REMODEL: HomeAction = { label: '영상 다시 등록', path: SETUP_STEP_PATH.room };

/** 고사실 등록 카드. 등록 전에는 남은 등록 단계로, 등록 뒤에는 배치 확인·편집으로 보낸다 */
export function registrationCard(steps: SetupStep[]): HomeCard {
  const p = setupProgress(steps);
  if (p.registered)
    return {
      tone: 'done',
      label: '등록 완료',
      title: '고사실 등록을 마쳤어요',
      description: '좌석 배치는 시험 전까지 확인하고 편집할 수 있어요.',
      primary: { label: '배치 확인·편집', path: SETUP_STEP_PATH.layout },
      secondary: REMODEL,
    };
  if (p.nextRegistration?.key === 'layout')
    return {
      tone: null,
      label: null,
      title: STEP_ACTION.layout,
      description: '영상으로 불러온 좌석 위치와 번호를 확인해 저장하면 고사실 등록이 끝나요.',
      primary: { label: '배치 확인하기', path: SETUP_STEP_PATH.layout },
      secondary: REMODEL,
    };
  return {
    tone: null,
    label: null,
    title: STEP_ACTION.room,
    description: '교실을 한 바퀴 돌며 찍은 영상으로 교실과 좌석 배치를 불러와요.',
    primary: { label: '영상 등록하기', path: SETUP_STEP_PATH.room },
    secondary: null,
  };
}

/**
 * 시험 준비 카드. 우선순위: 등록 전 안내 → 전체 완료 → 경고(센서 미연결 등) → 기준선만 남음 → 시작 전 → 진행 중.
 * 등록 전에는 등록 버튼을 겹쳐 두지 않고 안내만 한다. 단계 판정은 그대로 쓰고 여기서 바꾸지 않는다.
 * offlineSensorNames: 제외하지 않은 미연결 센서 이름 (센서 경고 문구용)
 */
export function preparationCard(steps: SetupStep[], offlineSensorNames: string[] = []): HomeCard {
  const p = setupProgress(steps);
  const prep = steps.filter((s) => PREPARATION_STEPS.includes(s.key));
  if (!p.registered)
    return {
      tone: null,
      label: null,
      title: '고사실 등록 후 진행해요',
      description: '고사실 등록을 마치면 센서·구역 지정과 센서 연결을 진행할 수 있어요.',
      primary: null,
      secondary: null,
    };
  if (!p.nextPreparation)
    return {
      tone: 'done',
      label: '점검 완료',
      title: '시험 전 준비를 마쳤어요',
      description: '완료한 단계도 다시 확인하거나 수정할 수 있어요.',
      primary: { label: '센서 연결 상태 보기', path: SETUP_STEP_PATH.sensors },
      // 탐지 시험은 현장 노트북 프로그램이 대신해 흐름에서 뺀다 (S15P31B104-200). 화면(/setup/detect-test)은 남아 있다
      secondary: null,
    };
  const warn = prep.find((s) => s.state === 'warn');
  if (warn) {
    const sensor = warn.key === 'sensors' && offlineSensorNames.length > 0;
    return {
      tone: 'warn',
      label: '지금 확인할 일',
      title: sensor ? `센서 ${offlineSensorNames.join('·')}가 응답하지 않아요` : STEP_ACTION[warn.key],
      description: sensor ? '센서 전원을 확인한 뒤 다시 연결해 주세요.' : warn.summary,
      primary: { label: warn.key === 'sensors' ? '센서 상태 확인' : '시험 준비 계속하기', path: SETUP_STEP_PATH[warn.key] },
      secondary: null,
    };
  }
  // TODO(S15P31B104-107): 05 기준선을 서버와 연동해 PREPARATION_STEPS 에 되살리면 다시 쓰는 분기. 지금은 baseline 이 준비 단계에서 빠져 있어 닿지 않는다.
  // (되살렸을 때) 기준선이 남았으면 시험 준비는 미완료다. 머리의 "n / 3 · 나중에 진행"과 어긋나지 않게 완료 배지를 달지 않는다
  if (p.nextPreparation.key === 'baseline')
    return {
      tone: null,
      label: null,
      title: '사전 점검을 마쳤어요',
      description: '기준선은 시험 당일 측정해 주세요.',
      primary: { label: '기준선 측정', path: SETUP_STEP_PATH.baseline },
      secondary: null,
    };
  if (!p.preparationStarted)
    return {
      tone: null,
      label: null,
      title: '시험 준비를 시작해요',
      description: '센서·구역 지정과 센서 연결은 지금 시작하거나 나중에 진행할 수 있어요.',
      primary: { label: '시험 준비 시작하기', path: SETUP_STEP_PATH[p.nextPreparation.key] },
      secondary: null,
    };
  return {
    tone: null,
    label: null,
    title: STEP_ACTION[p.nextPreparation.key],
    description: p.nextPreparation.summary,
    primary: { label: '시험 준비 계속하기', path: SETUP_STEP_PATH[p.nextPreparation.key] },
    secondary: null,
  };
}

/** 배치 저장 뒤 안내. continue: 이어갈 준비 단계가 있음, allDone: 준비도 모두 끝남, unknown: 저장 뒤 상태를 못 읽음 */
export type AfterLayoutSave = { status: 'continue'; nextPath: string } | { status: 'allDone' } | { status: 'unknown' };

/**
 * 배치 저장 뒤 다시 읽은 단계 상태로 이어갈 곳을 정한다.
 * 다시 읽지 못했거나(null) 다시 읽은 상태에서 등록이 끝나 있지 않으면(다른 곳에서 다시 모델링 등)
 * 저장 전 값으로 "준비 완료"나 다음 단계를 짐작하지 않고 unknown 으로 둔다.
 */
export function afterLayoutSave(steps: SetupStep[] | null): AfterLayoutSave {
  if (!steps) return { status: 'unknown' };
  const p = setupProgress(steps);
  if (!p.registered) return { status: 'unknown' };
  return p.nextPreparation ? { status: 'continue', nextPath: SETUP_STEP_PATH[p.nextPreparation.key] } : { status: 'allDone' };
}

/**
 * 기존 5단계 상태를 고사실 등록·시험 준비 두 묶음으로 나눠 센다.
 * 단계 완료 판정은 바꾸지 않는다. 화면 표시용이며 시험 시작(READY) 조건과는 별개다.
 */
export function setupProgress(steps: SetupStep[]): SetupProgress {
  const pick = (keys: readonly SetupStepKey[]) =>
    keys.map((key) => steps.find((s) => s.key === key)).filter((s): s is SetupStep => !!s);
  const registration = pick(REGISTRATION_STEPS);
  const preparation = pick(PREPARATION_STEPS);
  const done = (list: SetupStep[]) => list.filter((s) => s.state === 'done').length;
  const registrationDone = done(registration);
  const preparationDone = done(preparation);
  return {
    registered: registration.length === REGISTRATION_STEPS.length && registrationDone === registration.length,
    registrationDone,
    registrationTotal: REGISTRATION_STEPS.length,
    preparationDone,
    preparationTotal: PREPARATION_STEPS.length,
    preparationStarted: preparationDone > 0,
    nextRegistration: registration.find((s) => s.state !== 'done') ?? null,
    nextPreparation: preparation.find((s) => s.state !== 'done') ?? null,
  };
}
