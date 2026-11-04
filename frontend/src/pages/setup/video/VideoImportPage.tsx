import { lazy, Suspense, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../../../api';
import { analyzeRoomVideo, type VideoJob, type VideoLayoutResult } from '../../../api/layout';
import { FloorPlan } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { SetupHead } from '../../../components/Stepper';
import { CEILING_H, DESK_D, DESK_H, DESK_W } from '../../../lib/grid';
import { MAX_COLS, MAX_ROWS, photoSeats, seatTemplate, toScanLayoutInput } from '../../../lib/photo/toLayout';
import { errorMessage, useAsync } from '../../../lib/useAsync';
import { extractFrames, MAX_SECONDS, MIN_SECONDS, type VideoFrames } from '../../../lib/video/frames';
import { foundPlacements, videoSensors } from '../../../lib/video/sensors';
import '../photo/photo.css';
import './video.css';

// three.js 는 3D 보기를 열 때만 받는다
const RoomCloud = lazy(() => import('./RoomCloud').then((m) => ({ default: m.RoomCloud })));

const MB = 1024 * 1024;
/** 원본 영상 최대 용량. 브라우저에서 프레임만 뽑아 보내므로 서버로 가지는 않는다 */
const MAX_VIDEO_MB = 1024;
/** 미리보기로 보여 줄 키프레임 수 */
const THUMBS = 6;

const SCALE_SOURCE: Record<VideoLayoutResult['video']['scale']['source'], string> = {
  marker: '센서 시트',
  desk_height: '책상 높이',
  room: '교실 실측',
  model: '모델 추정',
};

/** 숫자 칸: 비우면 null. 입력 중인 "0." 같은 글자는 그대로 둔다 */
const num = (t: string) => (t.trim() === '' || !(Number(t) > 0) ? null : Number(t));

interface Clip {
  file: File;
  url: string;
}

/**
 * B-04 고사실 등록 — 휴대폰 영상으로 등록하기.
 * 교실 둘레를 걸으며 찍은 영상에서 브라우저가 프레임을 뽑아 보내면, 분석 서버(ai/layout-api, POST /video)가
 * 책상을 추적하고 카메라 위치·깊이를 구해 실제 위치(m)를 계산한다. 바닥 기준점은 찍지 않는다.
 * 확정은 사진 등록과 같은 api.importScanLayout 으로 하므로 배치 편집 이후 단계는 그대로 이어진다.
 */
export function VideoImportPage() {
  const navigate = useNavigate();
  const home = useAsync(() => api.getHome());
  const [clip, setClip] = useState<Clip | null>(null);
  const [frames, setFrames] = useState<VideoFrames | null>(null);
  const [extracting, setExtracting] = useState<{ done: number; total: number } | null>(null);
  const [thumbs, setThumbs] = useState<string[]>([]);
  const [over, setOver] = useState(false);
  const [room, setRoom] = useState({ w: '', d: '', h: '' });
  const [desk, setDesk] = useState({ w: '', d: '', h: '' });
  const [grid, setGrid] = useState({ rows: '', cols: '', pairs: false });
  const [name, setName] = useState('');
  const [job, setJob] = useState<VideoJob | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<VideoLayoutResult | null>(null);
  const [view, setView] = useState<'plan' | '3d'>('plan');
  const extractor = useRef<AbortController | null>(null);
  const aborter = useRef<AbortController | null>(null);
  const urls = useRef(new Set<string>());

  useEffect(() => {
    if (home.data) setName((n) => n || home.data!.room?.name || '교육장 A');
  }, [home.data]);

  // 화면을 떠나면 프레임 뽑기·상태 묻기를 멈추고 미리보기 주소를 정리한다 (서버 작업은 30분 뒤 지워진다)
  useEffect(() => {
    const made = urls.current;
    return () => {
      extractor.current?.abort();
      aborter.current?.abort();
      made.forEach((u) => URL.revokeObjectURL(u));
    };
  }, []);

  const objectUrl = (b: Blob) => {
    const u = URL.createObjectURL(b);
    urls.current.add(u);
    return u;
  };

  const roomW = num(room.w);
  const roomD = num(room.d);
  // 교실 가로·세로는 둘 다 넣거나 둘 다 비운다 (비우면 영상으로 추정)
  const roomOk = (roomW !== null) === (roomD !== null);
  const tpl = seatTemplate(grid.rows, grid.cols, grid.pairs);
  const tplError = 'error' in tpl ? tpl.error : null;
  const canAnalyze = !!frames && roomOk && !tplError && !analyzing && !extracting;
  const seats = useMemo(() => (result ? photoSeats(result) : []), [result]);
  // 센서 시트로 찾은 센서 (마커 번호 = 센서 번호). 평면도에는 찾은 센서만 그린다
  const sensorNodes = home.data?.sensors ?? [];
  const markerSensors = useMemo(() => (result ? videoSensors(result) : []), [result]);
  const placements = useMemo(() => foundPlacements(markerSensors, sensorNodes), [markerSensors, sensorNodes]);

  /** 영상·크기를 바꾸면 이전 분석 결과는 맞지 않으니 지운다 */
  const changed = () => setResult(null);

  const pickFile = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    if (!file.type.startsWith('video/')) {
      setError('영상 파일(MP4·MOV)만 올릴 수 있어요.');
      return;
    }
    if (file.size > MAX_VIDEO_MB * MB) {
      setError(`${MAX_VIDEO_MB / 1024}GB 이하 영상만 올릴 수 있어요. ${MAX_SECONDS / 60}분 안으로 찍어 주세요.`);
      return;
    }
    extractor.current?.abort();
    aborter.current?.abort();
    const ctl = new AbortController();
    extractor.current = ctl;
    setClip({ file, url: objectUrl(file) });
    setFrames(null);
    setThumbs([]);
    setResult(null);
    setJob(null);
    setAnalyzing(false);
    setExtracting({ done: 0, total: 0 });
    try {
      const f = await extractFrames(file, { signal: ctl.signal, onProgress: (done, total) => setExtracting({ done, total }) });
      if (ctl.signal.aborted) return;
      setFrames(f);
      const step = Math.max(1, Math.floor(f.keyframes.length / THUMBS));
      setThumbs(f.keyframes.filter((_, i) => i % step === 0).slice(0, THUMBS).map((k) => objectUrl(f.frames[k])));
    } catch (err) {
      if (!ctl.signal.aborted) setError(errorMessage(err));
    } finally {
      if (!ctl.signal.aborted) setExtracting(null);
    }
  };

  const removeClip = () => {
    extractor.current?.abort();
    aborter.current?.abort();
    setClip(null);
    setFrames(null);
    setThumbs([]);
    setExtracting(null);
    setAnalyzing(false);
    setJob(null);
    changed();
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    pickFile(e.dataTransfer.files[0]);
  };

  const analyze = async () => {
    if (!frames) return;
    aborter.current?.abort();
    const ctl = new AbortController();
    aborter.current = ctl;
    setAnalyzing(true);
    setError(null);
    setResult(null);
    setJob(null);
    try {
      const r = await analyzeRoomVideo(
        {
          frames: frames.frames,
          keyframes: frames.keyframes,
          room: { w: roomW, d: roomD, h: num(room.h) ?? CEILING_H },
          desk: { w: num(desk.w) ?? DESK_W, d: num(desk.d) ?? DESK_D, h: num(desk.h) ?? DESK_H },
          template: 'template' in tpl ? tpl.template : null,
        },
        { signal: ctl.signal, onProgress: setJob },
      );
      if (ctl.signal.aborted) return;
      if (!r.twin.seats.length) throw new Error('책상을 찾지 못했어요. 책상이 화면에 크게 들어오게 다시 찍어 주세요.');
      setResult(r);
    } catch (err) {
      if (!ctl.signal.aborted) setError(errorMessage(err));
    } finally {
      if (!ctl.signal.aborted) setAnalyzing(false);
    }
  };

  const confirmLayout = async () => {
    if (!result) return;
    if (home.data?.layout && !confirm('지금 배치가 이 영상 분석 결과로 바뀌어요. 배치 편집에서 옮긴 좌석과 센서·구역 위치도 다시 잡아야 해요. 계속할까요?')) return;
    setBusy(true);
    setError(null);
    try {
      await api.importScanLayout(toScanLayoutInput(result, name, markerSensors));
      navigate('/setup/layout');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const status = !clip
    ? '교실을 한 바퀴 돌며 찍은 영상을 올려 주세요'
    : extracting
      ? '영상에서 장면을 고르는 중이에요'
      : !frames
        ? '다른 영상을 올려 주세요'
        : !roomOk
          ? '교실 가로·세로는 둘 다 넣거나 둘 다 비워 주세요'
          : (tplError ?? '');
  const pct = (v: number) => `${Math.round(Math.min(1, Math.max(0, v)) * 100)}%`;

  return (
    <Page crumbs={['감독관', '고사실', '영상']}>
      <SetupHead step={0} title="영상으로 등록" roomName={home.data?.room?.name} />
      <div className="grid-main grid-scan">
        <div className="fields" style={{ gap: 20 }}>
          <section className="card">
            <p className="card-label">
              01 — 교실 영상
              {frames && (
                <span>
                  {Math.round(frames.duration)}초 · 장면 {frames.frames.length}장 · 키프레임 {frames.keyframes.length}장
                </span>
              )}
            </p>
            {clip ? (
              <div className="video-clip">
                <video className="video-player" src={clip.url} controls muted playsInline />
                <div className="video-side">
                  <span className="photo-name">{clip.file.name}</span>
                  {extracting ? (
                    <div className="fields" style={{ gap: 6 }}>
                      <div className="photo-busy">
                        <span className="photo-spin" /> 장면 고르는 중… {extracting.total ? `${extracting.done} / ${extracting.total}` : ''}
                      </div>
                      <div className="video-bar">
                        <div style={{ width: extracting.total ? pct(extracting.done / extracting.total) : '0%' }} />
                      </div>
                    </div>
                  ) : (
                    frames && <span className="photo-ref ok">● 장면 준비 완료</span>
                  )}
                  {thumbs.length > 0 && (
                    <div className="video-thumbs">
                      {thumbs.map((u, i) => (
                        <img key={u} src={u} alt={`키프레임 ${i + 1}`} />
                      ))}
                    </div>
                  )}
                  <div className="photo-btns">
                    <label className={`btn btn-sm video-file ${analyzing || extracting ? 'off' : ''}`}>
                      다른 영상
                      <input
                        type="file"
                        accept="video/*"
                        hidden
                        disabled={analyzing}
                        onChange={(e) => {
                          pickFile(e.target.files?.[0]);
                          e.target.value = '';
                        }}
                      />
                    </label>
                    <button type="button" className="btn btn-sm" disabled={analyzing} onClick={removeClip}>
                      삭제
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <label
                className={`photo-slot empty video-drop ${over ? 'over' : ''}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  setOver(true);
                }}
                onDragLeave={() => setOver(false)}
                onDrop={onDrop}
              >
                {/* 휴대폰에서는 카메라가 바로 열리고, PC 에서는 파일 선택 창이 열린다 */}
                <input
                  type="file"
                  accept="video/*"
                  capture="environment"
                  onChange={(e) => {
                    pickFile(e.target.files?.[0]);
                    e.target.value = '';
                  }}
                />
                <b>교실 영상 찍기 · 끌어 놓거나 눌러서 선택</b>
                <span className="muted" style={{ fontSize: 12 }}>
                  휴대폰 MP4·MOV · {MIN_SECONDS}초~{MAX_SECONDS / 60}분 · 원본은 올리지 않고 장면만 골라 보내요
                </span>
              </label>
            )}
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
                <div className="fields" style={{ gap: 8 }}>
                  <div className="photo-busy">
                    <span className="photo-spin" /> {job?.step || '영상 장면을 보내는 중'}… 몇 분 걸릴 수 있어요
                  </div>
                  <div className="video-bar">
                    <div style={{ width: pct(job?.progress ?? 0) }} />
                  </div>
                </div>
              ) : (
                result && (
                  <div className="fields" style={{ gap: 12 }}>
                    {result.cloud?.count > 0 && (
                      <div className="seg seg-sm" role="group" aria-label="결과 보기" style={{ alignSelf: 'flex-start' }}>
                        <button type="button" className={view === 'plan' ? 'on' : ''} onClick={() => setView('plan')}>
                          평면
                        </button>
                        <button type="button" className={view === '3d' ? 'on' : ''} onClick={() => setView('3d')}>
                          실제 교실 3D
                        </button>
                      </div>
                    )}
                    {view === '3d' && result.cloud?.count > 0 ? (
                      <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
                        <RoomCloud result={result} />
                      </Suspense>
                    ) : (
                      <FloorPlan
                        widthM={result.room.w}
                        depthM={result.room.d}
                        seats={seats}
                        deskWM={result.desk.w}
                        deskDM={result.desk.d}
                        sensors={placements}
                        sensorNodes={sensorNodes}
                      />
                    )}
                    {sensorNodes.length > 0 && (
                      <div className="fields" style={{ gap: 4 }}>
                        <p className="card-label" style={{ margin: 0 }}>
                          센서 위치 (센서 시트){' '}
                          <span className={`badge ${placements.length ? 'badge-green' : 'badge-orange'}`}>
                            {placements.length} / {sensorNodes.length} 찾음
                          </span>
                        </p>
                        <div style={{ fontSize: 13, lineHeight: 1.8 }}>
                          {sensorNodes.map((n) => {
                            const s = result.sensors?.find((x) => x.id === n.sensorNodeId);
                            return (
                              <div key={n.sensorNodeId} className="kv" style={{ padding: '2px 0' }}>
                                <b>{n.name}</b>
                                <span className="muted" style={{ fontSize: 12 }}>
                                  {s
                                    ? `${s.x.toFixed(2)}, ${s.y.toFixed(2)} m · 높이 ${s.h.toFixed(2)} m · 장면 ${s.detections}장`
                                    : '못 찾음 · 기본 위치(모서리)로 두고 배치 편집에서 옮겨요'}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                    <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                      크기 기준 {SCALE_SOURCE[result.video.scale.source]} · 촬영 높이 {result.video.camera_height.toFixed(1)} m · 걸은 범위{' '}
                      {result.video.path_m.toFixed(1)} m
                    </p>
                    {result.warnings.map((w) => (
                      <p key={w} className="warn-box">
                        {w}
                      </p>
                    ))}
                    {result.preview && <img className="video-preview" src={result.preview} alt="영상 분석 평면도 · 빨간 선은 걸은 경로, 초록 선은 칠판" />}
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
              책상 규격 <span>상판 기준 · 크기 기준이 돼요</span>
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
              <li>휴대폰을 가로로 가슴 높이에 들고, 바닥과 책상이 함께 보이게</li>
              <li>
                <b>제자리에서 돌지 말고</b> 벽을 따라 천천히 한 바퀴 걷기 (30초~1분)
              </li>
              <li>네 모서리와 칠판이 한 번씩 화면에 들어오게</li>
              <li>
                센서 받침 시트가 깔려 있으면 크기가 더 정확해져요. 시트 옆을 지날 때 <b>1~2 m 거리에서 비스듬하지 않게
                내려다보며 3~4초 멈추기</b> (실제 크기로 인쇄, 반사·가림 없이, 떨어진 곳에 여러 장이면 더 좋아요)
              </li>
            </ol>
            <p className="muted" style={{ fontSize: 12, margin: '8px 0 0' }}>
              결과의 크기 기준이 ‘센서 시트’가 아니면 시트를 못 찾은 거예요. 시트 가까이에서 더 오래 멈춰 다시 찍어 주세요.
            </p>
          </section>

          <section className="card fields" style={{ gap: 8 }}>
            <p className="card-label" style={{ margin: 0 }}>
              다른 방법
            </p>
            <Link to="/setup/room/photo" className="btn btn-sm">
              사진으로 등록하기
            </Link>
            <Link to="/setup/room" className="btn btn-sm">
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
    </Page>
  );
}
