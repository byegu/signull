import { Fragment, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { reportApi, reportsFromServer, type ReportRow } from '../../../api/report';
import { Page } from '../../../components/Shell';
import { EmptyState, ErrorState } from '../../../components/ui';
import { filterReports, latestExamName, periodOptions, shortExamName, type ReportSort } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';
import './list.css';
import { PendingCell, ReportListStats } from './reportExtras';
import { opensReportRow } from './reportUi';

/** 주소의 exam 값. 없으면 가장 최근 시험, ALL_EXAMS 면 모든 시험 */
const ALL_EXAMS = 'all';
const SORTS: [ReportSort, string][] = [['latest', '최신순'], ['pending', '미처리 많은 순'], ['incidents', '사건 많은 순']];
const PERIOD_LABEL: Record<number, string> = { 1: '1교시 국어', 2: '2교시 수학', 3: '3교시 영어', 4: '4교시 한국사·탐구', 5: '5교시 제2외국어' };

function IncidentCount({ row }: { row: ReportRow }) {
  const tone = row.incidentCount === 0 ? 'none' : row.topKind === 'high' || row.topKind === 'suspect' ? 'high' : 'notice';
  return <span className={`hq-report-count hq-report-count-${tone}`}>{row.incidentCount === 0 ? '이상 없음' : `${row.incidentCount}건`}</span>;
}

/** D-02 목록. 필터는 주소에 남겨 새로고침·뒤로 가기에도 유지한다. */
export function ReportListPage() {
  const { data, error, loading, reload } = useAsync(() => reportApi.listReports());
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const examSelectRef = useRef<HTMLSelectElement>(null);
  const periodNo = params.get('period') ? Number(params.get('period')) : null;
  const examParam = params.get('exam');
  // 시험이 쌓여도 처음 열면 가장 최근 시험만 보인다. '전체 시험'을 고르면 exam=all
  const examName = examParam === ALL_EXAMS ? null : examParam ?? latestExamName(data ?? []);
  const query = params.get('q') ?? '';
  const pendingOnly = params.get('pending') === '1';
  const sortValue = params.get('sort');
  const sort: ReportSort = sortValue === 'incidents' || sortValue === 'pending' ? sortValue : 'latest';

  const set = (key: string, value: string | null) =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      if (value === null) next.delete(key);
      else next.set(key, value);
      return next;
    }, { replace: true });

  // 최근 시험이 위로 오게
  const examDates = new Map<string, string>();
  for (const r of data ?? []) if ((examDates.get(r.examName) ?? '') < r.examDate) examDates.set(r.examName, r.examDate);
  const exams = [...examDates.keys()].sort((x, y) => (examDates.get(y) ?? '').localeCompare(examDates.get(x) ?? ''));
  const latestExam = exams[0] ?? null;
  // 한 시험만 보고 있으면 행마다 시험 이름을 되풀이하지 않는다(제목 아래 시험 이름으로 충분)
  const oneExam = examName !== null || exams.length === 1;
  const examRows = (data ?? []).filter((r) => examName === null || r.examName === examName);
  // 교시 칩은 보고 있는 시험의 교시로만 만든다. 리포트가 없으면 수능 기본 교시
  const periodLabels = periodOptions(examRows, PERIOD_LABEL);
  const rows = data ? filterReports(data, { examName, periodNo, sort, query, pendingOnly }) : [];
  const validPeriod = periodNo !== null && Number.isInteger(periodNo) && periodNo > 0;
  // 리포트가 하나라도 있는 교시만 종료 요약으로 보낸다. 없는 교시는 요약 화면에서 오류만 보게 된다.
  const hasPeriodReports = validPeriod && examRows.some((row) => row.periodNo === periodNo);
  const filterActive = periodNo !== null || query !== '' || pendingOnly || (examParam !== null && examParam !== latestExam);
  const resetFilters = () => setParams((p) => {
    const next = new URLSearchParams(p);
    for (const key of ['exam', 'period', 'q', 'pending']) next.delete(key);
    return next;
  }, { replace: true });
  // 초기화 버튼은 결과가 생기면 사라지므로 첫 필터로 포커스를 옮긴다.
  const resetAndFocus = () => {
    resetFilters();
    examSelectRef.current?.focus();
  };
  // 최신순으로 모든 교시를 볼 때는 시험·교시별로 묶어 소제목을 단다. 다른 정렬은 순서가 섞이므로 묶지 않는다
  const grouped = sort === 'latest' && periodNo === null;
  const groupKey = (r: ReportRow) => `${r.examName}|${r.examDate}|${r.periodNo}`;
  const groupCounts = new Map<string, { reports: number; pending: number }>();
  if (grouped) for (const r of rows) {
    const g = groupCounts.get(groupKey(r)) ?? { reports: 0, pending: 0 };
    g.reports += 1;
    g.pending += r.pendingCount ?? 0;
    groupCounts.set(groupKey(r), g);
  }
  // 리포트는 고사실·교시마다 하나라서 사건 수와 다를 수 있다. 둘을 함께 보여 준다.
  const incidentTotal = rows.reduce((sum, row) => sum + row.incidentCount, 0);
  const statusText = loading ? '리포트를 불러오는 중…' : error ? '' : `리포트 ${rows.length}개 (고사실·교시별) · 사건 ${incidentTotal}건`;

  return (
    <Page crumbs={['본부', '리포트 목록']} className="hq-report-list-page">
      {/* Figma D-02: 제목 옆에 시험 선택·정렬, 아래에 교시 칩 */}
      <header className="hq-report-list-heading">
        <div>
          <h1>리포트</h1>
          <p>{examName ? shortExamName(examName) : oneExam && latestExam ? shortExamName(latestExam) : '전체 시험'} <span>·</span> {periodNo === null ? '전체 교시' : validPeriod ? `${periodNo}교시` : '교시 선택을 확인해 주세요'}</p>
        </div>
        <div className="hq-report-list-filters">
          <label>
            시험
            <select ref={examSelectRef} value={examName ?? ALL_EXAMS} disabled={!data} onChange={(e) => {
              const value = e.target.value;
              // 시험을 바꾸면 그 시험에 없는 교시가 남지 않게 교시 선택도 푼다
              setParams((p) => {
                const next = new URLSearchParams(p);
                next.delete('period');
                if (value === latestExam) next.delete('exam');
                else next.set('exam', value);
                return next;
              }, { replace: true });
            }}>
              {exams.map((name, i) => <option key={name} value={name}>{shortExamName(name)}{i === 0 && exams.length > 1 ? ' (최근)' : ''}</option>)}
              {examName && !exams.includes(examName) && <option value={examName}>{shortExamName(examName)}</option>}
              <option value={ALL_EXAMS}>전체 시험</option>
            </select>
          </label>
          <div className="hq-report-sort" role="group" aria-label="정렬">
            {SORTS.map(([value, label]) => (
              <button key={value} type="button" className={sort === value ? 'on' : ''} aria-pressed={sort === value} disabled={!data} onClick={() => set('sort', value === 'latest' ? null : value)}>{label}</button>
            ))}
          </div>
        </div>
      </header>
      <div className="chips hq-report-period-chips" role="group" aria-label="교시">
        <button type="button" className={periodNo === null ? 'on' : ''} aria-pressed={periodNo === null} disabled={!data} onClick={() => set('period', null)}>전체</button>
        {periodNo !== null && !Object.hasOwn(periodLabels, periodNo) && <button type="button" className="on" aria-pressed="true" disabled={!data}>선택한 교시 ({params.get('period')})</button>}
        {Object.entries(periodLabels).map(([no, label]) => (
          <button key={no} type="button" className={String(periodNo) === no ? 'on' : ''} aria-pressed={String(periodNo) === no} disabled={!data} onClick={() => set('period', no)}>{label}</button>
        ))}
      </div>

      <section className="card hq-report-list-main" aria-label="리포트 목록" aria-busy={loading}>
        <div className="hq-report-list-context">
          {/* 안내 영역은 항상 두고 글자만 바꿔야 화면 낭독기가 바뀐 개수를 읽는다. */}
          <span role="status">{statusText}</span>
          {!loading && !error && rows.length > 0 && <ReportListStats rows={rows} onShowPending={sort === 'pending' ? undefined : () => set('sort', 'pending')} />}
          {hasPeriodReports && <Link to={`/hq/summary/${periodNo}`} className="link">{periodNo}교시 종료 요약 보기 →</Link>}
          <div className="hq-report-list-tools">
            <label className="hq-report-search">
              <span className="hq-report-list-sr">고사실 검색</span>
              <input type="search" placeholder="고사실 검색" value={query} disabled={!data} onChange={(e) => set('q', e.target.value || null)} />
            </label>
            <label className="hq-report-pending-only">
              <input type="checkbox" checked={pendingOnly} disabled={!data} onChange={(e) => set('pending', e.target.checked ? '1' : null)} />
              미처리만
            </label>
          </div>
        </div>

        {error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : loading ? (
          <p className="hq-report-list-loading" aria-hidden="true">리포트를 불러오는 중…</p>
        ) : rows.length === 0 ? (
          <EmptyState
            title="리포트가 없어요"
            description={filterActive ? '선택한 조건에 맞는 리포트가 없어요. 검색어나 시험·교시를 바꿔 보세요.' : '교시가 끝나면 고사실마다 리포트가 자동으로 만들어져요.'}
            action={filterActive && <button type="button" className="btn btn-sm" onClick={resetAndFocus}>필터 초기화</button>}
          />
        ) : (
          <table className="hq-report-list-table">
            <caption>고사실별 리포트 · {sort === 'latest' ? '최신순' : sort === 'pending' ? '미처리 많은 순' : '사건 많은 순'}</caption>
            <thead>
              <tr>
                <th scope="col">날짜</th>
                <th scope="col">{oneExam ? '교시' : '시험 · 교시'}</th>
                <th scope="col">고사실</th>
                <th scope="col">사건</th>
                <th scope="col">처리</th>
                <th scope="col"><span className="hq-report-list-sr">리포트 열기</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <Fragment key={row.reportId}>
                  {grouped && (index === 0 || groupKey(rows[index - 1]) !== groupKey(row)) && (
                    <tr className="hq-report-group">
                      <th scope="colgroup" colSpan={6}>
                        {oneExam ? '' : `${shortExamName(row.examName)} · `}{row.periodNo}교시 {row.subject}
                        <span> · 리포트 {groupCounts.get(groupKey(row))?.reports}개{(groupCounts.get(groupKey(row))?.pending ?? 0) > 0 && ` · 미처리 ${groupCounts.get(groupKey(row))?.pending}건`}</span>
                      </th>
                    </tr>
                  )}
                  {/* 행 어디를 눌러도 열린다. 키보드·화면 낭독기는 오른쪽 '열기' 링크를 쓴다. */}
                  <tr className="hq-report-row" onClick={(e) => { if (opensReportRow(e.target)) navigate(`/hq/reports/${row.reportId}`, { state: { listSearch: params.toString() } }); }}>
                  <td data-label="날짜" className="hq-report-date"><time dateTime={row.examDate}>{row.examDate.replaceAll('-', '.')}</time></td>
                  <td data-label={oneExam ? '교시' : '시험 · 교시'}>{oneExam ? '' : `${shortExamName(row.examName)} · `}{row.periodNo}교시 {row.subject}</td>
                  <td data-label="고사실">{row.roomName}</td>
                  <td data-label="사건"><IncidentCount row={row} /></td>
                  <td data-label="처리"><PendingCell row={row} /></td>
                  <td className="hq-report-open"><Link to={`/hq/reports/${row.reportId}`} state={{ listSearch: params.toString() }} aria-label={`${row.roomName} ${row.periodNo}교시 리포트 열기`}>열기 <span aria-hidden="true">→</span></Link></td>
                  </tr>
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {!reportsFromServer() && <p className="hq-report-list-note">개발용 예시 리포트예요. 실제 시험 기록과 연동되지 않았어요.</p>}
    </Page>
  );
}
