import { lazy, Suspense, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api, type RoomLayout } from '../../../api';
import type { VideoLayoutResult } from '../../../api/layout';
import { SERVICE_API, getServerVideoRoomId, hasServiceToken, isServerProctor, loadProctorWorkspace, saveSensorPlacements, saveServerRoom } from '../../../api/service';
import { useToast } from '../../../app/toastContext';
import { useAuth } from '../../../app/authContext';
import { useConfirm } from '../../../components/ConfirmDialog';
import { FloorPlan } from '../../../components/FloorPlan';
import { Page } from '../../../components/Shell';
import { Modal } from '../../../components/ui';
import { SetupSteps } from '../../../components/SetupSteps';
import { CEILING_H, DESK_D, DESK_H, DESK_W } from '../../../lib/grid';
import { MAX_COLS, MAX_ROWS, photoSeats, seatTemplate, toScanLayoutInput } from '../../../lib/photo/toLayout';
import { useAsync } from '../../../lib/useAsync';
import { MAX_SECONDS, MIN_SECONDS } from '../../../lib/video/frames';
import { foundPlacements, installNo, videoSensors } from '../../../lib/video/sensors';
import { roomSizeError } from '../../../lib/video/inputs';
import { useVideoWorkflow } from '../../../app/videoWorkflow';
import { MAX_VIDEO_MB } from '../../../lib/video/workflow';
import '../photo/photo.css';
import './video.css';

// three.js 는 3D 보기를 열 때만 받는다
const Room3D = lazy(() => import('../../../components/Room3D').then((m) => ({ default: m.Room3D })));

const SCALE_SOURCE: Record<VideoLayoutResult['video']['scale']['source'], string> = {
  marker: '센서 시트',
  desk_height: '책상 높이',
  room: '교실 실측',
  model: '모델 추정',
};

/** 숫자 칸: 비우면 null. 입력 중인 "0." 같은 글자는 그대로 둔다 */
const num = (t: string) => (t.trim() === '' || !(Number(t) > 0) ? null : Number(t));

/**
 * B-04 고사실 등록 — 휴대폰 영상으로 등록하기.
 * 교실 둘레를 걸으며 찍은 영상에서 브라우저가 프레임을 뽑아 보내면, 분석 서버(ai/layout-api, POST /video)가
 * 책상을 추적하고 카메라 위치·깊이를 구해 실제 위치(m)를 계산한다. 바닥 기준점은 찍지 않는다.
 * 확정은 사진 등록과 같은 api.importScanLayout 으로 하므로 배치 편집 이후 단계는 그대로 이어진다.
 */
export function VideoImportPage() {
  const [params] = useSearchParams();
  const roomId = params.get('room') || undefined;
  return <VideoImport key={roomId ?? 'default'} selectedRoomId={roomId} />;
}
function VideoImport({ selectedRoomId }: { selectedRoomId?: string }) {
  const navigate = useNavigate();
  const toast = useToast();
  const { user } = useAuth();
  const managed = isServerProctor(user);
  const home = useAsync(() => managed ? loadProctorWorkspace(selectedRoomId) : api.getHome());
  const { confirm, dialog } = useConfirm();
  const { workflow, state } = useVideoWorkflow();
  const { clip, frames, extracting, thumbs, room, desk, grid, name, job, analyzing, error, result, analyzedInputs } = state;
  const setRoom = (value: typeof room | ((v: typeof room) => typeof room)) => workflow.set('room', value);
  const setDesk = (value: typeof desk | ((v: typeof desk) => typeof desk)) => workflow.set('desk', value);
  const setGrid = (value: typeof grid | ((v: typeof grid) => typeof grid)) => workflow.set('grid', value);
  const setName = (value: string) => workflow.set('name', value);
  const [over, setOver] = useState(false);
  const [replaceOpen, setReplaceOpen] = useState(false);
  const busy = state.saving;
  const [scopeReady, setScopeReady] = useState(false);
  const [scopeError, setScopeError] = useState<string | null>(null);
  const [view, setView] = useState<'plan' | '3d'>('plan');
  const message = useRef<HTMLParagraphElement>(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  // 복귀할 때 배정을 다시 확인한다. 변경된 방에 지난 영상/결과가 넘어가지 않게 한다.
  useEffect(() => {
    if (!home.data) return;
    let active = true;
    const homeData = home.data;
    const scope = (managed || SERVICE_API) && hasServiceToken()
      ? getServerVideoRoomId(undefined, managed ? selectedRoomId : undefined).then((id) => 'server:' + id)
      : Promise.resolve('mock:' + homeData.exam?.examId + ':' + (homeData.room?.examRoomId ?? 'new'));
    void scope.then(async (id) => {
      if (!active) return;
      const previous = workflow.getSnapshot();
      if (managed && previous.roomScope && previous.roomScope !== id && (previous.clip || previous.result)
        && !(await confirm({ title: '고사실을 바꿀까요?', message: '고사실을 바꾸면 현재 영상 작업과 결과가 초기화됩니다.', confirmLabel: '고사실 바꾸기', danger: true }))) {
        if (!active) return;
        setScopeError('고사실 변경을 취소했어요. 메뉴의 진행 중인 영상으로 돌아가거나 다시 확인해 주세요.');
        return;
      }
      // 확인 창을 기다리는 사이 화면이 바뀌었으면 묶지 않는다
      if (!active) return;
      workflow.bindRoom(id);
      if (!workflow.getSnapshot().name) workflow.set('name', homeData.room?.name || '교육장 A');
      setScopeReady(true);
    }).catch((err: unknown) => {
      if (active) {
        setScopeError(workflow.handleScopeFailure(err));
      }
    });
    return () => { active = false; };
  }, [home.data, workflow, confirm]);

  const roomW = num(room.w);
  const roomD = num(room.d);
  // 교실 가로·세로는 둘 다 넣거나 둘 다 비운다 (비우면 영상으로 추정)
  const roomOk = (roomW !== null) === (roomD !== null);
  // 3~30 m (저장 단계·분석 서버와 같다). 둘 중 하나만 넣은 경우는 위 roomOk 안내가 띄운다
  const roomRangeError = roomOk ? roomSizeError(roomW, roomD) : null;
  const tpl = seatTemplate(grid.rows, grid.cols, grid.pairs);
  const tplError = 'error' in tpl ? tpl.error : null;
  // 분석에 들어가는 값 그대로의 요약. 결과를 만든 값과 다를 때만 "다시 분석" 안내 (값을 넣었다 지워 원래대로면 안내도 사라진다)
  const inputKey = JSON.stringify([roomW, roomD, num(room.h), num(desk.w), num(desk.d), num(desk.h), grid.rows, grid.cols, grid.pairs]);
  const stale = Boolean(result) && (analyzedInputs !== null ? inputKey !== analyzedInputs : state.stale);
  // 접힌 입력 카드에 보이는 요약. 넣은 값만 적는다
  const optionSummary = [
    grid.rows && grid.cols ? `${grid.rows}행 × ${grid.cols}석` : '',
    roomW !== null && roomD !== null ? `교실 ${roomW} × ${roomD} m` : '',
    desk.w || desk.d || desk.h ? '책상 규격 입력' : '',
  ].filter(Boolean).join(' · ');
  const canAnalyze = scopeReady && !!frames && roomOk && !roomRangeError && !tplError && !analyzing && !extracting && !busy;
  const seats = useMemo(() => (result ? photoSeats(result) : []), [result]);
  // 이미 저장된 배치가 있을 때만 버튼이 "바꾸기"가 되고 바꾸기 확인 창을 띄운다.
  // 서버 계정은 등록 전에도 빈 배치(버전 0)가 오므로 버전 1 이상만 기존 배치로 본다 (목업은 저장하면 1부터)
  const existingSeats = home.data?.layout && home.data.layout.versionNo > 0 ? home.data.layout.seats.length : null;
  // 센서 시트로 찾은 센서 (시트 번호 = 센서 설치 번호). 평면도에는 찾은 시트를 등록 센서와 관계없이 모두 그린다
  const sensorNodes = home.data?.sensors ?? [];
  const markerSensors = useMemo(() => (result ? videoSensors(result) : []), [result]);
  const placements = useMemo(() => foundPlacements(markerSensors), [markerSensors]);
  // 설치 번호별 줄. 한 시트에 BLE·와이파이 센서를 함께 두면 한 줄에 같이 보인다. 번호 없는 센서는 1000번대 줄
  const sensorRows = useMemo(() => {
    const noOf = (n: (typeof sensorNodes)[number]) => installNo(n.name) ?? n.sensorNodeId;
    const numbers = [...new Set([...markerSensors.map((s) => s.sensorNodeId), ...sensorNodes.map(noOf)])].sort((a, b) => a - b);
    return numbers.map((no) => {
      const nodes = sensorNodes.filter((n) => noOf(n) === no);
      return { no, sheet: markerSensors.find((s) => s.sensorNodeId === no) ?? null, node: nodes[0] ?? null, name: nodes.map((n) => n.name).join(' · ') };
    });
  }, [markerSensors, sensorNodes]);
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
  const changed = () => workflow.set('stale', true);
  const { pickFile, removeClip, cancelAnalysis } = workflow;

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (scopeReady) void pickFile(e.dataTransfer.files[0]);
  };

  const analyze = () => {
    if (!canAnalyze || !frames) return;
    workflow.set('analyzedInputs', inputKey);
    void workflow.analyze({
      frames: frames.frames,
      keyframes: frames.keyframes,
      room: { w: roomW, d: roomD, h: num(room.h) ?? CEILING_H },
      desk: { w: num(desk.w) ?? DESK_W, d: num(desk.d) ?? DESK_D, h: num(desk.h) ?? DESK_H },
      template: 'template' in tpl ? tpl.template : null,
    });
  };

  const confirmLayout = async (replaceConfirmed = false) => {
    if (!result || !scopeReady || workflow.getSnapshot().saving) return;
    const scope = state.roomScope;
    // 이미 배치가 있으면 바꾸기 전에 모달로 한 번 더 묻는다
    if (existingSeats !== null && !replaceConfirmed) {
      setReplaceOpen(true);
      return;
    }
    let unlinked: number[] = [];
    const saved = await workflow.save(async (signal) => {
      // 점군은 홈·대시보드 3D 배경으로 같이 저장한다 (걸은 경로는 확인용이라 뺀다)
      const { count, positions, colors, board } = result.cloud ?? {};
      const cloud = count ? { count, positions: positions!, colors: colors!, board: board ?? null } : undefined;
      const input = { ...toScanLayoutInput(result, name, markerSensors), cloud };
      // 서버로 로그인한 감독관이면 배정 고사실에도 저장한다 (개발 서버 감독관 로그인)
      if (scope?.startsWith('server:')) {
        const roomId = scope.slice('server:'.length);
        await saveServerRoom(input, roomId, signal);
        // 배치를 저장한 뒤 찾은 시트 위치를 같은 번호의 등록 센서에 저장한다. 연결할 센서가 없는 시트는 안내만 한다
        unlinked = (await saveSensorPlacements(roomId, markerSensors, input, signal)).missing;
      }
      signal.throwIfAborted();
      if (!managed) await api.importScanLayout(input);
    });
    if (saved && unlinked.length) {
      toast.show({
        title: '센서 연결이 필요해요',
        description: `시트 ${unlinked.join('·')}번은 이 고사실에 같은 번호(S${unlinked[0]} 등)의 센서가 등록돼 있지 않아 위치를 저장하지 못했어요. 본부에 센서 등록을 요청해 주세요.`,
        level: 'suspect',
        durationMs: 10000,
      });
    }
    if (mounted.current) {
      setReplaceOpen(false);
      if (saved) navigate(managed && scope?.startsWith('server:') ? `/setup/layout?room=${encodeURIComponent(scope.slice('server:'.length))}` : '/setup/layout');
    }
  };

  // 칸 하나에 대한 오류는 그 칸 아래에 띄우고, 여기에는 지금 할 일만 적는다
  // 영상을 올리기 전에는 꺼진 분석 버튼 옆에 이유만 짧게 적는다 (S15P31B104-215)
  const status = !clip
    ? '영상을 올리면 배치 분석을 할 수 있어요'
    : extracting
      ? '영상에서 장면을 고르는 중이에요'
      : !frames
        ? '다른 영상을 올려 주세요'
        : analyzing
          ? '배치를 분석하는 중이에요'
          // 분석 버튼이 꺼져 있으면 왜 꺼졌는지 먼저 알려 준다 (S15P31B104-215)
          : !result && !scopeReady
            ? '고사실 정보를 확인하는 중이에요'
          : !result && (!roomOk || roomRangeError)
            ? '교실 크기를 확인해 주세요 · 가로·세로를 둘 다 적거나 둘 다 비워 두세요'
          : !result && tplError
            ? '좌석 배치(행·열)를 확인해 주세요'
          : !result
            ? '영상이 준비됐어요 · 배치 분석을 눌러 주세요'
            : stale
              ? '입력값이 바뀌었어요 · 다시 분석해야 반영돼요'
              : existingSeats !== null
                ? `저장하면 지금 배치(${existingSeats}석)가 이 결과로 바뀌어요`
                : '좌석은 다음 화면에서 고칠 수 있어요';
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
        {/* 준비 → 자세 → 걷는 법 → 담을 곳 → 센서 순서. 한 줄에 할 일 하나, 끝은 ~요 로 맞춘다 */}
        <ol className="guide">
          <li>빈 교실에서 불을 켜고 의자를 넣어요.</li>
          <li>가슴 높이에서 가로로, 바닥과 책상이 보이게 들어요.</li>
          <li>제자리에서 돌지 말고 벽을 따라 천천히 걸어요.</li>
          <li>네 모서리와 칠판이 한 번씩 보이게 해요.</li>
          {/* 센서 위치는 받침의 마커로 찾는다. 접사는 재구성 깊이가 틀려 크기가 어긋나므로(분석 서버가 그 값을 버림) 선 채로 주변 책상과 같이 담는다 */}
          <li>센서를 놓았다면 가까이 가거나 확대하지 말고, 선 채로 주변 책상과 함께 보이게 지나가요.</li>
        </ol>
      </div>
    </div>
  );

  if (!scopeReady) return (
    <Page crumbs={['감독관', '영상으로 등록']}>
      <p role={scopeError || home.error ? 'alert' : 'status'}>{scopeError || home.error || '배정 고사실을 확인하는 중…'}</p>
      {(scopeError || home.error) && <button className="btn" disabled={home.loading} onClick={() => { setScopeError(null); void home.reload(); }}>다시 확인</button>}
    </Page>
  );

  return (
    <Page crumbs={['감독관', '영상으로 등록']} className={`video-import-page ${result ? 'has-result' : ''}`}>
      {dialog}
      <header className="setup-heading video-heading">
        {/* 지금 묶음(고사실 등록)의 단계만 제목 위에. 시험 준비 03~05 는 홈처럼 다음 묶음으로 둔다 */}
        <SetupSteps current="room" />
        <h1>영상으로 고사실 등록</h1>
        <p>
          {managed && home.data?.room?.name ? `${home.data.room.name} · ` : ''}교실 영상을 분석해 좌석 배치를 준비해요.
        </p>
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
            {/* 제목은 주제, 소개는 필요한 영상, 버튼은 행동, 보조 설명은 다른 방법만 말해 같은 안내를 반복하지 않는다 */}
            <h2>교실 영상</h2>
            {!clip && <p className="video-upload-intro">빈 교실을 벽을 따라 한 바퀴 걸으며 30초~1분 동안 찍어 올려 주세요.</p>}
            {/* 찍기 전에 읽는 안내라 소개 문장 바로 아래, 영상 칸보다 먼저 둔다 */}
            <details className="video-guide-more">
              <summary>{clip ? '촬영 가이드 다시 보기' : '촬영 가이드 보기'}</summary>
              {guide}
            </details>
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
                        disabled={analyzing || busy}
                        onChange={(e) => {
                          pickFile(e.target.files?.[0]);
                          e.target.value = '';
                        }}
                      />
                    </label>
                    <button type="button" className="btn btn-sm" disabled={analyzing || busy} onClick={removeClip}>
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
                <span className="btn video-select-button">영상 선택</span>
                <span className="video-drop-desc">또는 영상 파일을 이곳에 끌어다 놓아도 돼요.</span>
                {/* 권장 길이는 위 소개 문장에, 여기는 올릴 수 있는 범위만 */}
                <span className="video-drop-spec">
                  MP4 · MOV · {MIN_SECONDS}초~{MAX_SECONDS / 60}분까지 · {MAX_VIDEO_MB / 1024}GB 이하
                </span>
              </label>
            )}
          </section>

          {(analyzing || result) && (
            <section className="card">
              <p className="card-label">
                {analyzing ? '영상을 분석하고 있어요' : '분석 결과'}
                {result && (
                  <span>
                    교실 {result.room.w.toFixed(1)} × {result.room.d.toFixed(1)} m{result.room_estimated ? ' (추정)' : ' (실측)'} · 좌석 {seats.length}
                  </span>
                )}
              </p>
              {analyzing ? (
                <div className="fields" style={{ gap: 8 }}>
                  <div className="photo-busy">
                    {/* 마지막 배치 계산은 CPU 작업이라 90%대에서 오래 머문다. 멈춘 게 아니라고 알려 준다 */}
                    <span className="photo-spin" /> {job?.step || '영상 장면을 보내는 중'}… {(job?.progress ?? 0) >= 0.9 ? '마지막 단계는 시간이 더 걸려요' : '몇 분 걸릴 수 있어요'}
                  </div>
                  <div className="video-bar">
                    <div style={{ width: pct(job?.progress ?? 0) }} />
                  </div>
                  {/* 분석이 시작된 뒤에만 필요한 안내라 여기에 둔다 */}
                  <p className="video-session-note">다른 메뉴로 이동해도 분석은 계속돼요. 새로고침하거나 탭을 닫으면 멈춰요.</p>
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
                    {sensorRows.length > 0 && (
                      <div className="fields" style={{ gap: 4 }}>
                        <p className="card-label" style={{ margin: 0 }}>
                          센서 위치 (센서 시트){' '}
                          <span className={`badge ${placements.length ? 'badge-green' : 'badge-orange'}`}>
                            시트 {placements.length}개 찾음
                          </span>
                        </p>
                        <div style={{ fontSize: 13, lineHeight: 1.8 }}>
                          {sensorRows.map(({ no, sheet, node, name }) => (
                            <div key={no} className="kv" style={{ padding: '2px 0' }}>
                              <b>{name || `시트 ${no}`}</b>
                              <span className="muted" style={{ fontSize: 12 }}>
                                {no >= 1000
                                  ? '라벨에 설치 번호(S1~S6)가 없어 시트와 연결할 수 없어요'
                                  : sheet && node
                                    ? '찾음 · 평면도에 표시했어요'
                                    : sheet
                                      ? managed
                                        ? `찾음 · 이 고사실에 S${no} 센서가 등록돼 있지 않아 위치를 저장하지 못해요`
                                        : '찾음 · 평면도에 표시했어요'
                                      : managed
                                        ? '못 찾음 · 저장된 위치를 그대로 둬요'
                                        : '못 찾음 · 기본 위치(모서리·벽 가운데)로 두고 배치 편집에서 옮겨요'}
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                    <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                      크기 기준 {SCALE_SOURCE[result.video.scale.source]}
                      {/* 결과를 보고 나서야 쓸모 있는 안내라 촬영 가이드에서 여기로 옮겼다 */}
                      {/* 시트를 찾았지만 책상 높이와 너무 달라 버린 경우는 서버 경고(주변 책상이 보이게 찍기)만 보인다 */}
                      {result.video.scale.source !== 'marker' && !result.video.markers &&
                        ' · 센서 시트를 깔고 찍었다면 시트를 못 찾은 거예요. 선 채로 시트 쪽을 천천히 지나가며 다시 찍어 주세요.'}
                    </p>
                    {result.warnings.map((w) => (
                      <p key={w} className="warn-box">
                        {w}
                      </p>
                    ))}
                    {/* 분석 확인용 그림(걸은 경로·찾은 책상 전체)은 좌석 평면도와 개수가 달라 헷갈리고 길어서 접어 둔다 */}
                    {result.preview && (
                      <details className="video-guide-more video-analysis-detail">
                        <summary>분석 상세 보기</summary>
                        <img className="video-preview" src={result.preview} alt="영상 분석 평면도 · 빨간 선은 걸은 경로, 초록 선은 칠판, 파란 사각형은 찾은 책상 전체" />
                      </details>
                    )}
                  </div>
                )
              )}
            </section>
          )}
        </div>

        <div className="fields video-column">
          {/* 결과를 본 뒤에도 값을 고쳐 다시 분석할 수 있게 결과 화면에서도 남겨 둔다 */}
          <section className="card video-options">
            {/* 카드 전체가 펼치기 버튼. 접혀 있어도 넣은 값이 보여야 분석에 쓰이는 줄 안다 */}
            <details>
              <summary>
                <span className="video-options-title">
                  좌석 수 · 교실 크기 <span className="badge badge-gray">선택</span>
                </span>
                <span className="video-options-value">{optionSummary || '비우면 영상에서 찾아요'}</span>
              </summary>
              <fieldset disabled={analyzing || busy}>
                <div className="fields video-option-group">
                  <p className="card-label">
                    좌석 배치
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
                    교실 크기 <span>높이를 비우면 {CEILING_H} m</span>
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
          {/* 좌석 수·교실 크기는 분석 결과 머리에 있다. 서버 감독관은 본부가 정한 이름을 쓰므로(저장하지 않음) 이름 칸을 두지 않는다 */}
          {result && !managed && (
            <section className="card video-result-info">
              <label className="field">
                고사실 이름
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="교육장 A" />
              </label>
            </section>
          )}
        </div>

      {/* 버튼 줄은 왼쪽 열 아래 칸에 둔다. 오른쪽 입력 카드를 펼쳐도 버튼이 밀려 내려가지 않는다.
          분석 중에는 진행·취소가 분석 카드에 모여 있어 숨긴다 (같은 안내 반복·누를 수 없는 버튼·도중 방법 바꾸기 방지) */}
      {!analyzing && (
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
                {busy ? '만드는 중…' : existingSeats !== null ? `${seats.length}석 배치로 바꾸기 →` : `${seats.length}석으로 배치 확인 →`}
              </button>
            </>
          ) : (
            <button type="button" className="btn btn-primary" disabled={!canAnalyze} onClick={analyze}>
              {analyzing ? '분석 중…' : error && frames ? '다시 분석' : '배치 분석'}
            </button>
          )}
        </div>
      </div>
      )}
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
