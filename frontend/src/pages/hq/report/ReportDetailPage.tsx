import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { reportApi, reportsFromServer, type ReportDetail, type ReportIncident } from '../../../api/report';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { EmptyState, ErrorState } from '../../../components/ui';
import { averageUptime, incidentTotals, shortExamName } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';
import { KindBadge, ResultBadge, resultLabel } from './reportBadges';
import './detail.css';
import { RegenerateNotice, ReportLimitations } from './reportExtras';
import { useReportListHref } from './useReportListHref';

const WEEK = '일월화수목금토';
const dateText = (d: string) => `${d.slice(5).replace('-', '.')} (${WEEK[new Date(`${d}T00:00:00`).getDay()]})`;
/** 판을 만든 시각. 시험 날과 같으면 날짜는 빼고 시각만 */
const revisionTime = (report: ReportDetail) => {
  const at = report.revision?.generatedAt ?? '';
  const mmdd = report.examDate.slice(5).replace('-', '.');
  return at.startsWith(`${mmdd} `) ? at.slice(mmdd.length + 1) : at;
};
// 리포트 안에서 사건에 붙인 순번. '#001'은 무엇인지 알기 어려워 '사건 1'로 보여 준다.
const incidentNo = (no: number) => `사건 ${no}`;

/** D-03. 리포트가 바뀌면 불러오기와 사건 선택 상태를 초기화한다. */
export function ReportDetailPage() {
  const reportId = useParams().reportId ?? '';
  return <ReportDetailView key={reportId} reportId={reportId} />;
}

function ReportDetailView({ reportId }: { reportId: string }) {
  const { data: report, error, loading, reload } = useAsync(() => reportApi.getReport(reportId));
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [conditionsOpen, setConditionsOpen] = useState(false);
  const listHref = useReportListHref();

  if (error) return (
    <Page crumbs={['본부', '리포트 상세']} className="hq-report-detail-page">
      <ErrorState message={error} onRetry={reload} />
      <Link to={listHref} className="link">← 리포트 목록으로</Link>
    </Page>
  );
  if (loading || !report) return (
    <Page crumbs={['본부', '리포트 상세']} className="hq-report-detail-page">
      <p className="muted" role="status">리포트를 불러오는 중…</p>
    </Page>
  );

  const totals = incidentTotals(report.incidents);
  const uptime = averageUptime(report.sensorUptime);
  // 서버 리포트는 신호·가동률을 아직 저장하지 않는다. 빈 칸만 남는 묶음은 보이지 않는다
  const hasSignals = report.incidents.some((i) => i.signal);
  const hasUptime = report.sensorUptime.length > 0 || !report.sensorFaults;
  const selected = report.incidents.find((i) => i.incidentId === selectedId) ?? report.incidents[0] ?? null;

  return (
    <Page crumbs={['본부', '리포트 상세']} className="hq-report-detail-page">
      <header className="hq-report-detail-heading">
        <div>
          <h1>{report.room.name} 리포트</h1>
          <p>{report.periodNo}교시 {report.subject} <span>·</span> 사건 {totals.total}건{totals.sensor > 0 && <> <span>·</span> 센서 이상 {totals.sensor}건</>}</p>
        </div>
        <div className="hq-report-detail-actions no-print">
          <Link to={listHref} className="link">목록으로</Link>
          <button type="button" className="btn btn-sm" onClick={() => window.print()}>PDF 내보내기</button>
        </div>
      </header>
      <div className="hq-report-detail-meta">
        <span className={`badge ${report.status === 'final' ? 'badge-green' : 'badge-orange'}`}>{report.status === 'final' ? '확정' : '처리 중'}</span>
        {report.laterRecords && !report.revision && <span className="badge badge-orange">이후 추가 기록 있음</span>}
        <span>{shortExamName(report.examName)} · {dateText(report.examDate)} · {report.startAt} – {report.endAt}</span>
        <span>{report.revision ? `제${report.revision.revisionNo}판 · ${revisionTime(report)} 자동 생성` : report.authorName ? `작성 시험장 본부 ${report.authorName}` : '교시 종료 때 자동으로 만든 리포트'}</span>
      </div>
      <RegenerateNotice report={report} onSame={reload} />
      {report.incidents.length > 0 && <dl className="hq-report-detail-totals">
        <div><dt>기기 발견</dt><dd>{totals.found}건</dd></div>
        <div><dt>기기 없음</dt><dd>{totals.falsePositive}건</dd></div>
        <div><dt>미처리</dt><dd>{totals.pending}건</dd></div>
        {report.sensorUptime.length || !report.sensorFaults ? (
          <div><dt>센서 가동률</dt><dd>{report.sensorUptime.length ? `${uptime}%` : '—'}</dd></div>
        ) : (
          <div><dt>센서 이상</dt><dd>{report.sensorFaults.total}건{report.sensorFaults.unrecovered > 0 && ` (미복구 ${report.sensorFaults.unrecovered}건)`}</dd></div>
        )}
      </dl>}
      {/* 화면에서는 한 사건만 펼치므로, PDF에는 선택하지 않은 사건도 남도록 전체 목록을 따로 싣는다. */}
      <section className="hq-report-print-incidents">
        <h2>전체 사건 {report.incidents.length}건</h2>
        {report.incidents.length === 0 ? <p>기록된 사건이 없어요.</p> : (
          <table>
            <thead><tr><th scope="col">번호</th><th scope="col">감지 시각</th><th scope="col">제목</th><th scope="col">결과</th></tr></thead>
            <tbody>
              {report.incidents.map((item) => (
                <tr key={item.incidentId}><td>{incidentNo(item.no)}</td><td>{item.detectedAt}</td><td>{item.title}</td><td>{resultLabel(item.result)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {selected ? (
        <IncidentSummary report={report} incident={selected} onSelect={setSelectedId} />
      ) : (
        <section className="card hq-report-detail-empty">
          <EmptyState title="이 교시에는 기록된 사건이 없어요" description={hasUptime ? '시험 조건과 센서 가동률은 아래에서 확인할 수 있어요.' : '시험 조건은 아래에서 확인할 수 있어요.'} />
        </section>
      )}

      <section className="card hq-report-conditions">
        <h2>
          <button type="button" aria-expanded={conditionsOpen} aria-controls="report-conditions" onClick={() => setConditionsOpen((open) => !open)}>
            {hasSignals ? '신호 세부 정보와 시험 조건' : '시험 조건'} <span aria-hidden="true">{conditionsOpen ? '−' : '+'}</span>
          </button>
        </h2>
        <div id="report-conditions" className="hq-report-print-content" hidden={!conditionsOpen}>
          <div className="hq-report-conditions-grid">
            {hasSignals && <section>
              <h3>선택한 사건의 신호</h3>
              {selected?.signal ? <SignalInfo incident={selected} /> : <p className="muted">기록된 신호 정보가 없어요.</p>}
            </section>}
            <section>
              {(hasSignals || hasUptime) && <h3>시험 조건</h3>}
              <dl className="hq-report-condition-values">
                {report.conditions.proctor && <div><dt>감독관</dt><dd>{report.conditions.proctor}</dd></div>}
                <div><dt>{report.revision ? '배치·정책' : '기준선'}</dt><dd>{report.conditions.baseline}</dd></div>
                <div><dt>{report.revision ? '데이터' : '환경 신호'}</dt><dd>{report.conditions.envSignals}</dd></div>
                {report.conditions.collection && <div><dt>수거함 구역</dt><dd>{report.conditions.collection}</dd></div>}
              </dl>
            </section>
            {hasUptime && <section>
              <h3>센서 가동률</h3>
              {report.sensorUptime.length === 0 && <p className="muted">기록된 가동률이 없어요.</p>}
              {report.sensorUptime.map((sensor) => (
                <div key={sensor.name} className="uptime-row">
                  <span>{sensor.name}</span>
                  <div className="bar" aria-hidden="true"><div className={sensor.pct < 99 ? 'low' : ''} style={{ width: `${sensor.pct}%` }} /></div>
                  <span>{sensor.pct.toFixed(1)}%</span>
                </div>
              ))}
            </section>}
          </div>
        </div>
      </section>
      <ReportLimitations items={report.limitations} />
      {!reportsFromServer() && <p className="hq-report-detail-note no-print">개발용 예시 리포트예요. 실제 시험 기록과 연동되지 않았어요.</p>}
    </Page>
  );
}

function IncidentSummary({ report, incident, onSelect }: { report: ReportDetail; incident: ReportIncident; onSelect(id: string): void }) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const detailTitleRef = useRef<HTMLHeadingElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (detailsOpen) detailTitleRef.current?.focus();
  }, [detailsOpen]);

  return (
    <>
      <section className="card hq-report-incident-summary" aria-label="사건 처리 요약">
        <div className="hq-report-incident-intro">
          <div className="hq-report-incident-title"><KindBadge kind={incident.kind} /><h2>{incident.title}</h2></div>
          <div className="hq-report-incident-picker no-print" role="group" aria-labelledby="report-incident-picker-title">
            <h3 id="report-incident-picker-title">이 리포트의 사건 {report.incidents.length}건</h3>
            {report.incidents.map((item) => (
              <button key={item.incidentId} type="button" aria-pressed={item.incidentId === incident.incidentId} onClick={() => { setDetailsOpen(false); onSelect(item.incidentId); }}>
                <span>{incidentNo(item.no)} · {item.detectedAt}</span>
                <span>{item.title}</span>
                <small>{resultLabel(item.result)}</small>
              </button>
            ))}
          </div>
          <button ref={toggleRef} type="button" className="btn btn-primary hq-report-detail-toggle no-print" aria-expanded={detailsOpen} aria-controls="report-incident-details" onClick={() => setDetailsOpen((open) => !open)}>
            {detailsOpen ? '상세 정보 접기' : '상세 정보 보기'}
          </button>
        </div>
        <div className="hq-report-incident-result">
          <h3 className="hq-report-incident-result-title">처리 기록과 확인 결과</h3>
          <ol className="hq-report-timeline">
            {incident.steps.map((step, index) => (
              <li key={`${step.at}-${index}`}><b>{step.title}</b><time>{step.at}</time><span>{step.detail}</span></li>
            ))}
          </ol>
          {incident.steps.length === 0 && <p className="muted">아직 처리 기록이 없어요.</p>}
          <div className="hq-report-result-line">결과 <span aria-hidden="true">·</span> <ResultBadge result={incident.result} /></div>
          {!detailsOpen && (incident.memo || incident.candidates.length > 0) && <p className="hq-report-result-help">확인 메모와 후보 좌석은 상세 정보에서 확인할 수 있어요.</p>}
          {report.proctorName && <p>담당 감독관 <b>{report.proctorName}</b></p>}
          {!incident.steps.some((step) => step.at === incident.detectedAt) && <p>감지 시각 {incident.detectedAt}</p>}
          {incident.signal && <p>신호 {incident.signal.type} · {incident.signal.rssi === null ? '세기 기록 없음' : `${incident.signal.rssi} dBm`} · {incident.signal.durationSec}초</p>}
        </div>
      </section>
      <section id="report-incident-details" className="card hq-report-expanded hq-report-print-content" hidden={!detailsOpen} aria-labelledby="report-detail-title">
        <div className="hq-report-expanded-heading">
          <h2 id="report-detail-title" ref={detailTitleRef} tabIndex={-1}>{incidentNo(incident.no)} · 상세 정보</h2>
          <button type="button" className="link no-print" onClick={() => { setDetailsOpen(false); toggleRef.current?.focus(); }}>접기</button>
        </div>
        <IncidentDetail report={report} incident={incident} />
      </section>
    </>
  );
}

function SignalInfo({ incident }: { incident: ReportIncident }) {
  const { signal } = incident;
  if (!signal) return null;
  return (
    <dl className="hq-report-signal">
      <div><dt>유형</dt><dd>{signal.type}</dd></div>
      <div><dt>{signal.type === '센서' ? '센서' : '제조사'}</dt><dd>{signal.vendor}</dd></div>
      <div><dt>세기</dt><dd>{signal.rssi === null ? '—' : `${signal.rssi} dBm`}</dd></div>
      <div><dt>지속</dt><dd>{signal.durationSec}초</dd></div>
    </dl>
  );
}

function IncidentDetail({ report, incident }: { report: ReportDetail; incident: ReportIncident }) {
  const { room, layout } = report;
  const seatOf = (label: string) => layout.seats.find((s) => s.label === label);
  const candidateIds = new Set(incident.candidates.flatMap((c) => seatOf(c.seatLabel)?.seatId ?? []));
  const top = incident.candidates[0] && seatOf(incident.candidates[0].seatLabel);
  const hits: FloorHit[] = top ? [{ no: 1, xM: top.posXM, yM: top.posYM }] : [];
  return (
    <>
      <div className="hq-report-detail-body">
        <figure>
          <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} alertSeatIds={candidateIds} hits={hits} compact />
          <figcaption>{report.layoutNote ?? '사건 발생 당시 배치'}</figcaption>
        </figure>
        <section>
          <h3>후보 좌석</h3>
          {incident.candidates.length === 0 ? <p className="muted">이 사건에 기록된 후보 좌석이 없어요.</p> : (
            <>
              <p className="hq-report-detail-note">위치 추정 가능성이며, 실제 기기 위치를 확정하지 않아요.</p>
              {incident.candidates.map((candidate, index) => (
                <div key={candidate.seatLabel} className="candidate-row">
                  <b>{candidate.seatLabel}번</b>
                  <div className="bar" aria-hidden="true"><div className={index === 0 ? 'top' : ''} style={{ width: `${candidate.pct}%` }} /></div>
                  <span>{candidate.pct}%</span>
                </div>
              ))}
            </>
          )}
          <h3 className="hq-report-memo-title">확인 메모 {incident.memo && <time>{incident.memo.at}</time>}</h3>
          <p className="hq-report-memo">{incident.memo?.text ?? '등록된 확인 메모가 없어요.'}</p>
        </section>
      </div>
    </>
  );
}
