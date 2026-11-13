import './setupSteps.css';

/**
 * 준비 화면 제목 위 단계 표시. 홈 카드와 같은 두 묶음(고사실 등록 01~02 / 시험 준비 03~05, 03 센서·구역 지정 → 04 센서 연결 → 05 기준선)으로 나눠
 * 지금 묶음의 단계만 보여 주고, 지금 단계만 진하게 한다.
 */
const GROUPS = [
  { name: '고사실 등록', steps: [['room', '01', '영상 등록'], ['layout', '02', '배치 확인']] },
  // 05 기준선 측정은 서버 연동 전이라 흐름에서 숨긴다 (S15P31B104-200). 화면(/setup/baseline)은 남아 있다
  { name: '시험 준비', steps: [['placement', '03', '센서·구역 지정'], ['sensors', '04', '센서 연결']] },
] as const;

export type SetupStepId = (typeof GROUPS)[number]['steps'][number][0];

/**
 * after: 묶음의 단계를 모두 마친 뒤의 확인 화면(탐지 시험)처럼 단계 뒤에 붙는 현재 위치.
 * 주면 current 단계 대신 이 항목을 진하게 한다. current 는 묶음을 고르는 데만 쓴다.
 */
export function SetupSteps({ current, after }: { current: SetupStepId; after?: string }) {
  const group = GROUPS.find((g) => g.steps.some(([id]) => id === current))!;
  const on = after ? null : current;
  return (
    <nav className="setup-steps" aria-label={`${group.name} 단계`}>
      <span className="setup-steps-group">{group.name}</span>
      <ol>
        {group.steps.map(([id, no, title]) => (
          <li key={id} className={id === on ? 'on' : undefined} aria-current={id === on ? 'step' : undefined}>
            <span className="setup-steps-no">{no}</span> {title}
          </li>
        ))}
        {after && (
          <li className="on" aria-current="step">
            {after}
          </li>
        )}
      </ol>
    </nav>
  );
}
