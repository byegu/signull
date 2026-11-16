import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../../api';
import { analyzeRoomPhotos, type CornerPoint, type LayoutResult, type WallPoint } from '../../../api/layout';
import { useConfirm } from '../../../components/ConfirmDialog';
import { FloorPlan } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { SetupHead } from '../../../components/Stepper';
import { CEILING_H, DESK_D, DESK_H, DESK_W } from '../../../lib/grid';
import { refsReady } from '../../../lib/photo/refs';
import { MAX_COLS, MAX_ROWS, photoSeats, seatTemplate, toScanLayoutInput } from '../../../lib/photo/toLayout';
import { errorMessage, useAsync } from '../../../lib/useAsync';
import { FloorPointsPicker } from './FloorPointsPicker';
import './photo.css';

/** 사진은 3장까지 (분석 서버 LAYOUT_MAX_PHOTOS 기본값) */
const MAX_PHOTOS = 3;
const MB = 1024 * 1024;

interface Slot {
  id: number;
  file: File;
  url: string;
  natural: [number, number];
  corners: CornerPoint[];
  wallPoints: WallPoint[];
}

/** 숫자 칸: 비우면 null. 입력 중인 "0." 같은 글자는 그대로 둔다 */
const num = (t: string) => (t.trim() === '' || !(Number(t) > 0) ? null : Number(t));

/** 올릴 수 없는 파일이면 안내 문구 */
function fileError(file: File): string | null {
  if (!file.type.startsWith('image/')) return '사진 파일(JPG·PNG)만 올릴 수 있어요.';
  if (file.size > 25 * MB) return `${file.name}: 25MB 이하 사진만 올릴 수 있어요.`;
  return null;
}

function imageSize(url: string) {
  return new Promise<[number, number]>((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve([img.naturalWidth, img.naturalHeight]);
    img.onerror = () => reject(new Error('사진을 열 수 없어요. JPG·PNG 사진을 올려 주세요.'));
    img.src = url;
  });
}

/**
 * B-04 고사실 등록 — 사진으로 등록하기.
 * 교실 사진에 바닥 기준점을 찍어 보내면 분석 서버(ai/layout-api)가 책상을 찾아 실제 위치(m)를 계산한다.
 * 확정은 스캔 등록과 같은 api.importScanLayout 으로 하므로 배치 편집 이후 단계는 그대로 이어진다.
 */
export function PhotoImportPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const { confirm, dialog } = useConfirm();
  const [slots, setSlots] = useState<Slot[]>([]);
  const [picking, setPicking] = useState<number | null>(null);
  const [over, setOver] = useState(false);
  const [room, setRoom] = useState({ w: '', d: '', h: '' });
  const [desk, setDesk] = useState({ w: '', d: '', h: '' });
  const [grid, setGrid] = useState({ rows: '', cols: '', pairs: false });
  const [name, setName] = useState('');
  const [analyzing, setAnalyzing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<LayoutResult | null>(null);
  const nextId = useRef(1);
  const aborter = useRef<AbortController | null>(null);
  const urls = useRef(new Set<string>());

  useEffect(() => {
    if (home.data) setName((n) => n || home.data!.room?.name || '교육장 A');
  }, [home.data]);

  // 화면을 떠나면 분석 요청을 끊고 사진 미리보기 주소를 정리한다
  useEffect(() => {
    const made = urls.current;
    return () => {
      aborter.current?.abort();
      made.forEach((u) => URL.revokeObjectURL(u));
    };
  }, []);

  const roomW = num(room.w);
  const roomD = num(room.d);
  // 교실 가로·세로는 둘 다 넣거나 둘 다 비운다 (비우면 사진 + 책상 규격으로 추정)
  const roomOk = (roomW !== null) === (roomD !== null);
  const allReady = slots.length > 0 && slots.every((s) => refsReady(s.corners, s.wallPoints));
  const tpl = seatTemplate(grid.rows, grid.cols, grid.pairs);
  const tplError = 'error' in tpl ? tpl.error : null;
  const canAnalyze = allReady && roomOk && !tplError && !analyzing;
  const seats = useMemo(() => (result ? photoSeats(result) : []), [result]);

  /** 사진·크기를 바꾸면 이전 분석 결과는 맞지 않으니 지운다 */
  const changed = () => setResult(null);

  const addFiles = async (files: FileList | File[]) => {
    setError(null);
    const list = Array.from(files).slice(0, MAX_PHOTOS - slots.length);
    for (const file of list) {
      const bad = fileError(file);
      if (bad) {
        setError(bad);
        continue;
      }
      const url = URL.createObjectURL(file);
      urls.current.add(url);
      try {
        const natural = await imageSize(url);
        const id = nextId.current++;
        setSlots((s) => [...s, { id, file, url, natural, corners: [], wallPoints: [] }]);
        // 올리자마자 바닥 기준점 지정 (한 장씩)
        if (list.length === 1) setPicking(id);
      } catch (err) {
        setError(errorMessage(err));
      }
    }
    changed();
  };

  /** 기준 지정 창에서 사진 바꾸기: 같은 자리에 넣고 기준점은 새로 찍는다. 실패하면 안내 문구 (기존 사진 그대로) */
  const replacePhoto = async (id: number, file: File): Promise<string | null> => {
    const bad = fileError(file);
    if (bad) return bad;
    const url = URL.createObjectURL(file);
    try {
      const natural = await imageSize(url);
      urls.current.add(url);
      const old = slots.find((x) => x.id === id)?.url;
      setSlots((s) => s.map((x) => (x.id === id ? { ...x, file, url, natural, corners: [], wallPoints: [] } : x)));
      if (old) {
        URL.revokeObjectURL(old);
        urls.current.delete(old);
      }
      changed();
      return null;
    } catch (err) {
      URL.revokeObjectURL(url);
      return errorMessage(err);
    }
  };

  const removeSlot = (id: number) => {
    setSlots((s) => s.filter((x) => x.id !== id));
    changed();
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    addFiles(e.dataTransfer.files);
  };

  const analyze = async () => {
    aborter.current?.abort();
    const ctl = new AbortController();
    aborter.current = ctl;
    setAnalyzing(true);
    setError(null);
    setResult(null);
    try {
      const r = await analyzeRoomPhotos(
        {
          photos: slots.map(({ file, natural, corners, wallPoints }) => ({ file, natural, corners, wallPoints })),
          room: { w: roomW, d: roomD, h: num(room.h) ?? CEILING_H },
          desk: { w: num(desk.w) ?? DESK_W, d: num(desk.d) ?? DESK_D, h: num(desk.h) ?? DESK_H },
          template: 'template' in tpl ? tpl.template : null,
        },
        ctl.signal,
      );
      if (ctl.signal.aborted) return;
      if (!r.twin.seats.length) throw new Error('책상을 찾지 못했어요. 바닥 기준점과 사진을 확인해 주세요.');
      setResult(r);
    } catch (err) {
      if (!ctl.signal.aborted) setError(errorMessage(err));
    } finally {
      if (!ctl.signal.aborted) setAnalyzing(false);
    }
  };

  const confirmLayout = async () => {
    if (!result) return;
    if (home.data?.layout && !(await confirm({ title: '지금 배치를 바꿀까요?', message: '지금 배치가 이 사진 분석 결과로 바뀌어요. 배치 편집에서 옮긴 좌석과 센서·구역 위치도 다시 잡아야 해요.', confirmLabel: '배치 바꾸기', danger: true }))) return;
    setBusy(true);
    setError(null);
    try {
      await api.importScanLayout(toScanLayoutInput(result, name));
      navigate('/setup/layout');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const pickingSlot = slots.find((s) => s.id === picking) ?? null;
  const status =
    slots.length === 0
      ? '사진을 한 장 이상 올려 주세요'
      : !allReady
        ? '사진마다 바닥 기준점을 찍어 주세요'
        : !roomOk
          ? '교실 가로·세로는 둘 다 넣거나 둘 다 비워 주세요'
          : (tplError ?? '');

  return (
    <Page crumbs={['감독관', '고사실', '사진']} className="photo-import-page">
      <SetupHead step={0} title="사진으로 등록" roomName={home.data?.room?.name} />
      {dialog}
      <div className="grid-main grid-scan">
        <div className="fields" style={{ gap: 20 }}>
          <section className="card">
            <p className="card-label">
              01 — 교실 사진 <span>{slots.length} / {MAX_PHOTOS}장</span>
            </p>
            <div className="photo-slots">
              {slots.map((s, i) => {
                const ready = refsReady(s.corners, s.wallPoints);
                return (
                  <div key={s.id} className="photo-slot">
                    <img className="photo-thumb" src={s.url} alt={`${i + 1}번 사진`} />
                    <span className="photo-name">
                      {i + 1}. {s.file.name}
                    </span>
                    <span className={`photo-ref ${ready ? 'ok' : 'need'}`}>
                      {ready ? '● 기준점 완료' : '● 기준점 필요'}
                    </span>
                    <div className="photo-btns">
                      <button type="button" className={`btn btn-sm ${ready ? '' : 'btn-primary'}`} disabled={analyzing} onClick={() => setPicking(s.id)}>
                        기준점
                      </button>
                      <button type="button" className="btn btn-sm" disabled={analyzing} onClick={() => removeSlot(s.id)}>
                        삭제
                      </button>
                    </div>
                  </div>
                );
              })}
              {slots.length < MAX_PHOTOS && (
                <label
                  className={`photo-slot empty ${over ? 'over' : ''}`}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setOver(true);
                  }}
                  onDragLeave={() => setOver(false)}
                  onDrop={onDrop}
                >
                  <input
                    type="file"
                    accept="image/jpeg,image/png"
                    multiple
                    disabled={analyzing}
                    onChange={(e) => {
                      const files = e.target.files;
                      if (files) addFiles(files);
                      e.target.value = '';
                    }}
                  />
                  <b>{slots.length ? '사진 추가' : '교실 사진을 끌어 놓거나 눌러서 선택'}</b>
                  <span className="muted" style={{ fontSize: 12 }}>
                    JPG·PNG · 장당 25MB 이하
                  </span>
                </label>
              )}
            </div>
          </section>

          {(analyzing || result) && (
            <section className="card">
              <p className="card-label">
                02 — 분석 결과
                {result && (
                  <span>
                    교실 {result.room.w.toFixed(1)} × {result.room.d.toFixed(1)} m{result.room_estimated ? ' (추정)' : ' (실측)'} · 좌석 {seats.length}
                  </span>
                )}
              </p>
              {analyzing ? (
                <div className="photo-busy">
                  <span className="photo-spin" /> 책상을 찾는 중이에요… 몇 분 걸릴 수 있어요
                </div>
              ) : (
                result && (
                  <div className="fields" style={{ gap: 12 }}>
                    <FloorPlan widthM={result.room.w} depthM={result.room.d} seats={seats} deskWM={result.desk.w} deskDM={result.desk.d} />
                    {result.warnings.map((w) => (
                      <p key={w} className="warn-box">
                        {w}
                      </p>
                    ))}
                    {result.photos.length > 0 && (
                      <div className="photo-previews">
                        {result.photos.map((p) => (
                          <img key={p.index} src={p.image} alt={`${p.index + 1}번 사진 검출 결과 · 책상 ${p.kept}개`} title={`${p.index + 1}번 사진 · 책상 ${p.kept}개`} />
                        ))}
                      </div>
                    )}
                  </div>
                )
              )}
            </section>
          )}
        </div>

        <div className="fields" style={{ gap: 16 }}>
          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              좌석 배치 <span>선택</span>
            </p>
            <div className="photo-size">
              <label className="field">
                행 수
                <input
                  inputMode="numeric"
                  value={grid.rows}
                  placeholder="예: 5"
                  aria-label={`행 수 (1~${MAX_ROWS})`}
                  onChange={(e) => {
                    setGrid((g) => ({ ...g, rows: e.target.value.replace(/[^0-9]/g, '') }));
                    changed();
                  }}
                />
              </label>
              <label className="field">
                한 행 좌석
                <input
                  inputMode="numeric"
                  value={grid.cols}
                  placeholder="예: 6"
                  aria-label={`한 행 좌석 수 (1~${MAX_COLS})`}
                  onChange={(e) => {
                    setGrid((g) => ({ ...g, cols: e.target.value.replace(/[^0-9]/g, '') }));
                    changed();
                  }}
                />
              </label>
              <label className="field">
                책상 놓임
                <select
                  value={grid.pairs ? 'pairs' : 'single'}
                  onChange={(e) => {
                    setGrid((g) => ({ ...g, pairs: e.target.value === 'pairs' }));
                    changed();
                  }}
                >
                  <option value="single">한 개씩</option>
                  <option value="pairs">둘씩 붙음</option>
                </select>
              </label>
            </div>
            {tplError && grid.rows && grid.cols && (
              <p className="error-text" style={{ fontSize: 12, margin: 0 }}>
                {tplError}
              </p>
            )}
          </section>

          <section className="card fields" style={{ gap: 12 }}>
            <p className="card-label" style={{ margin: 0 }}>
              교실 크기 <span>선택</span>
            </p>
            <div className="photo-size">
              {(['w', 'd', 'h'] as const).map((k) => (
                <label key={k} className="field">
                  {{ w: '가로 m', d: '세로 m', h: '높이 m' }[k]}
                  <input
                    inputMode="decimal"
                    value={room[k]}
                    placeholder={k === 'h' ? String(CEILING_H) : '추정'}
                    onChange={(e) => {
                      setRoom((r) => ({ ...r, [k]: e.target.value.replace(/[^0-9.]/g, '') }));
                      changed();
                    }}
                  />
                </label>
              ))}
            </div>
            <p className="card-label" style={{ margin: '6px 0 0' }}>
              책상 규격 <span>상판 기준</span>
            </p>
            <div className="photo-size">
              {(['w', 'd', 'h'] as const).map((k) => (
                <label key={k} className="field">
                  {{ w: '폭 m', d: '깊이 m', h: '높이 m' }[k]}
                  <input
                    inputMode="decimal"
                    value={desk[k]}
                    placeholder={String({ w: DESK_W, d: DESK_D, h: DESK_H }[k])}
                    onChange={(e) => {
                      setDesk((d) => ({ ...d, [k]: e.target.value.replace(/[^0-9.]/g, '') }));
                      changed();
                    }}
                  />
                </label>
              ))}
            </div>
          </section>

          <section className="card">
            <p className="card-label">촬영 가이드</p>
            <ol className="guide">
              <li>학생 없는 빈 교실, 조명 켜고 의자는 책상 안으로</li>
              <li>휴대폰을 머리 높이 이상으로 들고 살짝 내려다보며</li>
              <li>앞쪽 구석에서 반대편 뒤쪽 구석을 향해 한 장, 뒤쪽 구석에서 칠판 쪽으로 한 장</li>
              <li>벽과 바닥이 만나는 선이 2~3개 벽에서 보이게</li>
            </ol>
          </section>

          <section className="card fields" style={{ gap: 8 }}>
            <p className="card-label" style={{ margin: 0 }}>
              다른 방법
            </p>
            <Link to="/setup/room" className="btn btn-sm">
              휴대폰 영상으로 등록하기
            </Link>
            <Link to="/setup/room/lidar" className="btn btn-sm">
              스캔 파일로 등록하기
            </Link>
          </section>
        </div>
      </div>

      <div className="actions" style={{ marginTop: 20 }}>
        <span className="muted" style={{ fontSize: 13 }}>
          {status}
        </span>
        <div className="right">
          {error && (
            <p className="error-text" role="alert">
              {error}
            </p>
          )}
          {result ? (
            <>
              <button type="button" className="btn" disabled={busy || !canAnalyze} onClick={analyze}>
                다시 분석
              </button>
              <label className="field" style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                고사실 이름
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="교육장 A" style={{ width: 160 }} />
              </label>
              <button type="button" className="btn btn-primary" disabled={busy || seats.length === 0} onClick={confirmLayout}>
                {busy ? '만드는 중…' : `${seats.length}석으로 배치 확정 →`}
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-primary" disabled={!canAnalyze} onClick={analyze}>
              {analyzing ? '분석 중…' : '배치 분석 →'}
            </button>
          )}
        </div>
      </div>

      {pickingSlot && (
        <FloorPointsPicker
          key={pickingSlot.url}
          url={pickingSlot.url}
          name={pickingSlot.file.name}
          natural={pickingSlot.natural}
          corners={pickingSlot.corners}
          wallPoints={pickingSlot.wallPoints}
          onReplace={(file) => replacePhoto(pickingSlot.id, file)}
          onClose={() => setPicking(null)}
          onSave={(v) => {
            setSlots((s) => s.map((x) => (x.id === pickingSlot.id ? { ...x, ...v } : x)));
            setPicking(null);
            changed();
          }}
        />
      )}
    </Page>
  );
}
