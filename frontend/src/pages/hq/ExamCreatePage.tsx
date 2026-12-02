import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { allPages, createExam, createSessions, type HqRoom } from '../../api/hq';
import { hasServiceToken } from '../../api/service';
import { Page } from '../../components/Shell';
import { examRequest, type PeriodDraft } from '../../lib/examForm';
import { errorMessage } from '../../lib/useAsync';
import '../onboarding.css';

type Done = { name: string; roomCount: number; sessionError: string };
const NEXT_PERIOD = (n: number): PeriodDraft => ({ name: `${n}교시`, start: '', end: '' });

/** 본부(기관 계정)가 시험·교시를 만들고 고른 고사실을 교시마다 세션으로 붙인다 (S15P31B104-234) */
export function ExamCreatePage() {
  const [name, setName] = useState('');
  const [date, setDate] = useState('');
  const [periods, setPeriods] = useState<PeriodDraft[]>([{ name: '1교시', start: '09:00', end: '10:00' }]);
  const [rooms, setRooms] = useState<HqRoom[]>([]);
  const [roomIds, setRoomIds] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<Done | null>(null);
  const locked = useRef(false);

  useEffect(() => {
    const ctrl = new AbortController();
    if (hasServiceToken()) void allPages<HqRoom>('/rooms', ctrl.signal).then(setRooms).catch((e) => { if (!ctrl.signal.aborted) setError(errorMessage(e)); });
    return () => ctrl.abort();
  }, []);

  const editPeriod = (index: number, patch: Partial<PeriodDraft>) => setPeriods((list) => list.map((p, i) => (i === index ? { ...p, ...patch } : p)));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (locked.current) return;
    const built = examRequest({ name, date, periods });
    if ('error' in built) { setError(built.error); return; }
    locked.current = true; setBusy(true); setError('');
    try {
      const exam = await createExam(built.request);
      // 시험은 만들어졌다. 세션 생성이 실패해도 시험을 지우는 API 가 없으니 결과 화면에서 알린다
      let sessionError = '';
      if (roomIds.length) {
        try { for (const period of exam.periods) await createSessions(period.periodId, roomIds); }
        catch (e) { sessionError = errorMessage(e); }
      }
      setDone({ name: built.request.name, roomCount: roomIds.length, sessionError });
    } catch (e) {
      setError(errorMessage(e));
    } finally { setBusy(false); locked.current = false; }
  };

  if (done) {
    return (
      <Page crumbs={['본부', '시험 만들기']} className="proctors-page exam-create-page">
        <header><h1>시험을 만들었어요</h1></header>
        <section className="card">
          <p>{done.name} · 고사실 {done.roomCount}개</p>
          {done.sessionError && <p className="error-text" role="alert">시험은 만들었지만 고사실 연결에 실패했어요: {done.sessionError}</p>}
          {!done.roomCount && <p>고른 고사실이 없어 고사실 세션은 만들지 않았어요.</p>}
          <p>다음으로 감독관 관리에서 시험 초대 코드를 발급하고 감독관에게 고사실을 배정해 주세요.</p>
          <div className="onboarding-actions">
            <Link className="btn btn-primary" to="/hq/proctors">감독관 관리로</Link>
            <Link className="btn" to="/hq">대시보드로</Link>
          </div>
        </section>
      </Page>
    );
  }

  return (
    <Page crumbs={['본부', '시험 만들기']} className="proctors-page exam-create-page">
      <header><h1>시험 만들기</h1><p>시험과 교시를 만들고 시험을 볼 고사실을 고릅니다. 기관 계정만 만들 수 있어요.</p></header>
      <form className="card" onSubmit={submit} noValidate>
        <label className="field">시험 이름<input value={name} maxLength={150} onChange={(e) => setName(e.target.value)} placeholder="예: 2026 모의고사" /></label>
        <label className="field">시험 날짜<input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
        <fieldset className="exam-periods">
          <legend>교시 (한국 시간)</legend>
          {periods.map((period, i) => (
            <div className="exam-period-row" key={i}>
              <input aria-label={`${i + 1}번째 교시 이름`} value={period.name} maxLength={100} onChange={(e) => editPeriod(i, { name: e.target.value })} />
              <input aria-label={`${i + 1}번째 교시 시작`} type="time" value={period.start} onChange={(e) => editPeriod(i, { start: e.target.value })} />
              <span aria-hidden>–</span>
              <input aria-label={`${i + 1}번째 교시 종료`} type="time" value={period.end} onChange={(e) => editPeriod(i, { end: e.target.value })} />
              <button type="button" className="btn" disabled={periods.length === 1} onClick={() => setPeriods((list) => list.filter((_, j) => j !== i))}>삭제</button>
            </div>
          ))}
          <button type="button" className="btn" onClick={() => setPeriods((list) => [...list, NEXT_PERIOD(list.length + 1)])}>교시 추가</button>
        </fieldset>
        <fieldset className="proctor-room-choices">
          <legend>시험을 볼 고사실</legend>
          {rooms.map((room) => (
            <label key={room.roomId}>
              <input type="checkbox" checked={roomIds.includes(room.roomId)} onChange={(e) => setRoomIds((ids) => (e.target.checked ? [...ids, room.roomId] : ids.filter((id) => id !== room.roomId)))} />
              {room.name}
            </label>
          ))}
          {!rooms.length && <p>기관에 등록된 고사실이 없습니다.</p>}
        </fieldset>
        {error && <p className="error-text" role="alert">{error}</p>}
        <div className="onboarding-actions"><button className="btn btn-primary" type="submit" disabled={busy}>{busy ? '만드는 중…' : '시험 만들기'}</button></div>
      </form>
    </Page>
  );
}
