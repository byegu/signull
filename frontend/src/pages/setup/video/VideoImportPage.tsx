import { lazy, Suspense, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type RoomLayout } from '../../../api';
import { analyzeRoomVideo, type VideoJob, type VideoLayoutResult } from '../../../api/layout';
import { FloorPlan } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { Modal } from '../../../components/ui';
import { CEILING_H, DESK_D, DESK_H, DESK_W } from '../../../lib/grid';
import { MAX_COLS, MAX_ROWS, photoSeats, seatTemplate, toScanLayoutInput } from '../../../lib/photo/toLayout';
import { errorMessage, useAsync } from '../../../lib/useAsync';
import { extractFrames, MAX_SECONDS, MIN_SECONDS, type VideoFrames } from '../../../lib/video/frames';
import { foundPlacements, videoSensors } from '../../../lib/video/sensors';
import { ObjectUrls, roomSizeError } from '../../../lib/video/inputs';
import '../photo/photo.css';
import './video.css';

// three.js 는 3D 보기를 열 때만 받는다
const Room3D = lazy(() => import('../../../components/Room3D').then((m) => ({ default: m.Room3D })));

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
  const [replaceOpen, setReplaceOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<VideoLayoutResult | null>(null);
  const [view, setView] = useState<'plan' | '3d'>('plan');
  // 결과를 낸 뒤 입력값을 바꿨는지. 결과는 지우지 않고 다시 분석하라고만 알린다
  const [stale, setStale] = useState(false);
  const message = useRef<HTMLParagraphElement>(null);
  const extractor = useRef<AbortController | null>(null);
  const aborter = useRef<AbortController | null>(null);
  const urls = useRef(new ObjectUrls());

  useEffect(() => {
    if (home.data) setName((n) => n || home.data!.room?.name || '교육장 A');
  }, [home.data]);

  // 화면을 떠나면 프레임 뽑기·상태 묻기를 멈추고 미리보기 주소를 정리한다 (서버 작업은 30분 뒤 지워진다)
  useEffect(() => {
    const made = urls.current;
    return () => {
      extractor.current?.abort();
      aborter.current?.abort();
      made.revokeAll();
    };
  }, []);

  const objectUrl = (b: Blob) => urls.current.add(b);
  /** 영상을 바꾸거나 지우면 이전 영상·썸네일 주소를 바로 놓는다 (영상 주소가 원본 파일을 붙잡고 있다) */
  const dropPreviews = () => urls.current.revoke(clip?.url, ...thumbs);

  const roomW = num(room.w);
  const roomD = num(room.d);
  // 교실 가로·세로는 둘 다 넣거나 둘 다 비운다 (비우면 영상으로 추정)
  const roomOk = (roomW !== null) === (roomD !== null);
  // 3~30 m (저장 단계·분석 서버와 같다). 둘 중 하나만 넣은 경우는 위 roomOk 안내가 띄운다
  const roomRangeError = roomOk ? roomSizeError(roomW, roomD) : null;
  const tpl = seatTemplate(grid.rows, grid.cols, grid.pairs);
  const tplError = 'error' in tpl ? tpl.error : null;
  const canAnalyze = !!frames && roomOk && !roomRangeError && !tplError && !analyzing && !extracting;
  const seats = useMemo(() => (result ? photoSeats(result) : []), [result]);
  // 센서 시트로 찾은 센서 (마커 번호 = 센서 번호). 평면도에는 찾은 센서만 그린다
  const sensorNodes = home.data?.sensors ?? [];
  const markerSensors = useMemo(() => (result ? videoSensors(result) : []), [result]);
  const placements = useMemo(() => foundPlacements(markerSensors, sensorNodes), [markerSensors, sensorNodes]);
  // 확정 전 검수용 3D: 확정하면 홈에 보일 배치 그대로 + 좌석이 아닌 책상(뺀 책상·못 넣은 후보)
  const preview = useMemo(() => {
    if (!result) return null;
    const { deskWM, deskDM, deskHM, heightM, walls, seats: planSeats, zones } = toScanLayoutInput(result, '');
    const layout: RoomLayout = {
      deskWM,
      deskDM,
      deskHM,
      heightM,
      walls,
      seats: planSeats,
      zones,
      roomLayoutId: 0,
      versionNo: 0,
      source: 'scan',
      sensors: placements,
    };
    const extraDesks = [
      ...(result.extra_desks ?? []).map((e) => ({ xM: e.x, yM: e.y, rotDeg: e.angle })),
      ...(result.twin.unplaced_detections ?? []).map((u) => ({ xM: u.x, yM: u.y, rotDeg: 0 })),
    ];
    return { layout, extraDesks };
  }, [result, placements]);

  // 오류가 나면 화면 위 오류 줄이 보이게 올린다 (확정 버튼에서 난 오류 포함)
  useEffect(() => {
    if (error) message.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [error]);

  /** 크기·좌석 값을 바꾸면 이전 결과와 맞지 않는다. 몇 분 걸린 결과라 지우지 않고 표시만 한다 */
  const changed = () => setStale(true);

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
    dropPreviews();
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
    setError(null);
    dropPreviews();
    setClip(null);
    setFrames(null);
    setThumbs([]);
    setExtracting(null);
    setAnalyzing(false);
    setJob(null);
    setResult(null);
  };

  /** 분석 취소. 서버 작업도 같이 멈춘다 (analyzeRoomVideo 가 abort 때 cancel 을 보낸다) */
  const cancelAnalysis = () => {
    aborter.current?.abort();
    setAnalyzing(false);
    setJob(null);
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
      setStale(false);
    } catch (err) {
      if (!ctl.signal.aborted) setError(errorMessage(err));
    } finally {
      if (!ctl.signal.aborted) setAnalyzing(false);
    }
  };

  const confirmLayout = async (replaceConfirmed = false) => {
    if (!result) return;
    // 이미 배치가 있으면 바꾸기 전에 모달로 한 번 더 묻는다
    if (home.data?.layout && !replaceConfirmed) {
      setReplaceOpen(true);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // 점군은 홈·대시보드 3D 배경으로 같이 저장한다 (걸은 경로는 확인용이라 뺀다)
      const { count, positions, colors, board } = result.cloud ?? {};
      const cloud = count ? { count, positions: positions!, colors: colors!, board: board ?? null } : undefined;
      await api.importScanLayout({ ...toScanLayoutInput(result, name, markerSensors), cloud });
      navigate('/setup/layout');
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setReplaceOpen(false);
      setBusy(false);
    }
  };

  // 칸 하나에 대한 오류는 그 칸 아래에 띄우고, 여기에는 지금 할 일만 적는다
  const status = !clip
    ? '교실을 한 바퀴 돌며 찍은 영상을 올려 주세요'
    : extracting
      ? '영상에서 장면을 고르는 중이에요'
      : !frames
        ? '다른 영상을 올려 주세요'
        : analyzing
          ? '배치를 분석하는 중이에요 · 몇 분 걸릴 수 있어요'
          : !result
            ? '영상이 준비됐어요 · 배치 분석을 눌러 주세요'
            : stale
              ? '입력값이 바뀌었어요 · 다시 분석해야 반영돼요'
              : '결과를 확인하고 배치를 확정해 주세요';
  const pct = (v: number) => `${Math.round(Math.min(1, Math.max(0, v)) * 100)}%`;
  // 찍기 전에 봐야 하므로 영상 칸 위에 펼쳐 두고, 결과가 나오면 접어 둔다
  const guide = (
    <div className="video-guide-content">
      <div className="video-guide-layout">
        <figure className="video-route" aria-label="교실 벽을 따라 한 바퀴 걷는 촬영 경로">
          <div className="video-route-room">
            <span className="video-route-board">칠판</span>
            <div className="video-route-path" />
            <div className="video-route-desks">
              {Array.from({ length: 8 }, (_, i) => (
                <span key={i} />
              ))}
            </div>
            {/* 같은 그림이 반복되므로 읽지 않는다. 그림 전체 설명은 figure 의 aria-label */}
            {['tl', 'tr', 'bl', 'br'].map((corner) => (
              <img key={corner} className={corner} src="/images/video-marker.svg" width="8" height="8" alt="" />
            ))}
          </div>
          <figcaption>점선 · 걷는 경로</figcaption>
        </figure>
        {/* 준비 → 자세 → 걷는 법 → 담을 곳 → 시트 순서. 한 줄에 할 일 하나, 끝은 ~요 로 맞춘다 */}
        <ol className="guide">
          <li>빈 교실에서 불을 켜고 의자를 넣어요.</li>
          <li>가슴 높이에서 가로로, 바닥과 책상이 보이게 들어요.</li>
          <li>제자리에서 돌지 말고 벽을 따라 천천히 걸어요.</li>
          <li>네 모서리와 칠판이 한 번씩 보이게 해요.</li>
          <li>센서 받침 시트를 깔았다면 1~2m 떨어져 정면으로 내려다보며 3~4초 멈춰요.</li>
        </ol>
      </div>
      <p className="video-guide-note">
        센서 받침 시트는 선택이에요. 실제 크기로 인쇄하고, 반사되거나 가려지지 않게 놓아 주세요.
        <br />
        여러 장을 사용할 때는 서로 떨어진 곳에 놓아 주세요.
      </p>
    </div>
  );

  return (
    <Page crumbs={['감독관', '영상으로 등록']} className={`video-import-page ${result ? 'has-result' : ''}`}>
      <header className="video-heading">
        <h1>영상으로 고사실 등록</h1>
        <p>교실 영상을 분석해 좌석 배치를 준비해요.</p>
        <nav aria-label="준비 단계">01 영상 · 02 배치 · 03 센서 · 04 구역 · 05 기준선</nav>
      </header>
      {/* 위에는 오류만, 지금 할 일은 아래 버튼 줄에 적는다. 확정 버튼에서 난 오류도 보이게 위로 올린다 */}
      {error && (
        <p ref={message} className="video-error" role="alert">
          {error}
        </p>
      )}
      <div className="grid-main grid-scan video-import-grid">
        <div className="fields video-column">
          <section className="card video-upload-card">
            {result ? (
              <h2>교실 영상</h2>
            ) : (
              <>
                <div className="video-guide-head">
                  <h2>촬영 전 확인</h2>
                  <span>권장 촬영 시간 30초 ~ 1분</span>
                </div>
                <p className="video-example-label">촬영 예시</p>
                {guide}
              </>
            )}
            {clip ? (
              <div className="video-clip">
                <video className="video-player" src={clip.url} controls muted playsInline />
                <div className="video-side">
                  <span className="photo-name">{clip.file.name}</span>
                  {extracting ? (
                    <div className="fields video-progress">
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
                role="button"
                tabIndex={0}
                className={`photo-slot empty video-drop ${over ? 'over' : ''}`}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    e.currentTarget.querySelector('input')?.click();
                  }
                }}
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
                <b>교실 영상 선택</b>
                <span className="video-drop-desc">촬영한 영상을 선택하거나 여기에 끌어다 놓으세요.</span>
                <span className="btn video-select-button">영상 선택</span>
                <span className="video-drop-spec">
                  MP4 · MOV / {MIN_SECONDS}초~{MAX_SECONDS / 60}분 / {MAX_VIDEO_MB / 1024}GB 이하 · 원본 영상 대신 필요한 장면만 골라 보내요
                </span>
              </label>
            )}
            {!clip && <p className="video-transfer-note">휴대폰으로 촬영했다면 이 컴퓨터에 저장한 뒤 선택해 주세요.</p>}
            {result && (
              <details className="video-guide-more">
                <summary>촬영 가이드 다시 보기</summary>
                {guide}
              </details>
            )}
          </section>

          {(analyzing || result) && (
            <section className="card">
              <p className="card-label">
                {analyzing ? '영상을 분석하고 있어요' : '분석 결과를 확인해 주세요'}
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
                  <button type="button" className="btn btn-sm" style={{ alignSelf: 'flex-start' }} onClick={cancelAnalysis}>
                    분석 취소
                  </button>
                </div>
              ) : (
                result && (
                  <div className="fields" style={{ gap: 12 }}>
                    {stale && <p className="warn-box">입력값이 바뀌어 이 결과에는 아직 반영되지 않았어요. 다시 분석해 주세요.</p>}
                    {result.cloud?.count > 0 && (
                      <div className="seg seg-sm" role="group" aria-label="결과 보기" style={{ alignSelf: 'flex-start' }}>
                        <button type="button" className={view === 'plan' ? 'on' : ''} onClick={() => setView('plan')}>
                          평면
                        </button>
                        <button type="button" className={view === '3d' ? 'on' : ''} onClick={() => setView('3d')}>
                          3D
                        </button>
                      </div>
                    )}
                    {view === '3d' && preview && result.cloud?.count > 0 ? (
                      <Suspense fallback={<div className="room3d center-msg">3D 불러오는 중…</div>}>
                        <Room3D
                          widthM={result.room.w}
                          depthM={result.room.d}
                          layout={preview.layout}
                          sensors={placements}
                          sensorNodes={sensorNodes}
                          cloud={result.cloud}
                          cloudOn
                          extraDesks={preview.extraDesks}
                          path={result.cloud.path}
                        />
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
                                  {s ? '찾음 · 평면도에 표시했어요' : '못 찾음 · 기본 위치(모서리)로 두고 배치 편집에서 옮겨요'}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                    <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                      크기 기준 {SCALE_SOURCE[result.video.scale.source]}
                      {/* 결과를 보고 나서야 쓸모 있는 안내라 촬영 가이드에서 여기로 옮겼다 */}
                      {result.video.scale.source !== 'marker' &&
                        ' · 센서 시트를 깔고 찍었다면 시트를 못 찾은 거예요. 시트 가까이에서 더 오래 멈춰 다시 찍어 주세요.'}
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

        <div className="fields video-column">
          {/* 결과를 본 뒤에도 값을 고쳐 다시 분석할 수 있게 결과 화면에서도 남겨 둔다 */}
          <section className="card video-options">
            <h2>배치 정보 · 선택</h2>
            <p>모르면 입력하지 않고 진행할 수 있어요.</p>
            <details>
              <summary>좌석 수 · 교실 크기 입력하기</summary>
              <fieldset disabled={analyzing || busy}>
                <div className="fields video-option-group">
                  <p className="card-label">
                    좌석 배치 <span>선택 · 비우면 영상에서 찾아요</span>
                  </p>
                  <div className="photo-size video-option-pair">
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
                  </div>
                  {tplError && (grid.rows || grid.cols) && <p className="error-text video-field-error">{tplError}</p>}
                </div>

                <div className="fields video-option-group">
                  <p className="card-label">
                    교실 크기 <span>선택 · 비우면 영상으로 추정, 높이는 {CEILING_H} m</span>
                  </p>
                  <div className="photo-size">
                    {(['w', 'd', 'h'] as const).map((k) => (
                      <label key={k} className="field">
                        {{ w: '가로 m', d: '세로 m', h: '높이 m' }[k]}
                        <input
                          inputMode="decimal"
                          value={room[k]}
                          onChange={(e) => {
                            setRoom((r) => ({ ...r, [k]: e.target.value.replace(/[^0-9.]/g, '') }));
                            changed();
                          }}
                        />
                      </label>
                    ))}
                  </div>
                  {!roomOk && <p className="error-text video-field-error">가로·세로는 둘 다 넣거나 둘 다 비워 주세요</p>}
                  {roomRangeError && <p className="error-text video-field-error">{roomRangeError}</p>}
                  <p className="card-label">
                    책상 규격{' '}
                    <span>
                      상판 기준 · 비우면 {DESK_W} × {DESK_D} × {DESK_H} m
                    </span>
                  </p>
                  <div className="photo-size">
                    {(['w', 'd', 'h'] as const).map((k) => (
                      <label key={k} className="field">
                        {{ w: '폭 m', d: '깊이 m', h: '높이 m' }[k]}
                        <input
                          inputMode="decimal"
                          value={desk[k]}
                          onChange={(e) => {
                            setDesk((d) => ({ ...d, [k]: e.target.value.replace(/[^0-9.]/g, '') }));
                            changed();
                          }}
                        />
                      </label>
                    ))}
                  </div>
                </div>
              </fieldset>
            </details>
          </section>
          {result && (
            <section className="card video-result-info">
              <h2>확인할 내용</h2>
              <p>좌석 {seats.length}개를 찾았어요.</p>
              <p>교실 크기는 {result.room_estimated ? '영상에서 추정한 값' : '입력한 실측값'}이에요.</p>
              <p>좌석을 확인하고 필요하면 다음 화면에서 수정해 주세요.</p>
              <label className="field">
                고사실 이름
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="교육장 A" />
              </label>
            </section>
          )}
        </div>
      </div>

      <div className="actions">
        <p className="video-action-status" aria-live="polite">
          {status}
        </p>
        <div className="right">
          {/* 영상 분석이 메인, LiDAR 는 부가 기능이라 글자 링크로만 둔다 */}
          <Link to="/setup/room/lidar" className="link video-lidar-link">
            LiDAR로 측정
          </Link>
          {result ? (
            <>
              <button type="button" className={`btn ${stale ? 'btn-primary' : ''}`} disabled={busy || !canAnalyze} onClick={analyze}>
                다시 분석
              </button>
              {/* 입력값을 바꾼 뒤에는 화면의 결과와 확정될 배치가 달라지므로 다시 분석해야 확정할 수 있다 */}
              <button type="button" className={`btn ${stale ? '' : 'btn-primary'}`} disabled={busy || stale || seats.length === 0} onClick={() => void confirmLayout()}>
                {busy ? '만드는 중…' : `${seats.length}석으로 배치 확정 →`}
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-primary" disabled={!canAnalyze} onClick={analyze}>
              {analyzing ? '분석 중…' : error && frames ? '다시 분석' : '배치 분석'}
            </button>
          )}
        </div>
      </div>
      <Modal
        open={replaceOpen}
        title="기존 배치를 바꿀까요?"
        className="video-replace-modal"
        onClose={() => !busy && setReplaceOpen(false)}
        actions={
          <>
            <button type="button" className="btn" disabled={busy} onClick={() => setReplaceOpen(false)}>
              취소
            </button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void confirmLayout(true)}>
              {busy ? '저장 중…' : '배치 바꾸기'}
            </button>
          </>
        }
      >
        <p>현재 배치가 영상 분석 결과로 바뀌어요.</p>
        <p>
          수정한 좌석과 센서·구역 위치는
          <br />
          새 배치에서 다시 확인하고 설정해 주세요.
        </p>
      </Modal>
    </Page>
  );
}
