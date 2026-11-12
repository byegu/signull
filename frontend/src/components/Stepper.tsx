import { Fragment } from 'react';

export const SETUP_STEPS = [
  { no: '01', label: '고사실 스캔', path: '/setup/room' },
  { no: '02', label: '배치 편집', path: '/setup/layout' },
  { no: '03', label: '센서·구역', path: '/setup/placement' },
  { no: '04', label: '센서 연결', path: '/setup/sensors' },
  { no: '05', label: '기준선', path: '/setup/baseline' },
] as const;

/** 사전 세팅 5단계 중 현재 위치. current 는 0부터. done 은 완료로 표시할 단계 수 (없으면 current 앞 단계 모두) */
export function Stepper({ current, done = current }: { current: number; done?: number }) {
  return (
    <nav className="stepper" aria-label="사전 세팅 단계">
      {SETUP_STEPS.map((s, i) => (
        <Fragment key={s.no}>
          {i > 0 && <span className="dash" />}
          <span className={`step ${i < done && i !== current ? 'done' : ''} ${i === current ? 'current' : ''}`} aria-current={i === current ? 'step' : undefined}>
            {(i >= done || i === current) && <span className="no">{s.no}</span>}
            {s.label}
          </span>
        </Fragment>
      ))}
    </nav>
  );
}

export function SetupHead({ step, title, roomName, edit, done }: { step: number; title: string; roomName?: string; edit?: boolean; done?: number }) {
  return (
    <div className="page-head">
      <div>
        <p className="eyebrow">
          SETUP — {roomName ?? '새 고사실'} · STEP {SETUP_STEPS[step].no}/05{edit ? ' · EDIT' : ''}
        </p>
        <h1>{title}</h1>
      </div>
      <Stepper current={step} done={done} />
    </div>
  );
}
