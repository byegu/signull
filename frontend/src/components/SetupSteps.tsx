import './setupSteps.css';

/**
 * 준비 화면 제목 위 단계 표시. 홈 카드와 같은 두 묶음(고사실 등록 01~02 / 시험 준비 03~05)으로 나눠
 * 지금 묶음의 단계만 보여 주고, 지금 단계만 진하게 한다.
 */
const GROUPS = [
  { name: '고사실 등록', steps: [['room', '01', '영상 등록'], ['layout', '02', '배치 확인']] },
  { name: '시험 준비', steps: [['sensors', '03', '센서 연결'], ['placement', '04', '센서·구역 지정'], ['baseline', '05', '기준선 측정']] },
] as const;

export type SetupStepId = (typeof GROUPS)[number]['steps'][number][0];

export function SetupSteps({ current }: { current: SetupStepId }) {
  const group = GROUPS.find((g) => g.steps.some(([id]) => id === current))!;
  return (
    <nav className="setup-steps" aria-label={`${group.name} 단계`}>
      <span className="setup-steps-group">{group.name}</span>
      <ol>
        {group.steps.map(([id, no, title]) => (
          <li key={id} className={id === current ? 'on' : undefined} aria-current={id === current ? 'step' : undefined}>
            <span className="setup-steps-no">{no}</span> {title}
          </li>
        ))}
      </ol>
    </nav>
  );
}
