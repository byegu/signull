import { useEffect, useRef, useState } from 'react';
import { allPages, type HqExam, type HqRoom } from '../../api/hq';
import { approveProctor, hasServiceToken, invitationStatus, issueInvitation, reissuePersonalCode, revokeInvitation, revokeProctor, type InvitationStatus, type ProctorRegistration } from '../../api/service';
import { useConfirm } from '../../components/ConfirmDialog';
import { Page } from '../../components/Shell';
import { shortExamName } from '../../lib/reports';
import { pickExam } from './hqView';
import { IssuedCode } from '../OnboardingPages';
import { errorMessage } from '../../lib/useAsync';
import '../onboarding.css';

type Issued = { code: string; expiresAt: string; label: string };
export function ProctorManagementPage() {
  const [exams, setExams] = useState<HqExam[]>([]); const [examId, setExamId] = useState('');
  const [error, setError] = useState('');
  useEffect(() => { const ctrl = new AbortController(); if (hasServiceToken()) void allPages<HqExam>('/exams', ctrl.signal).then(list => { setExams(list); setExamId(id => id || (pickExam(list, null) ?? '')); }).catch(e => { if (!ctrl.signal.aborted) setError(errorMessage(e)); }); return () => ctrl.abort(); }, []);
  if (!hasServiceToken()) return <Page crumbs={['본부', '감독관 관리']}><h1>감독관 관리</h1><p>기관 계정으로 로그인하면 실제 시험의 초대와 감독관 등록을 관리할 수 있어요.</p></Page>;
  return <Page crumbs={['본부', '감독관 관리']} className="proctors-page"><header><h1>감독관 관리</h1><p>시험 초대를 공유하고 등록한 감독관에게 고사실을 배정합니다.</p></header><section className="card"><label className="field">시험 선택<select value={examId} onChange={e => setExamId(e.target.value)}><option value="">시험을 선택해 주세요</option>{exams.map(exam => <option value={exam.examId} key={exam.examId}>{shortExamName(exam.name)} · {exam.examDate}</option>)}</select></label>{error && <p className="error-text" role="alert">{error}</p>}{!exams.length && !error && <p>시험 목록을 불러오는 중이거나 등록된 시험이 없습니다.</p>}</section>{examId && <ExamProctors key={examId} exam={exams.find(e => e.examId === examId)!} />}</Page>;
}
/** 시험마다 별도 수명을 가져 오래된 요청 결과·비밀 코드·선택 상태가 다른 시험에 섞이지 않는다. */
function ExamProctors({ exam }: { exam: HqExam }) {
  const [data, setData] = useState<{ invitation: InvitationStatus; registrations: ProctorRegistration[]; rooms: HqRoom[] } | null>(null);
  const [issued, setIssued] = useState<Issued | null>(null); const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [loading, setLoading] = useState(true);
  const alive = useRef(false); const locked = useRef(false); const request = useRef(0);
  const load = async (signal?: AbortSignal) => {
    const current = ++request.current; setLoading(true);
    try {
      const [invitation, registrations, rooms] = await Promise.all([invitationStatus(exam.examId, signal), allPages<ProctorRegistration>(`/exams/${exam.examId}/registrations`, signal), allPages<HqRoom>('/rooms', signal)]);
      if (alive.current && current === request.current) setData({ invitation, registrations, rooms });
    } catch (e) { if (alive.current && !signal?.aborted && current === request.current) { setData(null); setError(errorMessage(e)); } }
    finally { if (alive.current && current === request.current) setLoading(false); }
  };
  useEffect(() => { alive.current = true; const ctrl = new AbortController(); void load(ctrl.signal); return () => { alive.current = false; ctrl.abort(); }; }, [exam.examId]);
  const perform = async (action: () => Promise<void>) => {
    if (locked.current) return; locked.current = true; setBusy(true); setError('');
    try { await action(); }
    catch (e) { if (alive.current) setError(`${errorMessage(e)} · 최신 상태를 다시 확인해 주세요.`); }
    finally { if (alive.current) { await load(); setBusy(false); } locked.current = false; }
  };
  const usable = ['PREPARING', 'READY'].includes(exam.status);
  const { confirm, dialog } = useConfirm();
  return <>
    {dialog}
    <section className="card"><h2>시험 초대</h2><p>초대 코드로 등록하면 개인 코드가 발급됩니다. 본부 승인 전에는 업무 화면에 접근할 수 없어요.</p>{error && <p className="error-text" role="alert">{error}</p>}{loading && <p role="status">최신 상태를 확인하는 중…</p>}{data && <p>{data.invitation.available ? '초대 사용 가능' : '사용 가능한 초대 없음'} · 누적 등록 {data.invitation.registrationCount}/{data.invitation.maxRegistrations}명{data.invitation.expiresAt && ` · 만료 ${new Date(data.invitation.expiresAt).toLocaleString('ko-KR')}`}</p>}
      <div className="onboarding-actions"><button className="btn btn-primary" disabled={busy || loading || !usable || !data} onClick={async () => { if (data?.invitation.available && !(await confirm({ title: '초대 코드를 재발급할까요?', message: '기존 초대 코드를 폐기하고 새 코드를 발급해요. 이미 등록한 감독관은 유지됩니다.', confirmLabel: '재발급', danger: true }))) return; void perform(async () => { const result = await issueInvitation(exam.examId); if (alive.current) setIssued({ code: result.invitationCode, expiresAt: result.expiresAt, label: '시험 초대 코드' }); }); }}>{data?.invitation.available ? '초대 코드 재발급' : '초대 코드 발급'}</button><button className="btn" disabled={busy || loading || !data?.invitation.available} onClick={async () => { if (await confirm({ title: '초대 코드를 폐기할까요?', message: '신규 등록이 중단됩니다.', confirmLabel: '폐기', danger: true })) void perform(async () => { await revokeInvitation(exam.examId); if (alive.current) setIssued(null); }); }}>초대 폐기</button><button className="btn" disabled={busy || loading} onClick={() => { setError(''); void load(); }}>새로고침</button></div>{!usable && <p>준비 중 또는 준비 완료 시험에서 초대 발급·승인할 수 있어요.</p>}
      {issued && <IssuedCode key={issued.code} {...issued} onClose={() => setIssued(null)} />}
    </section>
    <section className="card"><h2>감독관 등록 목록</h2><p>같은 이름도 별도 등록입니다. 등록 번호를 확인해 주세요.</p>{data && !data.registrations.length && <p>아직 등록한 감독관이 없어요.</p>}<div className="proctor-list">{data?.registrations.map(registration => <RegistrationCard key={`${registration.operatorId}:${registration.version}`} registration={registration} rooms={data.rooms} disabled={busy || loading} canApprove={usable} onApprove={roomIds => void perform(async () => { await approveProctor(exam.examId, registration.operatorId, roomIds, registration.version); })} onRevoke={async () => { if (await confirm({ title: `${registration.name} 님의 등록을 해제할까요?`, message: '개인 코드, 로그인 세션과 배정이 폐기됩니다.', confirmLabel: '등록 해제', danger: true })) void perform(async () => { await revokeProctor(exam.examId, registration.operatorId, registration.version); if (alive.current) setIssued(null); }); }} onReissue={async () => { if (await confirm({ title: `${registration.name} 님의 개인 코드를 재발급할까요?`, message: '이전 코드와 로그인 세션이 즉시 폐기됩니다.', confirmLabel: '재발급', danger: true })) void perform(async () => { const result = await reissuePersonalCode(exam.examId, registration.operatorId, registration.version); if (alive.current) setIssued({ code: result.personalCode, expiresAt: result.expiresAt, label: `${registration.name} 님 개인 접속 코드` }); }); }} />)}</div></section>
  </>;
}
function RegistrationCard({ registration: r, rooms, disabled, canApprove, onApprove, onRevoke, onReissue }: { registration: ProctorRegistration; rooms: HqRoom[]; disabled: boolean; canApprove: boolean; onApprove: (roomIds: string[]) => void; onRevoke: () => void; onReissue: () => void }) {
  const [selected, setSelected] = useState<string[]>([]);
  return <article className="proctor-registration"><h3>{r.name} · {{ PENDING: '승인 대기', APPROVED: '승인됨', REVOKED: '해제됨' }[r.status]}</h3><p>등록 번호 {r.operatorId} · 등록 {new Date(r.createdAt).toLocaleString('ko-KR')}</p><p>개인 코드 만료 {new Date(r.expiresAt).toLocaleString('ko-KR')}</p>{r.status === 'APPROVED' && <p>배정 고사실: {r.roomIds.map(id => rooms.find(room => room.roomId === id)?.name ?? id).join(', ') || '없음'}</p>}{r.status === 'PENDING' && <fieldset className="proctor-room-choices" disabled={disabled || !canApprove}><legend>배정할 고사실 (1개 이상)</legend>{rooms.map(room => <label key={room.roomId}><input type="checkbox" checked={selected.includes(room.roomId)} onChange={e => setSelected(previous => e.target.checked ? [...previous, room.roomId] : previous.filter(id => id !== room.roomId))} />{room.name}</label>)}{!rooms.length && <p>기관에 등록된 고사실이 없습니다.</p>}</fieldset>}<div className="onboarding-actions">{r.status === 'PENDING' && <button className="btn btn-primary" disabled={disabled || !canApprove || !selected.length} onClick={() => onApprove(selected)}>선택한 고사실 배정 · 승인</button>}{r.status !== 'REVOKED' && <><button className="btn" disabled={disabled} onClick={onReissue}>개인 코드 재발급</button><button className="btn" disabled={disabled} onClick={onRevoke}>등록 해제</button></>}</div></article>;
}
