import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { reportApi, type ReportDetail, type ReportIncident } from '../../../api/report';
import { FloorPlan, layoutPlanProps, type FloorHit } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { ErrorState } from '../../../components/ui';
import { averageUptime, incidentTotals, shortExamName } from '../../../lib/reports';
import { useAsync } from '../../../lib/useAsync';
import { KindBadge, ResultBadge, resultLabel } from './reportBadges';

const WEEK = '일월화수목금토';
const dateText = (d: string) => `${d.slice(5).replace('-', '.')} (${WEEK[new Date(`${d}T00:00:00`).getDay()]})`;

/** D-03 리포트 상세. 사건을 고르면 왼쪽에 후보 좌석·신호·처리 기록이 나온다 */
export function ReportDetailPage() {
  const reportId = useParams().reportId ?? '';
  // 주소의 리포트가 바뀌면 새로 불러오도록 화면을 다시 만든다
  return <ReportDetailView key={reportId} reportId={reportId} />;
}

function ReportDetailView({ reportId }: { reportId: string }) {
  const { data: r, error, reload } = useAsync(() => reportApi.getReport(reportId));
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (error)
    return (
      <Page crumbs={['리포트', '상세']}>
        <ErrorState message={error} onRetry={reload} />
        <Link to="/hq/reports" className="link">
          ← 목록으로
        </Link>
      </Page>
    );
  if (!r) return <Page crumbs={['리포트', '상세']}><p className="muted">불러오는 중…</p></Page>;

  const totals = incidentTotals(r.incidents);
  const uptime = averageUptime(r.sensorUptime);
  const selected = r.incidents.find((i) => i.incidentId === selectedId) ?? r.incidents[0] ?? null;

  return (
    <Page crumbs={['리포트', r.room.name]}>
      <div className="page-head report-head">
        <div>
          <span className={`badge ${r.status === 'final' ? 'badge-green' : 'badge-orange'}`}>{r.status === 'final' ? '확정' : '처리 중'}</span>
          <h1>{r.room.name} 리포트</h1>
          <p className="muted" style={{ margin: 0, fontSize: 13 }}>
            {shortExamName(r.examName)} · {r.periodNo}교시 {r.subject} · {dateText(r.examDate)} {r.startAt} – {r.endAt} · 감독관 {r.proctorName} · 작성 시험장 본부 {r.authorName}
          </p>
        </div>
        <div className="report-head-side">
          <div className="report-actions no-print">
            <Link to="/hq/reports" className="btn btn-sm">
              목록
            </Link>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => window.print()}>
              PDF 내보내기
            </button>
          </div>
          <div className="report-stats">
            <div>
              <b>{totals.total}</b>
              <span>사건</span>
            </div>
            <div>
              <b className={totals.found ? 'red' : ''}>{totals.found}</b>
              <span>기기 발견</span>
            </div>
            <div>
              <b>{totals.falsePositive}</b>
              <span>오탐</span>
            </div>
            <div>
              <b className={totals.pending ? 'orange' : ''}>{totals.pending}</b>
              <span>미처리</span>
            </div>
            <div>
              <b className="green">{uptime}%</b>
              <span>센서 가동률</span>
            </div>
          </div>
        </div>
      </div>

      <div className="grid-main report-grid">
        {selected ? (
          <IncidentDetail report={r} incident={selected} />
        ) : (
          <section className="card center-msg">이 교시에는 기록된 사건이 없어요.</section>
        )}

        <div className="fields" style={{ gap: 20 }}>
          <section className="card">
            <p className="card-label">사건 {r.incidents.length}건</p>
            <div className="incident-list">
              {r.incidents.map((i) => (
                <button key={i.incidentId} type="button" className={`incident-item ${i === selected ? 'on' : ''}`} onClick={() => setSelectedId(i.incidentId)}>
                  <span>
                    <KindBadge kind={i.kind} /> {i.detectedAt}
                  </span>
                  <b>{i.title}</b>
                  <small className={`result-${i.result}`}>{resultLabel(i.result)}</small>
                </button>
              ))}
              {r.incidents.length === 0 && <p className="muted" style={{ margin: 0, fontSize: 13 }}>사건 없음</p>}
            </div>
          </section>
          <section className="card">
            <p className="card-label">시험 조건</p>
            <div className="kv">
              <span>감독관</span>
              <span>{r.conditions.proctor}</span>
            </div>
            <div className="kv">
              <span>기준선</span>
              <span>{r.conditions.baseline}</span>
            </div>
            <div className="kv">
              <span>환경 신호</span>
              <span>{r.conditions.envSignals}</span>
            </div>
            <div className="kv">
              <span>수거함 구역</span>
              <span>{r.conditions.collection}</span>
            </div>
            <p className="card-label" style={{ margin: '16px 0 8px' }}>
              센서 가동률
            </p>
            {r.sensorUptime.map((s) => (
              <div key={s.name} className="uptime-row">
                <span>{s.name}</span>
                <div className="bar">
                  <div className={s.pct < 99 ? 'low' : ''} style={{ width: `${s.pct}%` }} />
                </div>
                <span>{s.pct.toFixed(1)}%</span>
              </div>
            ))}
          </section>
        </div>
      </div>
    </Page>
  );
}

function IncidentDetail({ report, incident }: { report: ReportDetail; incident: ReportIncident }) {
  const { room, layout } = report;
  const seatOf = (label: string) => layout.seats.find((s) => s.label === label);
  const candidateIds = new Set(incident.candidates.flatMap((c) => seatOf(c.seatLabel)?.seatId ?? []));
  const top = incident.candidates[0] && seatOf(incident.candidates[0].seatLabel);
  const hits: FloorHit[] = top ? [{ no: 1, xM: top.posXM, yM: top.posYM }] : [];

  return (
    <section className="card incident-detail">
      <p className="card-label">
        사건 #{String(incident.no).padStart(3, '0')} · 상세 <span>{incident.detectedAt} 감지</span>
      </p>
      <div className="incident-title">
        <KindBadge kind={incident.kind} />
        <h2>
          {incident.title}
          {incident.signal && incident.signal.type !== '센서' ? ` · ${incident.signal.type}` : ''}
        </h2>
        <ResultBadge result={incident.result} />
      </div>

      <div className="incident-body">
        <FloorPlan widthM={room.widthM} depthM={room.depthM} {...layoutPlanProps(layout)} seats={layout.seats} sensors={layout.sensors} alertSeatIds={candidateIds} hits={hits} compact />
        <div>
          {incident.candidates.length > 0 && (
            <>
              <p className="card-label" style={{ margin: '0 0 8px' }}>
                후보 좌석
              </p>
              {incident.candidates.map((c, i) => (
                <div key={c.seatLabel} className="candidate-row">
                  <b>{c.seatLabel}번</b>
                  <div className="bar">
                    <div className={i === 0 ? 'top' : ''} style={{ width: `${c.pct}%` }} />
                  </div>
                  <span>{c.pct}%</span>
                </div>
              ))}
            </>
          )}
          {incident.signal && (
            <>
              <p className="card-label" style={{ margin: '16px 0 8px' }}>
                신호
              </p>
              <div className="signal-grid">
                <div>
                  <span>유형</span>
                  <b>{incident.signal.type}</b>
                </div>
                <div>
                  <span>{incident.signal.type === '센서' ? '센서' : '제조사'}</span>
                  <b>{incident.signal.vendor}</b>
                </div>
                <div>
                  <span>세기</span>
                  <b>{incident.signal.rssi === null ? '—' : `${incident.signal.rssi} dBm`}</b>
                </div>
                <div>
                  <span>지속</span>
                  <b>{incident.signal.durationSec}초</b>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      <p className="card-label" style={{ margin: '8px 0 0' }}>
        처리 기록
      </p>
      <ol className="timeline">
        {incident.steps.map((s, i) => (
          <li key={s.at + s.title} className={i === incident.steps.length - 1 ? `last result-${incident.result}` : i === 0 ? 'first' : ''}>
            <small>{s.at}</small>
            <b>{s.title}</b>
            <span>{s.detail}</span>
          </li>
        ))}
      </ol>

      {incident.memo && (
        <div className="memo">
          <small>감독관 메모 · {incident.memo.at}</small>
          {incident.memo.text}
        </div>
      )}
    </section>
  );
}
