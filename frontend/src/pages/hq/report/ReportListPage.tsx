import { Link, useSearchParams } from 'react-router-dom';
import { reportApi, type ReportRow } from '../../../api/report';
import { Page } from '../../../components/Shell';
import { EmptyState, ErrorState } from '../../../components/ui';
import { filterReports, shortExamName, type ReportSort } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';

const PERIOD_LABEL: Record<number, string> = { 1: '1교시 국어', 2: '2교시 수학', 3: '3교시 영어', 4: '4교시 한국사·탐구', 5: '5교시 제2외국어' };

function CountBadge({ row }: { row: ReportRow }) {
  if (row.incidentCount === 0) return <span className="badge badge-green">이상 없음</span>;
  const cls = row.topKind === 'high' || row.topKind === 'suspect' ? 'badge-red' : 'badge-orange';
  return <span className={`badge ${cls}`}>{row.incidentCount}건</span>;
}

/** D-02 리포트 목록. 필터는 주소(?exam=&period=&sort=)에 남겨서 뒤로 가기·공유에도 유지한다 */
export function ReportListPage() {
  const { data, error, reload } = useAsync(() => reportApi.listReports());
  const [params, setParams] = useSearchParams();
  const periodNo = params.get('period') ? Number(params.get('period')) : null;
  const examName = params.get('exam');
  const sort: ReportSort = params.get('sort') === 'incidents' ? 'incidents' : 'latest';

  const set = (key: string, value: string | null) =>
    setParams(
      (p) => {
        const next = new URLSearchParams(p);
        if (value === null) next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );

  const exams = [...new Set((data ?? []).map((r) => r.examName))];
  const rows = data ? filterReports(data, { examName, periodNo, sort }) : [];

  return (
    <Page crumbs={['시험장 본부', '리포트']}>
      <div className="page-head">
        <h1>리포트</h1>
        <div className="report-tools">
          <label className="report-exam">
            시험
            <select value={examName ?? ''} onChange={(e) => set('exam', e.target.value || null)}>
              <option value="">전체</option>
              {exams.map((x) => (
                <option key={x} value={x}>
                  {shortExamName(x)}
                </option>
              ))}
            </select>
          </label>
          <div className="chips" role="radiogroup" aria-label="정렬">
            <button type="button" role="radio" aria-checked={sort === 'latest'} className={sort === 'latest' ? 'on' : ''} onClick={() => set('sort', null)}>
              최신순
            </button>
            <button type="button" role="radio" aria-checked={sort === 'incidents'} className={sort === 'incidents' ? 'on' : ''} onClick={() => set('sort', 'incidents')}>
              사건 많은 순
            </button>
          </div>
        </div>
      </div>

      <div className="chips period-chips" role="radiogroup" aria-label="교시">
        <button type="button" role="radio" aria-checked={periodNo === null} className={periodNo === null ? 'on' : ''} onClick={() => set('period', null)}>
          전체
        </button>
        {Object.entries(PERIOD_LABEL).map(([no, label]) => (
          <button key={no} type="button" role="radio" aria-checked={periodNo === Number(no)} className={periodNo === Number(no) ? 'on' : ''} onClick={() => set('period', no)}>
            {label}
          </button>
        ))}
        {periodNo !== null && (
          <Link to={`/hq/summary/${periodNo}`} className="link" style={{ marginLeft: 'auto', fontSize: 13 }}>
            {periodNo}교시 종료 요약 보기
          </Link>
        )}
      </div>

      <section className="card">
        {error ? (
          <ErrorState message={error} onRetry={reload} />
        ) : !data ? (
          <p className="muted">불러오는 중…</p>
        ) : rows.length === 0 ? (
          <EmptyState title="리포트가 없어요" description="교시가 끝나면 고사실마다 리포트가 자동으로 만들어져요." />
        ) : (
          <table className="report-table">
            <thead>
              <tr>
                <th>날짜</th>
                <th>시험</th>
                <th>고사실</th>
                <th>사건</th>
                <th aria-label="열기" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.reportId}>
                  <td className="muted">{r.examDate.replaceAll('-', '.')}</td>
                  <td>
                    {shortExamName(r.examName)} · {r.periodNo}교시 {r.subject}
                  </td>
                  <td>
                    <b>{r.roomName}</b>
                  </td>
                  <td>
                    <CountBadge row={r} />
                  </td>
                  <td className="right">
                    <Link to={`/hq/reports/${r.reportId}`} className="link">
                      열기 →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </Page>
  );
}
