import { Link, useParams } from 'react-router-dom';
import { reportApi, reportsFromServer } from '../../../api/report';
import { Page } from '../../../components/Shell';
import { EmptyState, ErrorState } from '../../../components/ui';
import { durationText, shortExamName, subjectParticle } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';
import './summary.css';

/** D-01: 종료한 교시의 집계를 보여 주고 미처리 사건·리포트로 연결한다. */
export function PeriodSummaryPage() {
  const param = useParams().periodNo ?? '';
  // 양의 정수가 아닌 주소는 API를 부르지 않는다. 화면 틀 판정(app/roles.ts)과 같은 기준이다.
  if (!/^[1-9]\d*$/.test(param)) {
    return (
      <Page crumbs={['시험장 본부', '시험 종료 요약']} className="hq-summary-page">
        <EmptyState
          title="잘못된 교시 주소예요"
          description="주소의 교시 번호를 확인하거나 대시보드에서 다시 들어와 주세요."
          action={<Link to="/hq" className="btn btn-primary">대시보드로 돌아가기</Link>}
        />
      </Page>
    );
  }
  const periodNo = Number(param);
  // 교시를 바꾸면 이전 교시 데이터를 남기지 않는다.
  return <PeriodSummaryView key={periodNo} periodNo={periodNo} />;
}

function PeriodSummaryView({ periodNo }: { periodNo: number }) {
  const { data: summary, error, reload } = useAsync(() => reportApi.getPeriodSummary(periodNo));
  const crumbs = ['시험장 본부', '시험 종료 요약'];

  if (error) {
    return (
      <Page crumbs={crumbs} className="hq-summary-page">
        <ErrorState message={error} onRetry={reload} />
      </Page>
    );
  }
  if (!summary) {
    return (
      <Page crumbs={crumbs} className="hq-summary-page">
        <p className="muted" role="status">종료 요약을 불러오는 중…</p>
      </Page>
    );
  }

  // 기존 D-01 과 같은 필드를 합산한다. 사건 종류·처리 결과의 판정은 API 값을 그대로 쓴다.
  const sum = (key: 'incidents' | 'found' | 'falsePositive' | 'pending') => summary.rooms.reduce((acc, room) => acc + room[key], 0);
  const pending = sum('pending');
  const pendingRooms = summary.rooms.filter((room) => room.pending > 0);
  const reportListPath = `/hq/reports?period=${summary.periodNo}`;

  return (
    <Page crumbs={crumbs} className="hq-summary-page">
      <header className="hq-summary-heading">
        <h1>{summary.periodNo}교시 {summary.subject}{subjectParticle(summary.subject)} 끝났습니다</h1>
        <dl className="hq-summary-totals" aria-label="교시 사건 요약">
          <div><dt>사건</dt><dd>{sum('incidents')}건</dd></div>
          <div><dt>기기 발견</dt><dd>{sum('found')}건</dd></div>
          <div><dt>기기 없음</dt><dd>{sum('falsePositive')}건</dd></div>
        </dl>
        <p className="hq-summary-period">{shortExamName(summary.examName)} · {summary.startAt} – {summary.endAt} · {durationText(summary.startAt, summary.endAt)} · 고사실 {summary.rooms.length}곳</p>
      </header>

      <section className="card hq-summary-main" aria-label="종료 후 확인할 내용">
        <div className="hq-summary-next">
          <h2 className={pending ? 'has-pending' : ''}>{pending ? `미처리 ${pending}건` : '남은 미처리 사건이 없어요'}</h2>
          {pending ? (
            <ul className="hq-summary-pending-rooms">
              {pendingRooms.map((room) => <li key={room.reportId}>{room.roomName} · {room.pending}건 확인 필요</li>)}
            </ul>
          ) : <p className="hq-summary-description">{sum('incidents') ? '고사실별 처리 결과를 리포트에서 확인해 주세요.' : '이 교시에 기록된 사건이 없어요.'}</p>}
          {/* 미처리 건이 있으면 처리가 먼저다. 리포트는 보조 동작으로 둔다. */}
          <div className="hq-summary-actions">
            {pending ? (
              <>
                <Link to="/hq/live" className="btn btn-primary">미처리 건 확인</Link>
                <Link to={reportListPath} className="link">리포트 열기 →</Link>
              </>
            ) : <Link to={reportListPath} className="btn btn-primary">리포트 열기</Link>}
          </div>
        </div>

        <div className="hq-summary-rooms">
          <h2>고사실별 현황</h2>
          {summary.rooms.length ? (
            <ul>
              {summary.rooms.map((room) => (
                <li key={room.reportId}>
                  <Link to={`/hq/reports/${room.reportId}`} state={{ listSearch: `period=${summary.periodNo}` }}>
                    <span className="hq-summary-room-line">
                      <b>{room.roomName}</b>
                      <span>사건 {room.incidents}건</span>
                      <span className={room.pending ? 'has-pending' : 'is-complete'}>{room.pending ? `미처리 ${room.pending}건` : room.incidents ? '처리 완료' : '이상 없음'}</span>
                    </span>
                    {room.incidents > 0 && <span className="hq-summary-room-detail">기기 발견 {room.found}건 · 기기 없음 {room.falsePositive}건</span>}
                    {room.kinds && <span className="hq-summary-room-detail">유형: {room.kinds}</span>}
                  </Link>
                </li>
              ))}
            </ul>
          ) : <p className="hq-summary-description">표시할 고사실 기록이 없어요.</p>}
        </div>
      </section>

      <footer className="hq-summary-note">
        <p>후보 좌석과 처리 결과만 기록하며, 응시자를 단정하지 않아요.</p>
        {!reportsFromServer() && <p>예시 데이터 · 실제 서버의 시험 종료·리포트 생성 결과와 연동되지 않은 화면이에요.</p>}
      </footer>
    </Page>
  );
}
