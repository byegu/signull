import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { regenerateReport, type ReportDetail, type ReportRow } from '../../../api/report';
import { reportRowTotals } from '../../../lib/reports';
import './extras.css';

/** D-02 목록 위 요약. 지금 보이는(필터한) 리포트 기준으로 센다 */
export function ReportListStats({ rows, onShowPending }: { rows: ReportRow[]; onShowPending?: () => void }) {
  const t = reportRowTotals(rows);
  return (
    <dl className="hq-report-stats" aria-label="보이는 리포트 요약">
      <div><dt>사건</dt><dd>{t.incidents}건</dd></div>
      <div className={t.pending ? 'is-alert' : ''}>
        <dt>미처리</dt>
        <dd>{t.pending}건{t.pending > 0 && <small> · 고사실 {t.pendingRooms}곳</small>}</dd>
        {t.pending > 0 && onShowPending && <button type="button" className="link" onClick={onShowPending}>미처리 먼저 보기</button>}
      </div>
      <div className={t.sensorFaults ? 'is-notice' : ''}><dt>센서 이상</dt><dd>{t.sensorFaults}건</dd></div>
    </dl>
  );
}

/** 목록의 처리 상태 칸. 사건이 없으면 '—' */
export function PendingCell({ row }: { row: ReportRow }) {
  if (row.incidentCount === 0 && !row.sensorFaultCount) return <span className="hq-report-state-none">—</span>;
  if (row.pendingCount === undefined) return <span className="hq-report-state-none">—</span>;
  return row.pendingCount > 0
    ? <span className="badge badge-orange">미처리 {row.pendingCount}건</span>
    : <span className="badge badge-green">처리 완료</span>;
}

/**
 * 리포트를 만든 뒤 사건·조치·센서 기록이 더 생겼을 때. 다시 만들면 새 판이 생기고 그 리포트로 옮긴다.
 * 서버 보고서만 다시 만들 수 있다.
 */
export function RegenerateNotice({ report, onSame }: { report: ReportDetail; onSame(): void }) {
  const navigate = useNavigate();
  const { state } = useLocation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const regenerate = regenerateReport();
  if (!report.laterRecords || !report.revision) return null;
  const { sessionId } = report.revision;

  const run = async () => {
    if (!regenerate) return;
    setBusy(true);
    setError(null);
    try {
      const res = await regenerate(sessionId);
      if (res.reportId === report.reportId) onSame();
      else navigate(`/hq/reports/${encodeURIComponent(res.reportId)}`, { replace: true, state });
    } catch (e) {
      setError(e instanceof Error ? e.message : '리포트를 다시 만들지 못했어요');
      setBusy(false);
    }
  };

  return (
    <section className="hq-report-regenerate no-print" aria-labelledby="report-regenerate-title">
      <div>
        <h2 id="report-regenerate-title">리포트를 만든 뒤 기록이 더 생겼어요</h2>
        <p>현장 결과·조치·센서 기록이 이 판에 빠져 있어요. 다시 만들면 최신 기록이 담긴 새 판이 생겨요.</p>
        {error && <p className="hq-report-regenerate-error" role="alert">{error}</p>}
      </div>
      {regenerate && (
        <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={run}>
          {busy ? '다시 만드는 중…' : '최신 기록으로 다시 만들기'}
        </button>
      )}
    </section>
  );
}

/** 이 리포트로 단정할 수 없는 것. 서버 보고서의 한계 문구를 그대로 싣는다 */
export function ReportLimitations({ items }: { items?: string[] }) {
  if (!items?.length) return null;
  return (
    <section className="hq-report-limitations" aria-label="리포트 해석 주의">
      <h2>해석할 때 주의할 점</h2>
      <ul>{items.map((text) => <li key={text}>{text}</li>)}</ul>
    </section>
  );
}
