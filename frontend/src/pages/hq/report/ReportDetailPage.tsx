import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { reportApi, reportsFromServer, type ReportDetail, type ReportIncident } from '../../../api/report';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { EmptyState, ErrorState } from '../../../components/ui';
import { averageUptime, incidentTotals, shortExamName } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';
import { KindBadge, ResultBadge, resultLabel } from './reportBadges';
import './detail.css';
import './detailLayout.css';
import { RegenerateNotice, ReportLimitations } from './reportExtras';
import { pickIncident } from './reportUi';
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
  // 서버 리포트는 가동률을 아직 저장하지 않는다. 빈 칸만 남는 묶음은 보이지 않는다
  const hasUptime = report.sensorUptime.length > 0 || !report.sensorFaults;
  // 서버 리포트의 배치·정책 버전과 데이터 종류는 시스템 내부 값이라 화면에 싣지 않는다(데이터 종류는 실측이 아닐 때 제목 옆 배지)
  const { conditions } = report;
  const conditionRows: [string, string][] = report.revision
    ? []
    : [['감독관', conditions.proctor], ['기준선', conditions.baseline], ['환경 신호', conditions.envSignals], ['수거함 구역', conditions.collection]];
  const shownConditions = conditionRows.filter(([, value]) => value);
  const hasConditionsCard = shownConditions.length > 0 || hasUptime;
  const selected = pickIncident(report.incidents, selectedId);
  // 목록 아래쪽 사건을 고르면 사건 칸이 화면 밖에 있을 수 있다(좁은 화면은 목록이 위). 그럴 때만 사건 칸으로 옮긴다
  const selectIncident = (id: string) => {
    setSelectedId(id);
    requestAnimationFrame(() => {
      const panel = document.querySelector('.hq-report-incident');
      if (!panel) return;
      const { top } = panel.getBoundingClientRect();
      if (top < 0 || top > window.innerHeight * 0.6) panel.scrollIntoView({ block: 'start', behavior: 'smooth' });
    });
  };
  const madeBy = report.revision
    ? `제${report.revision.revisionNo}판 · ${revisionTime(report)} 자동 생성`
    : report.authorName ? `작성 시험장 본부 ${report.authorName}` : '교시 종료 때 자동으로 만든 리포트';

  return (
    <Page crumbs={['본부', '리포트 상세']} className="hq-report-detail-page">
      {/* Figma D-03: 제목은 왼쪽, 버튼과 요약 수치는 오른쪽 */}
      <header className="hq-report-detail-heading">
        <div className="hq-report-detail-titleblock">
          <div className="hq-report-detail-meta">
            <span className={`badge ${report.status === 'final' ? 'badge-green' : 'badge-orange'}`}>{report.status === 'final' ? '확정' : '처리 중'}</span>
            {report.laterRecords && !report.revision && <span className="badge badge-orange">이후 추가 기록 있음</span>}
            {/* 실측이 아니라는 경고는 툴팁만으로는 터치·화면 낭독기에 전달되지 않아 보이는 문구로 쓴다 */}
            {report.notRealData && <span className="badge badge-gray">{report.notRealData} · 실제 시험 기록 아님</span>}
          </div>
          <h1>{report.room.name} 리포트</h1>
          <p>
            {shortExamName(report.examName)} <span>·</span> {report.periodNo}교시 {report.subject} <span>·</span> {dateText(report.examDate)} {report.startAt} – {report.endAt} <span>·</span> {madeBy}
          </p>
        </div>
        <div className="hq-report-detail-side">
          <div className="hq-report-detail-actions no-print">
            <Link to={listHref} className="btn btn-sm">목록</Link>
            <button type="button" className="btn btn-sm btn-primary" onClick={() => window.print()}>PDF 내보내기</button>
          </div>
          <dl className="hq-report-detail-totals" aria-label="리포트 요약">
            <div><dt>사건</dt><dd>{totals.total}</dd></div>
            <div className={totals.found ? 'is-alert' : ''}><dt>기기 발견</dt><dd>{totals.found}</dd></div>
            <div><dt>기기 없음</dt><dd>{totals.falsePositive}</dd></div>
            <div className={totals.pending ? 'is-notice' : ''}><dt>미처리</dt><dd>{totals.pending}</dd></div>
            {report.sensorUptime.length || !report.sensorFaults ? (
              <div className={report.sensorUptime.length ? 'is-good' : ''}><dt>센서 가동률</dt><dd>{report.sensorUptime.length ? `${uptime}%` : '—'}</dd></div>
            ) : (
              <div className={report.sensorFaults.unrecovered ? 'is-alert' : ''}>
                <dt>센서 이상{report.sensorFaults.unrecovered > 0 && ` · 미복구 ${report.sensorFaults.unrecovered}`}</dt>
                <dd>{report.sensorFaults.total}</dd>
              </div>
            )}
          </dl>
        </div>
      </header>
      <RegenerateNotice report={report} onSame={reload} />
      {/* 화면에서는 한 사건만 펼치므로, PDF에는 선택하지 않은 사건도 남도록 전체 목록을 따로 싣는다. */}
      <PrintIncidents incidents={report.incidents} />

      {/* 넓은 화면: 왼쪽 선택한 사건, 오른쪽 사건 목록·시험 조건. 좁은 화면: 사건 목록 → 사건 → 시험 조건 */}
      <div className={`hq-report-detail-layout${hasConditionsCard || report.incidents.length > 0 ? '' : ' is-single'}`}>
        {selected ? (
          <IncidentPanel report={report} incident={selected} />
        ) : (
          <section className="card hq-report-detail-empty hq-report-detail-mainarea">
            <EmptyState title="이 교시에는 기록된 사건이 없어요" description={hasConditionsCard ? '시험 조건과 센서 가동률은 함께 확인할 수 있어요.' : undefined} />
          </section>
        )}

        {report.incidents.length > 0 && <IncidentPicker incidents={report.incidents} selectedId={selected?.incidentId ?? null} onSelect={selectIncident} />}

        {hasConditionsCard && (
          <section className="card hq-report-conditions" aria-labelledby="report-conditions-title">
            <h2 id="report-conditions-title">{shownConditions.length > 0 ? '시험 조건' : '센서 가동률'}</h2>
            {shownConditions.length > 0 && (
              <dl className="hq-report-condition-values">
                {shownConditions.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
              </dl>
            )}
            {hasUptime && <>
              {shownConditions.length > 0 && <h3>센서 가동률</h3>}
              {report.sensorUptime.length === 0 && <p className="muted">기록된 가동률이 없어요.</p>}
              {report.sensorUptime.map((sensor) => (
                <div key={sensor.name} className="uptime-row">
                  <span>{sensor.name}</span>
                  <div className="bar" aria-hidden="true"><div className={sensor.pct < 99 ? 'low' : ''} style={{ width: `${sensor.pct}%` }} /></div>
                  <span>{sensor.pct.toFixed(1)}%</span>
                </div>
              ))}
            </>}
          </section>
        )}
      </div>
      <ReportLimitations items={report.limitations} />
      {!reportsFromServer() && <p className="hq-report-detail-note no-print">개발용 예시 리포트예요. 실제 시험 기록과 연동되지 않았어요.</p>}
    </Page>
  );
}

/** 선택한 사건 하나. 평면도·후보 좌석·신호·처리 기록·메모를 버튼 없이 바로 보여 준다 */
/** 오른쪽 사건 목록. 누르면 왼쪽 사건 칸이 그 사건으로 바뀐다 */
export function IncidentPicker({ incidents, selectedId, onSelect }: { incidents: ReportIncident[]; selectedId: string | null; onSelect: (id: string) => void }) {
  return (
    <section className="card hq-report-incident-picker no-print" aria-labelledby="report-incident-picker-title">
      <h2 id="report-incident-picker-title">이 리포트의 사건 {incidents.length}건</h2>
      {/* 사건이 많아도 목록이 화면을 다 차지하지 않게 높이를 묶고 안에서 스크롤한다 */}
      <div className="hq-report-picker-list">
        {incidents.map((item) => (
          <button key={item.incidentId} type="button" aria-pressed={item.incidentId === selectedId} onClick={() => onSelect(item.incidentId)}>
            <span className="hq-report-picker-head"><KindBadge kind={item.kind} /> {incidentNo(item.no)} · {item.detectedAt}</span>
            <b>{item.title}</b>
            <small className={`hq-report-picker-result is-${item.result}`}>{resultLabel(item.result)}</small>
          </button>
        ))}
      </div>
    </section>
  );
}

/** 화면에서는 한 사건만 펼치므로, PDF에는 선택하지 않은 사건도 남도록 전체 목록을 따로 싣는다(화면에서는 숨김) */
export function PrintIncidents({ incidents }: { incidents: ReportIncident[] }) {
  return (
    <section className="hq-report-print-incidents">
      <h2>전체 사건 {incidents.length}건</h2>
      {incidents.length === 0 ? <p>기록된 사건이 없어요.</p> : (
        <table>
          <thead><tr><th scope="col">번호</th><th scope="col">감지 시각</th><th scope="col">제목</th><th scope="col">결과</th></tr></thead>
          <tbody>
            {incidents.map((item) => (
              <tr key={item.incidentId}><td>{incidentNo(item.no)}</td><td>{item.detectedAt}</td><td>{item.title}</td><td>{resultLabel(item.result)}</td></tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function IncidentPanel({ report, incident }: { report: ReportDetail; incident: ReportIncident }) {
  const { room, layout } = report;
  const seatOf = (label: string) => layout.seats.find((s) => s.label === label);
  const candidateIds = new Set(incident.candidates.flatMap((c) => seatOf(c.seatLabel)?.seatId ?? []));
  const top = incident.candidates[0] && seatOf(incident.candidates[0].seatLabel);
  const hits: FloorHit[] = top ? [{ no: 1, xM: top.posXM, yM: top.posYM }] : [];
  // 평면도는 후보 좌석을 짚어 줄 때만 쓸모가 있다. 후보가 없으면 빈 배치도만 남으므로 숨긴다
  const hasCandidates = incident.candidates.length > 0;
  return (
    <section className="card hq-report-incident hq-report-detail-mainarea" aria-labelledby="report-incident-title">
      <div className="hq-report-incident-top">
        <span>{incidentNo(incident.no)} · 상세</span>
        <span>{incident.detectedAt} 감지{report.proctorName && <> · 담당 감독관 {report.proctorName}</>}</span>
      </div>
      <div className="hq-report-incident-title">
        <KindBadge kind={incident.kind} />
        <h2 id="report-incident-title">{incident.title}</h2>
        <ResultBadge result={incident.result} />
      </div>
      {/* 기록이 없는 칸은 '없어요'만 남으므로 아예 숨긴다. 후보 좌석이 있으면 작은 평면도 옆에 막대로 보여 준다 */}
      {(hasCandidates || incident.signal) && <div className={`hq-report-detail-body${hasCandidates ? '' : ' is-single-col'}`}>
        {hasCandidates && <figure>
          <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} alertSeatIds={candidateIds} hits={hits} compact />
          <figcaption>{report.layoutNote ?? '사건 발생 당시 배치'}</figcaption>
        </figure>}
        <div className="hq-report-incident-facts">
          {hasCandidates && <section>
            <h3>후보 좌석</h3>
            {incident.candidates.map((candidate, index) => (
              <div key={candidate.seatLabel} className="candidate-row">
                <b>{candidate.seatLabel}번</b>
                <div className="bar" aria-hidden="true"><div className={index === 0 ? 'top' : ''} style={{ width: `${candidate.pct}%` }} /></div>
                <span>{candidate.pct}%</span>
              </div>
            ))}
            <p className="hq-report-detail-note">위치 추정 가능성이며, 실제 기기 위치를 확정하지 않아요.</p>
          </section>}
          {incident.signal && <section>
            <h3>신호</h3>
            <SignalInfo incident={incident} />
          </section>}
        </div>
      </div>}
      <section className="hq-report-incident-steps">
        <h3>처리 기록</h3>
        {incident.steps.length === 0 ? <p className="muted">아직 처리 기록이 없어요.</p> : (
          <ol className="hq-report-timeline">
            {incident.steps.map((step, index) => (
              <li key={`${step.at}-${index}`}><time>{step.at}</time><b>{step.title}</b><span>{step.detail}</span></li>
            ))}
          </ol>
        )}
      </section>
      {incident.memo && (
        <div className="hq-report-memo">
          <p className="hq-report-memo-title">감독관 메모 · <time>{incident.memo.at}</time></p>
          <p>{incident.memo.text}</p>
        </div>
      )}
    </section>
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
