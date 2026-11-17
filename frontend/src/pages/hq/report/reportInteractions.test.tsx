import { describe, expect, it, vi } from 'vitest';
import { isValidElement, type ReactElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import type { ReportIncident, ReportRow } from '../../../api/report';
import { IncidentPicker, PrintIncidents } from './ReportDetailPage';
import { ReportListStats } from './reportExtras';
import { opensReportRow, pickIncident } from './reportUi';

/** 이 레포 테스트는 DOM 없이 돈다. 훅이 없는 컴포넌트는 함수로 불러 나온 요소에서 버튼을 찾아 onClick을 직접 부른다 */
type Props = { children?: ReactNode; onClick?: () => void; type?: string };
function buttons(node: ReactNode): ReactElement<Props>[] {
  if (Array.isArray(node)) return node.flatMap(buttons);
  if (!isValidElement<Props>(node)) return [];
  const own = node.type === 'button' ? [node] : [];
  return [...own, ...buttons(node.props.children)];
}

/** closest 만 흉내 낸 클릭 대상. 조상 태그 목록 안에 선택자 태그가 있으면 찾은 것으로 본다 */
const target = (...tags: string[]) => ({
  closest: (selector: string) => selector.split(',').map((s) => s.trim()).some((s) => tags.includes(s)) || null,
});

const row = (over: Partial<ReportRow> = {}): ReportRow => ({
  reportId: 'r1', examName: '시험', examDate: '2026-11-16', periodNo: 1, subject: '국어', roomName: '101호',
  incidentCount: 2, topKind: 'high', pendingCount: 1, ...over,
});

const incident = (id: string, no: number, over: Partial<ReportIncident> = {}): ReportIncident => ({
  incidentId: id, no, kind: 'high', detectedAt: `11:4${no}:00`, title: `사건 제목 ${no}`, result: 'pending',
  candidates: [], signal: null, steps: [], memo: null, ...over,
});
const incidents = [incident('a', 1), incident('b', 2, { result: 'found' }), incident('c', 3, { result: 'false_positive' })];

describe('리포트 목록 행 클릭 (S15P31B104-219)', () => {
  it('칸의 글자·빈 곳을 누르면 상세로 연다', () => {
    expect(opensReportRow(target('td', 'tr') as unknown as EventTarget)).toBe(true);
    expect(opensReportRow(null)).toBe(true);
  });

  it('행 안의 링크·버튼·입력을 누르면 행 열기를 하지 않는다', () => {
    for (const tag of ['a', 'button', 'input', 'label']) {
      expect(opensReportRow(target(tag, 'td', 'tr') as unknown as EventTarget)).toBe(false);
    }
  });
});

describe('목록 요약의 "미처리 먼저 보기" (S15P31B104-219)', () => {
  it('누르면 미처리 많은 순으로 바꾸는 함수를 부른다', () => {
    const onShowPending = vi.fn();
    const [button] = buttons(ReportListStats({ rows: [row(), row({ reportId: 'r2', pendingCount: 2 })], onShowPending }));
    expect(renderToStaticMarkup(button)).toContain('미처리 3건 · 고사실 2곳 먼저 보기');
    button.props.onClick?.();
    expect(onShowPending).toHaveBeenCalledTimes(1);
  });

  it('이미 미처리 순이면 버튼 없이 숫자만, 미처리가 없으면 "모두 처리됨"', () => {
    expect(buttons(ReportListStats({ rows: [row()] }))).toHaveLength(0);
    expect(renderToStaticMarkup(<ReportListStats rows={[row({ pendingCount: 0 })]} onShowPending={() => {}} />)).toContain('모두 처리됨');
  });
});

describe('리포트 상세 사건 고르기 (S15P31B104-219)', () => {
  it('고른 사건이 없거나 목록에 없으면 첫 사건을 보여 준다', () => {
    expect(pickIncident(incidents, null)?.incidentId).toBe('a');
    expect(pickIncident(incidents, 'gone')?.incidentId).toBe('a');
    expect(pickIncident(incidents, 'c')?.incidentId).toBe('c');
    expect(pickIncident([], null)).toBeNull();
  });

  it('목록에서 누른 사건의 id를 넘기고, 고른 사건만 눌린 상태로 표시한다', () => {
    const onSelect = vi.fn();
    const all = buttons(IncidentPicker({ incidents, selectedId: 'b', onSelect }));
    expect(all).toHaveLength(3);
    all[2].props.onClick?.();
    expect(onSelect).toHaveBeenCalledWith('c');
    const html = renderToStaticMarkup(<IncidentPicker incidents={incidents} selectedId="b" onSelect={onSelect} />);
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
    expect(html).toContain('이 리포트의 사건 3건');
  });
});

describe('PDF용 전체 사건 표 (S15P31B104-219)', () => {
  it('화면에서 고르지 않은 사건까지 모두 싣는다', () => {
    const html = renderToStaticMarkup(<PrintIncidents incidents={incidents} />);
    expect(html).toContain('전체 사건 3건');
    for (const i of incidents) expect(html).toContain(i.title);
    expect(html.match(/<tr>/g)).toHaveLength(4); // 머리 1 + 사건 3
  });

  it('사건이 없으면 표 대신 안내', () => {
    const html = renderToStaticMarkup(<PrintIncidents incidents={[]} />);
    expect(html).toContain('기록된 사건이 없어요');
    expect(html).not.toContain('<table');
  });
});
