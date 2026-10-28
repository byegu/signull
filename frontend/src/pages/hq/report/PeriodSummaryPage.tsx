import { Link, useParams } from 'react-router-dom';
import { reportApi } from '../../../api/report';
import { Page } from '../../../components/Shell';
import { ErrorState } from '../../../components/ui';
import { durationText, shortExamName, subjectParticle } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';

const two = (n: number) => String(n).padStart(2, '0');

/** D-01 교시 종료 요약. C-03 "시험 종료"를 누르면 여기로 온다 */
export function PeriodSummaryPage() {
  const periodNo = Number(useParams().periodNo);
  // 주소의 교시가 바뀌면 새로 불러오도록 화면을 다시 만든다
  return <PeriodSummaryView key={periodNo} periodNo={periodNo} />;
}

function PeriodSummaryView({ periodNo }: { periodNo: number }) {
  const { data: s, error, reload } = useAsync(() => reportApi.getPeriodSummary(periodNo));

  if (error)
    return (
      <Page crumbs={['시험장 본부', '종료 요약']}>
        <ErrorState message={error} onRetry={reload} />
      </Page>
    );
  if (!s) return <Page crumbs={['시험장 본부', '종료 요약']}><p className="muted">불러오는 중…</p></Page>;

  const sum = (k: 'incidents' | 'found' | 'falsePositive' | 'pending') => s.rooms.reduce((acc, r) => acc + r[k], 0);
  const pending = sum('pending');

  return (
    <Page crumbs={[`${shortExamName(s.examName)} · ${s.periodNo}교시 ${s.subject}`, '종료 요약']}>
      <div>
        <h1 className="summary-title">
          {s.periodNo}교시 {s.subject}
          {subjectParticle(s.subject)}
          <br />
          끝났습니다
        </h1>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          {s.startAt} — {s.endAt} · {durationText(s.startAt, s.endAt)} · 고사실 {s.rooms.length}곳 · 리포트 자동 생성됨
        </p>
      </div>

      <section className="card summary-stats">
        <div>
          <span>사건</span>
          <b>{two(sum('incidents'))}</b>
        </div>
        <div>
          <span>확인됨</span>
          <b>{two(sum('found'))}</b>
        </div>
        <div>
          <span>오탐</span>
          <b>{two(sum('falsePositive'))}</b>
        </div>
        <div>
          <span>처리 대기</span>
          <b className={pending ? 'pending' : ''}>{two(pending)}</b>
        </div>
      </section>

      <section className="card">
        <p className="card-label">고사실별</p>
        <table className="report-table">
          <thead>
            <tr>
              <th>고사실</th>
              <th>사건</th>
              <th>확인됨</th>
              <th>오탐</th>
              <th className="right">상태</th>
            </tr>
          </thead>
          <tbody>
            {s.rooms.map((r) => (
              <tr key={r.reportId}>
                <td>
                  <Link to={`/hq/reports/${r.reportId}`} className="link" style={{ textDecoration: 'none', fontWeight: 600 }}>
                    {r.roomName}
                  </Link>
                </td>
                <td>
                  {r.incidents}
                  {r.kinds && ` · ${r.kinds}`}
                </td>
                <td style={{ color: r.found ? 'var(--red)' : undefined }}>{r.found}</td>
                <td>{r.falsePositive}</td>
                <td className="right">{r.pending ? <span className="badge badge-orange">미처리 {r.pending}</span> : <span className="badge badge-green">처리 완료</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <div className="actions">
        <span className="muted" style={{ fontSize: 12 }}>
          후보 좌석과 처리 결과만 기록 · 응시자를 단정하지 않음
        </span>
        <div className="right">
          {pending > 0 && (
            <Link to="/hq/live" className="btn btn-danger">
              미처리 처리
            </Link>
          )}
          <Link to={`/hq/reports?period=${s.periodNo}`} className="btn btn-primary">
            리포트 열기 →
          </Link>
        </div>
      </div>
    </Page>
  );
}
