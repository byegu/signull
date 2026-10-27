import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../../api';
import { FloorPlan } from '../../components/FloorPlan';
import { Page } from '../../components/Shell';
import { SetupHead } from '../../components/Stepper';
import { generateSeats, seatsOverlap } from '../../lib/grid';
import { errorMessage, useAsync } from '../../lib/useAsync';

const PRESETS = [
  { label: '표준 교실', widthM: 8.0, depthM: 6.0, rows: 4, cols: 4 },
  { label: '28석 교실', widthM: 8.4, depthM: 8.05, rows: 4, cols: 7 },
  { label: '넓은 교실', widthM: 9.0, depthM: 7.5, rows: 5, cols: 6 },
];

export function RoomInfoPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const [form, setForm] = useState({ name: '', widthM: '8.0', depthM: '6.0', rows: '4', cols: '4' });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // 이미 입력한 고사실이 있으면 그 값으로 시작
  useEffect(() => {
    const h = home.data;
    if (!h) return;
    setForm({
      name: h.room?.name ?? '교육장 A',
      widthM: String(h.room?.widthM ?? 8.0),
      depthM: String(h.room?.depthM ?? 6.0),
      rows: String(h.layout?.rows ?? 4),
      cols: String(h.layout?.cols ?? 4),
    });
  }, [home.data]);

  const num = {
    widthM: Number(form.widthM),
    depthM: Number(form.depthM),
    rows: Math.trunc(Number(form.rows)),
    cols: Math.trunc(Number(form.cols)),
  };
  const valid = num.widthM >= 3 && num.widthM <= 30 && num.depthM >= 3 && num.depthM <= 30 && num.rows >= 1 && num.rows <= 12 && num.cols >= 1 && num.cols <= 12;
  const preview = useMemo(() => (valid ? generateSeats(num.widthM, num.depthM, num.rows, num.cols) : []), [valid, num.widthM, num.depthM, num.rows, num.cols]);
  const crowded = valid && seatsOverlap(preview);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!valid) return setError('가로·세로는 3~30 m, 행·열은 1~12 사이로 입력해 주세요');
    const prev = home.data?.layout;
    if (prev && home.data?.steps[1].state === 'done' && (prev.rows !== num.rows || prev.cols !== num.cols || home.data.room?.widthM !== num.widthM || home.data.room?.depthM !== num.depthM)) {
      if (!confirm('교실 크기나 행·열이 바뀌어 배치를 새로 만들어요. 편집한 좌석 위치는 사라져요. 계속할까요?')) return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.saveRoomInfo({ name: form.name, ...num });
      navigate('/setup/layout');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const input = (key: keyof typeof form, label: string, props: Record<string, string | number> = {}) => (
    <label className="field">
      {label}
      <input value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} {...props} />
    </label>
  );

  return (
    <Page crumbs={['감독관', '고사실', home.data?.room ? home.data.room.name : '새 고사실']}>
      <SetupHead step={0} title="고사실 정보" roomName={home.data?.room?.name} />
      <form onSubmit={submit} className="fields" style={{ gap: 20 }}>
        <div className="grid-main" style={{ gridTemplateColumns: '400px 1fr' }}>
          <div className="fields" style={{ gap: 20 }}>
            <section className="card fields">
              <p className="card-label" style={{ margin: 0 }}>
                01 — 교실
              </p>
              {input('name', '고사실 이름', { placeholder: '교육장 A' })}
              <div className="row-fields">
                {input('widthM', '가로 m', { inputMode: 'decimal' })}
                {input('depthM', '세로 m', { inputMode: 'decimal' })}
              </div>
              <p className="card-label" style={{ margin: '8px 0 0' }}>
                02 — 좌석 격자
              </p>
              <div className="row-fields">
                {input('rows', '행 (앞→뒤)', { inputMode: 'numeric' })}
                {input('cols', '열 (왼→오른)', { inputMode: 'numeric' })}
              </div>
              <p className="muted" style={{ fontSize: 12, margin: 0, lineHeight: 1.6 }}>
                빈자리·통로는 다음 단계에서 좌석을 지우거나 옮겨서 맞춰요. 가로는 칠판과 나란한 방향이에요.
              </p>
            </section>
            <section className="card">
              <p className="card-label">빠른 입력</p>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setForm({ ...form, widthM: String(p.widthM), depthM: String(p.depthM), rows: String(p.rows), cols: String(p.cols) })}
                  >
                    {p.label} · {p.rows}×{p.cols}
                  </button>
                ))}
              </div>
              <button type="button" className="btn btn-sm btn-block" disabled style={{ marginTop: 14 }} title="AI 배치 추천은 추후 지원 예정">
                사진으로 행·열 추천받기 (준비 중)
              </button>
            </section>
          </div>

          <section className="card">
            <p className="card-label">
              PREVIEW <span>{valid ? `${preview.length}석 · ${num.rows} × ${num.cols} · ${num.widthM} × ${num.depthM} m` : '값을 확인해 주세요'}</span>
            </p>
            {valid ? <FloorPlan widthM={num.widthM} depthM={num.depthM} seats={preview} /> : <div className="center-msg">가로·세로 3~30 m, 행·열 1~12</div>}
            {crowded && (
              <p className="error-text" style={{ marginTop: 10 }}>
                책상끼리 겹쳐요. 교실 크기를 늘리거나 행·열을 줄여 주세요.
              </p>
            )}
          </section>
        </div>

        <div className="actions">
          <button type="button" className="btn" onClick={() => navigate('/')}>
            취소
          </button>
          <div className="right">
            {error && (
              <p className="error-text" role="alert">
                {error}
              </p>
            )}
            <button className="btn btn-primary" disabled={busy || !valid}>
              {busy ? '만드는 중…' : '배치 생성 →'}
            </button>
          </div>
        </div>
      </form>
    </Page>
  );
}
