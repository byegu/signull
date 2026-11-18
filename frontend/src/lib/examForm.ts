/** 본부 시험 만들기 입력. 시각은 고사장 기준(한국 시간) "HH:MM" (S15P31B104-234) */
export interface PeriodDraft { name: string; start: string; end: string }
export interface ExamDraft { name: string; date: string; periods: PeriodDraft[] }

/** POST /api/v1/exams 본문 (ExamModels.Create). 교시 번호는 입력 순서대로 1부터 매긴다 */
export interface ExamRequest {
  name: string; examDate: string;
  periods: { periodNo: number; name: string; scheduledStart: string; scheduledEnd: string }[];
}

// ponytail: 고사장이 한국에만 있다고 보고 +09:00 고정. 해외 고사장이 생기면 기관 시간대를 받는다
const at = (date: string, time: string) => new Date(`${date}T${time}:00+09:00`).toISOString();

/** 입력을 서버 요청으로 바꾼다. 서버 검증(@NotBlank·@Size·종료>시작)과 같은 조건을 먼저 확인해 문구로 돌려준다 */
export function examRequest(draft: ExamDraft): { request: ExamRequest } | { error: string } {
  const name = draft.name.trim();
  if (!name) return { error: '시험 이름을 입력해 주세요.' };
  if (name.length > 150) return { error: '시험 이름은 150자 이하로 입력해 주세요.' };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(draft.date)) return { error: '시험 날짜를 선택해 주세요.' };
  if (!draft.periods.length) return { error: '교시를 하나 이상 추가해 주세요.' };
  const periods: ExamRequest['periods'] = [];
  for (const [i, period] of draft.periods.entries()) {
    const label = `${i + 1}번째 교시`;
    const periodName = period.name.trim();
    if (!periodName) return { error: `${label} 이름을 입력해 주세요.` };
    if (periodName.length > 100) return { error: `${label} 이름은 100자 이하로 입력해 주세요.` };
    if (!/^\d{2}:\d{2}$/.test(period.start) || !/^\d{2}:\d{2}$/.test(period.end)) return { error: `${label} 시작·종료 시각을 입력해 주세요.` };
    if (period.end <= period.start) return { error: `${label} 종료 시각이 시작 시각보다 늦어야 해요.` };
    periods.push({ periodNo: i + 1, name: periodName, scheduledStart: at(draft.date, period.start), scheduledEnd: at(draft.date, period.end) });
  }
  return { request: { name, examDate: draft.date, periods } };
}
