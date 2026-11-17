import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { RoomCloud, RoomLayout, SensorNode, SensorPlacement, WallSegment, Zone } from '../api';
import { SENSOR_TONE_COLOR, sensorTone } from '../lib/sensorTone';
import { CEILING_H, CHAIR_D, CHAIR_W, DESK_H, seatParts } from '../lib/grid';
import { decodeCloud, dropSparse, sortByHeight } from '../lib/video/cloud';
import { visibleZones } from '../lib/zones';
import type { FloorHit } from './FloorPlan';

interface Props {
  widthM: number;
  depthM: number;
  layout: RoomLayout;
  sensors?: SensorPlacement[];
  sensorNodes?: SensorNode[];
  /** 영상 등록으로 재구성한 실제 교실 점군. 있으면 모형 뒤에 배경으로 깐다 */
  cloud?: RoomCloud | null;
  /** 처음에 점군을 켤지 (검수 화면은 켜고, 홈·대시보드는 끈다) */
  cloudOn?: boolean;
  /** 좌석이 아닌 책상(좌석에서 뺀 책상·좌석으로 못 넣은 후보). 회색 점선 상자로 그린다 (교실 좌표 m, 책상 가운데) */
  extraDesks?: { xM: number; yM: number; rotDeg: number }[];
  /** 영상을 찍으며 걸은 경로 [x, y, 높이] m. 있으면 켜고 끄는 버튼이 생긴다 (처음엔 끔) */
  path?: [number, number, number][];
  /** 2D 평면도와 같은 탐지 표시: 위험 좌석(책상 빨강)·의심 좌석(책상 주황)과 신호 위치(바닥 원) */
  alertSeatIds?: Set<string>;
  suspectSeatIds?: Set<string>;
  hits?: FloorHit[];
}

type View = 'angle' | 'top';

const WALL_T = 0.1;
const COLOR = {
  floor: 0xf3f4f6,
  wall: 0xdfe1e6,
  wallEdge: 0x161b2e,
  door: 0xe8710a,
  window: 0x3b6fd8,
  board: 0x2f4a3a,
  desk: 0xd9c4a0,
  leg: 0x8a8d96,
  chair: 0x5b6b8c,
  fixed: 0xe5484d,
  obstacle: 0xb8bac0,
  collection: 0xe8710a,
  proctor: 0x1f9d55,
  sensor: 0x3b6fd8,
  offline: 0xe5484d,
  alert: 0xe5484d,
  suspect: 0xe8710a,
  extra: 0x8a8d96,
  path: 0xe5484d,
};

/** 점군에서 이 높이(m) 위는 그리지 않는다: 카메라 쪽 벽 윗부분·천장이 교실 안을 가리지 않게 */
const CLOUD_CUT_H = 1.6;

/** 교실 좌표(m, 원점 = 칠판 쪽 왼쪽 모서리) → 장면 좌표. 교실 가운데를 원점에, 높이는 y 축 */
const toScene = (w: number, d: number) => (x: number, y: number, z = 0) => new THREE.Vector3(x - w / 2, z, y - d / 2);

function box(w: number, h: number, d: number, color: number, opacity = 1) {
  const mesh = new THREE.Mesh(
    new THREE.BoxGeometry(w, h, d),
    new THREE.MeshStandardMaterial({ color, transparent: opacity < 1, opacity, depthWrite: opacity >= 1, roughness: 0.85 }),
  );
  return mesh;
}

function edges(mesh: THREE.Mesh, color: number, opacity = 1) {
  const line = new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry), new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity }));
  mesh.add(line);
  return mesh;
}

/** 캔버스 글자를 항상 화면을 향하는 스프라이트로 */
function label(text: string, color = '#161b2e', size = 0.32) {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 128;
  const ctx = canvas.getContext('2d')!;
  ctx.font = "700 64px Pretendard, 'Noto Sans KR', sans-serif";
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineWidth = 12;
  ctx.strokeStyle = 'rgba(255,255,255,.9)';
  ctx.strokeText(text, 128, 64);
  ctx.fillStyle = color;
  ctx.fillText(text, 128, 64);
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(canvas), depthTest: false }));
  sprite.scale.set(size * 2, size, 1);
  sprite.renderOrder = 10;
  return sprite;
}

/** 벽 위 구역(문·창문)의 선분. 2D 평면도와 같은 규칙: 긴 쪽 방향 */
function zoneSegment(z: Zone): WallSegment {
  const horizontal = z.wM >= z.hM;
  return horizontal
    ? { x1: z.xM, y1: z.yM + z.hM / 2, x2: z.xM + z.wM, y2: z.yM + z.hM / 2 }
    : { x1: z.xM + z.wM / 2, y1: z.yM, x2: z.xM + z.wM / 2, y2: z.yM + z.hM };
}

/**
 * 선분을 따라 세운 판 (벽·문·창문).
 * userData.outward 에 교실 가운데에서 판 쪽으로 향하는 방향을 넣어 두고, 카메라 쪽 판은 숨긴다 (모형 집처럼)
 */
function panel(seg: WallSegment, bottom: number, height: number, thickness: number, color: number, opacity: number, at: ReturnType<typeof toScene>) {
  const len = Math.hypot(seg.x2 - seg.x1, seg.y2 - seg.y1);
  const mesh = box(len, height, thickness, color, opacity);
  mesh.position.copy(at((seg.x1 + seg.x2) / 2, (seg.y1 + seg.y2) / 2, bottom + height / 2));
  mesh.rotation.y = -Math.atan2(seg.y2 - seg.y1, seg.x2 - seg.x1);
  mesh.userData.outward = new THREE.Vector2(mesh.position.x, mesh.position.z).normalize();
  return mesh;
}

/** 이 값보다 카메라 쪽을 향한 벽·문·창문은 숨긴다 */
const CUTAWAY = 0.45;

/** 교실 모형과, 탐지 표시 때 색을 바꿀 좌석별 책상 상판 */
function buildRoom(props: Props): { room: THREE.Group; deskTops: Map<string, THREE.Mesh> } {
  const { widthM: W, depthM: D, layout, sensors = [], sensorNodes = [], cloud } = props;
  const H = layout.heightM ?? CEILING_H;
  const deskH = layout.deskHM ?? DESK_H;
  const { deskWM: deskW, deskDM: deskD } = layout;
  const at = toScene(W, D);
  const room = new THREE.Group();

  // 바닥 + 0.5m 격자
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(W, D), new THREE.MeshStandardMaterial({ color: COLOR.floor, roughness: 1 }));
  floor.rotation.x = -Math.PI / 2;
  room.add(floor);
  const gridPts: THREE.Vector3[] = [];
  for (let x = 0.5; x < W; x += 0.5) gridPts.push(at(x, 0, 0.002), at(x, D, 0.002));
  for (let y = 0.5; y < D; y += 0.5) gridPts.push(at(0, y, 0.002), at(W, y, 0.002));
  room.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(gridPts), new THREE.LineBasicMaterial({ color: 0xdfe2e7 })));

  // 벽: 반투명으로 세워 안이 보이게, 윤곽선은 진하게
  const walls: WallSegment[] = layout.walls.length
    ? layout.walls
    : [
        { x1: 0, y1: 0, x2: W, y2: 0 },
        { x1: W, y1: 0, x2: W, y2: D },
        { x1: W, y1: D, x2: 0, y2: D },
        { x1: 0, y1: D, x2: 0, y2: 0 },
      ];
  for (const w of walls) room.add(edges(panel(w, 0, H, WALL_T, COLOR.wall, 0.28, at), COLOR.wallEdge, 0.5));

  // 칠판: 영상에서 찾은 위치, 없으면 2D 평면도처럼 앞쪽 벽 가운데
  const board = box(cloud?.board ? 3 : W * 0.4, 1.1, 0.03, COLOR.board);
  board.position.copy(at(cloud?.board?.[0] ?? W / 2, WALL_T, 1.5));
  room.add(board);

  // 수거함·감독관 위치는 그리지 않는다 (lib/zones, S15P31B104-200)
  for (const z of visibleZones(layout.zones)) {
    if (z.zoneType === 'door' || z.zoneType === 'window') {
      const isDoor = z.zoneType === 'door';
      const height = z.heightM ?? (isDoor ? 2.1 : 1.2);
      const bottom = z.zM ?? (isDoor ? 0 : 0.9);
      room.add(panel(zoneSegment(z), bottom, height, WALL_T * 1.2, isDoor ? COLOR.door : COLOR.window, isDoor ? 0.9 : 0.25, at));
    } else if (z.zoneType === 'fixed' || z.zoneType === 'obstacle') {
      const fixed = z.zoneType === 'fixed';
      const height = z.heightM ?? (fixed ? 0.8 : 1.0);
      const mesh = box(z.wM, height, z.hM, fixed ? COLOR.fixed : COLOR.obstacle, fixed ? 0.1 : 0.85);
      mesh.position.copy(at(z.xM + z.wM / 2, z.yM + z.hM / 2, (z.zM ?? 0) + height / 2));
      room.add(edges(mesh, fixed ? COLOR.fixed : 0x8a8d96, 0.8));
    } else if (z.zoneType === 'collection' || z.zoneType === 'proctor') {
      const mesh = box(z.wM, 0.02, z.hM, z.zoneType === 'collection' ? COLOR.collection : COLOR.proctor, 0.35);
      mesh.position.copy(at(z.xM + z.wM / 2, z.yM + z.hM / 2, 0.01));
      room.add(mesh);
      const tag = label(z.zoneType === 'collection' ? '수거함' : '감독관', z.zoneType === 'collection' ? '#a5571b' : '#1f9d55', 0.24);
      tag.position.copy(at(z.xM + z.wM / 2, z.yM + z.hM / 2, 0.3));
      room.add(tag);
    }
  }

  // 좌석: 책상(상판 + 다리) + 뒤쪽 의자(방석 + 등받이). 좌석 각도로 함께 돌린다
  const legs = (group: THREE.Group, w: number, d: number, h: number) => {
    for (const [sx, sz] of [
      [-1, -1],
      [1, -1],
      [-1, 1],
      [1, 1],
    ]) {
      const leg = box(0.03, h, 0.03, COLOR.leg);
      leg.position.set(sx * (w / 2 - 0.04), h / 2, sz * (d / 2 - 0.04));
      group.add(leg);
    }
  };
  const deskTops = new Map<string, THREE.Mesh>();
  for (const s of layout.seats) {
    const { rad, desk, chair } = seatParts(s, deskD);
    const deskG = new THREE.Group();
    const top = box(deskW, 0.03, deskD, COLOR.desk);
    deskTops.set(s.seatId, top);
    top.position.y = deskH - 0.015;
    deskG.add(top);
    legs(deskG, deskW, deskD, deskH - 0.03);
    deskG.position.copy(at(...desk));
    deskG.rotation.y = -rad;
    room.add(deskG);

    const chairG = new THREE.Group();
    const seat = box(CHAIR_W, 0.04, CHAIR_D, COLOR.chair);
    seat.position.y = 0.44;
    chairG.add(seat);
    const back = box(CHAIR_W, 0.38, 0.03, COLOR.chair);
    back.position.set(0, 0.44 + 0.21, CHAIR_D / 2 - 0.015);
    chairG.add(back);
    legs(chairG, CHAIR_W, CHAIR_D, 0.42);
    chairG.position.copy(at(...chair));
    chairG.rotation.y = -rad;
    room.add(chairG);

    const tag = label(s.label);
    tag.position.copy(at(...desk, deskH + 0.25));
    room.add(tag);
  }

  // 센서: 설치 높이의 구 + 바닥까지 점선
  const nodeById = new Map(sensorNodes.map((n) => [n.sensorNodeId, n]));
  for (const p of sensors) {
    const node = nodeById.get(p.sensorNodeId);
    const color = node && node.status !== 'online' ? COLOR.offline : COLOR.sensor;
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.08, 20, 14), new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.25 }));
    ball.position.copy(at(p.posXM, p.posYM, p.heightM));
    room.add(ball);
    const pole = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([at(p.posXM, p.posYM, 0), at(p.posXM, p.posYM, p.heightM)]),
      new THREE.LineDashedMaterial({ color, dashSize: 0.08, gapSize: 0.06 }),
    );
    pole.computeLineDistances();
    room.add(pole);
    const tag = label(node?.name ?? `S${p.anchorNo}`, node && node.status !== 'online' ? '#e5484d' : '#3b6fd8', 0.26);
    tag.position.copy(at(p.posXM, p.posYM, p.heightM + 0.25));
    room.add(tag);
    // 연결 상태별 색을 2D 평면도와 맞춘다: 빨강은 신호에만 쓰고, 연결 중·지연은 주황, 응답 없음·제외는 흐린 회색 (S15P31B104-206)
    const tone = sensorTone(node);
    if (tone && tone !== 'online') {
      const hex = SENSOR_TONE_COLOR[tone];
      ball.material.color.set(hex);
      ball.material.emissive.set(hex);
      pole.material.color.set(hex);
      if (tone !== 'waiting') {
        ball.material.transparent = true;
        ball.material.opacity = 0.55;
      }
      // 이름표 캔버스가 좁아 상태 문구는 붙이지 않고 색만 바꾼다
      const recolored = label(node?.name ?? `S${p.anchorNo}`, hex, 0.26);
      tag.material.map?.dispose();
      tag.material.map = recolored.material.map;
      tag.material.needsUpdate = true;
      recolored.material.dispose();
    }
  }

  // 좌석이 아닌 책상: 좌석 책상과 같은 크기의 회색 점선 상자 (실제 좌석인데 빠졌는지 검수할 때 본다)
  for (const e of props.extraDesks ?? []) {
    const outline = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(deskW, deskH, deskD)),
      new THREE.LineDashedMaterial({ color: COLOR.extra, dashSize: 0.05, gapSize: 0.04 }),
    );
    outline.computeLineDistances();
    outline.position.copy(at(e.xM, e.yM, deskH / 2));
    outline.rotation.y = -THREE.MathUtils.degToRad(e.rotDeg);
    room.add(outline);
  }

  return { room, deskTops };
}

/** 바닥 점으로 보는 높이(m). 바닥은 면으로 그리므로 이 아래 점은 그리지 않는다 (바닥 평면 맞춤 오차를 넉넉히) */
const FLOOR_H = 0.06;
/** 카메라 가까이 가도 점이 이보다 크게(px, 화면 배율 1 기준) 그려지지 않게 한다 */
const MAX_POINT_PX = 6;

/**
 * 점군: 잡음 점을 빼고 높이순으로 늘어놓아 바닥 위 ~ CLOUD_CUT_H 아래 점만 그린다 (책상·벽 점).
 * 점은 둥글게, 거리에 따라 작아지게, 가까워도 MAX_POINT_PX 를 넘지 않게
 */
function buildCloud(cloud: RoomCloud, W: number, D: number): THREE.Points {
  const c = sortByHeight(dropSparse(decodeCloud(cloud, W, D), W, D));
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(c.positions, 3));
  geo.setAttribute('color', new THREE.BufferAttribute(c.colors, 3));
  const start = c.below(FLOOR_H);
  geo.setDrawRange(start, Math.max(0, c.below(CLOUD_CUT_H) - start));
  const dot = document.createElement('canvas');
  dot.width = dot.height = 64;
  const g = dot.getContext('2d')!;
  g.arc(32, 32, 30, 0, Math.PI * 2);
  g.fillStyle = '#fff';
  g.fill();
  const mat = new THREE.PointsMaterial({ size: 0.06, sizeAttenuation: true, vertexColors: true, map: new THREE.CanvasTexture(dot), alphaTest: 0.5, transparent: true, opacity: 0.75 });
  const maxPx = { value: MAX_POINT_PX * Math.min(window.devicePixelRatio, 2) };
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.maxPx = maxPx;
    shader.vertexShader = shader.vertexShader
      .replace('void main() {', 'uniform float maxPx;\nvoid main() {')
      .replace('#include <fog_vertex>', 'gl_PointSize = min(gl_PointSize, maxPx);\n#include <fog_vertex>');
  };
  return new THREE.Points(geo, mat);
}

/** 탐지 신호 위치: 바닥의 반투명 원 + 퍼지는 고리 + 번호 (2D 평면도의 hit 와 같은 반지름 0.5 m) */
function hitMarker(h: FloorHit, at: ReturnType<typeof toScene>) {
  const g = new THREE.Group();
  // 바닥 점군·책상에 묻히지 않게 깊이 검사 없이 맨 위에 그린다
  // 감독관이 확인한 신호(quiet)는 회색으로 멈춰 있다
  const flat = { color: h.quiet ? 0x9aa1b1 : h.suspect ? COLOR.suspect : COLOR.alert, transparent: true, side: THREE.DoubleSide, depthTest: false, depthWrite: false };
  const disk = new THREE.Mesh(new THREE.CircleGeometry(0.5, 48), new THREE.MeshBasicMaterial({ ...flat, opacity: 0.28 }));
  // 2D 평면도처럼 두 고리가 반 박자 어긋나게 원 밖으로 퍼진다 (pulse = 시작 위상)
  const rings = (h.quiet ? [] : [0, 0.5]).map((phase) => {
    const ring = new THREE.Mesh(new THREE.RingGeometry(0.44, 0.5, 64), new THREE.MeshBasicMaterial({ ...flat, opacity: 0.9 }));
    ring.userData.pulse = phase;
    return ring;
  });
  for (const m of [disk, ...rings]) {
    m.rotation.x = -Math.PI / 2;
    m.renderOrder = 5;
    g.add(m);
  }
  g.position.copy(at(h.xM, h.yM, 0.015));
  const tag = label(String(h.no), h.quiet ? '#9aa1b1' : h.suspect ? '#e8710a' : '#e5484d', 0.32);
  tag.position.y = 1.3;
  g.add(tag);
  return g;
}

/**
 * EDL(Eye-Dome Lighting): 깊이가 갑자기 바뀌는 곳(물체 테두리)을 어둡게 칠해 점군에 입체감을 준다.
 * 장면을 깊이와 함께 render target 에 그린 뒤 화면 크기 사각형 하나로 음영을 입힌다
 */
function edlPass(camera: THREE.PerspectiveCamera) {
  const target = new THREE.WebGLRenderTarget(1, 1, { samples: 4, type: THREE.HalfFloatType, depthTexture: new THREE.DepthTexture(1, 1, THREE.FloatType) });
  const material = new THREE.ShaderMaterial({
    uniforms: {
      tColor: { value: target.texture },
      tDepth: { value: target.depthTexture },
      near: { value: camera.near },
      far: { value: camera.far },
      px: { value: new THREE.Vector2() },
    },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
    fragmentShader: `
      uniform sampler2D tColor, tDepth;
      uniform float near, far;
      uniform vec2 px;
      varying vec2 vUv;
      float logZ(vec2 uv) {
        float d = texture2D(tDepth, uv).x;
        return log2(d >= 1.0 ? far : near * far / (far - d * (far - near)));
      }
      void main() {
        // 배경은 음영을 넣지 않는다 (넣으면 점마다 검은 테두리가 생긴다)
        if (texture2D(tDepth, vUv).x >= 1.0) {
          gl_FragColor = vec4(texture2D(tColor, vUv).rgb, 1.0);
          #include <colorspace_fragment>
          return;
        }
        float z = logZ(vUv);
        float s = 0.0;
        for (int i = 0; i < 8; i++) {
          float a = float(i) * 0.785398;
          s += max(0.0, z - logZ(vUv + vec2(cos(a), sin(a)) * px * 1.6));
        }
        gl_FragColor = vec4(texture2D(tColor, vUv).rgb * max(exp(-s * 25.0), 0.6), 1.0);
        #include <colorspace_fragment>
      }`,
    depthTest: false,
    depthWrite: false,
  });
  const scene = new THREE.Scene();
  scene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), material));
  const camera2 = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  return {
    setSize(w: number, h: number) {
      target.setSize(w, h);
      material.uniforms.px.value.set(1 / w, 1 / h);
    },
    render(renderer: THREE.WebGLRenderer, main: THREE.Scene) {
      renderer.setRenderTarget(target);
      renderer.render(main, camera);
      renderer.setRenderTarget(null);
      renderer.render(scene, camera2);
    },
    dispose() {
      target.depthTexture?.dispose();
      target.dispose();
      dispose(scene);
    },
  };
}

function dispose(obj: THREE.Object3D) {
  obj.traverse((o) => {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    const mats = Array.isArray(m.material) ? m.material : m.material ? [m.material] : [];
    for (const mat of mats) {
      (mat as THREE.SpriteMaterial).map?.dispose();
      mat.dispose();
    }
  });
}

/**
 * 고사실 3D 보기 (Three.js). 2D 평면도와 같은 배치 데이터로 벽·문·창문·좌석(책상+의자)·고정 구역·장애물·센서를 세운다.
 * 높이는 스캔 실측값을 쓰고, 예전 배치처럼 값이 없으면 표준 높이로 그린다.
 * 영상으로 등록한 교실은 실제 교실 점군을 배경으로 깔고(하이브리드), 탐지 표시는 장면을 다시 만들지 않고 바꾼다.
 */
export function Room3D(props: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<(v: View) => void>(() => {});
  const cloudRef = useRef<(on: boolean) => void>(() => {});
  const pathRef = useRef<(on: boolean) => void>(() => {});
  const overlayRef = useRef<(alerts: Set<string> | undefined, hits: FloorHit[] | undefined, suspects?: Set<string>) => void>(() => {});
  const latest = useRef(props);
  latest.current = props;
  // 장면을 다시 만들 때(3D 를 연 뒤 점군이 늦게 도착할 때 등) 보던 시점을 이어 쓴다 (S15P31B104-206)
  const keptCamera = useRef<{ pos: THREE.Vector3; target: THREE.Vector3; view: View; touched: boolean } | null>(null);
  const [view, setView] = useState<View>('angle');
  // 평소에는 모형만 깔끔하게 보이고, "실제 교실"을 켜면 점군을 깐다
  const [showCloud, setShowCloud] = useState(!!props.cloudOn);
  const [showPath, setShowPath] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const host = hostRef.current!;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true });
    } catch {
      setError('이 브라우저에서는 3D를 그릴 수 없어요 (WebGL 미지원)');
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0xf7f8fa);
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    scene.add(new THREE.HemisphereLight(0xffffff, 0xcfd3db, 1.6));
    const sun = new THREE.DirectionalLight(0xffffff, 1.4);
    sun.position.set(4, 10, 6);
    scene.add(sun);
    const { room, deskTops } = buildRoom(props);
    scene.add(room);

    const span = Math.max(props.widthM, props.depthM);
    const camera = new THREE.PerspectiveCamera(42, 1, 0.05, 200);

    // 실제 교실 점군 + 윤곽 음영. 점군을 끄면 음영 없이 모형만 그린다
    const points = props.cloud?.count ? buildCloud(props.cloud, props.widthM, props.depthM) : null;
    const edl = points ? edlPass(camera) : null;
    if (points) scene.add(points);
    cloudRef.current = (on) => {
      if (points) points.visible = on;
    };
    cloudRef.current(showCloud);

    // 걸은 경로 (영상 등록 결과 확인용)
    const at = toScene(props.widthM, props.depthM);
    const pathLine = props.path && props.path.length > 1
      ? new THREE.Line(new THREE.BufferGeometry().setFromPoints(props.path.map(([x, y, z]) => at(x, y, z))), new THREE.LineBasicMaterial({ color: COLOR.path }))
      : null;
    if (pathLine) scene.add(pathLine);
    pathRef.current = (on) => {
      if (pathLine) pathLine.visible = on;
    };
    pathRef.current(showPath);

    // 탐지 표시: 의심 좌석 책상 상판 색과 신호 위치 원
    const overlay = new THREE.Group();
    scene.add(overlay);
    overlayRef.current = (alerts, hits = [], suspects) => {
      deskTops.forEach((top, seatId) => {
        const mat = top.material as THREE.MeshStandardMaterial;
        const level = alerts?.has(seatId) ? 'alert' : suspects?.has(seatId) ? 'suspect' : null;
        mat.color.setHex(level ? COLOR[level] : COLOR.desk);
        mat.emissive.setHex(level === 'alert' ? 0x5a1416 : level === 'suspect' ? 0x5a2c04 : 0x000000);
      });
      dispose(overlay);
      overlay.clear();
      for (const h of hits) overlay.add(hitMarker(h, at));
    };
    overlayRef.current(latest.current.alertSeatIds, latest.current.hits, latest.current.suspectSeatIds);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.maxPolarAngle = Math.PI / 2 - 0.05;
    controls.minDistance = 2;
    controls.maxDistance = span * 5;

    // 비스듬히: 교실 뒤쪽 위에서 칠판을 바라본다 / 위에서: 칠판이 화면 위쪽
    /**
     * 시점 맞추기. 교실을 감싸는 구가 화면 안에 다 들어오는 거리로 카메라를 둔다.
     * 칸이 세로로 길면 가로 화각이 좁아지니 둘 중 좁은 쪽 기준.
     * 위에서 볼 때는 화각을 좁히고 멀리서 봐서 벽이 바깥으로 기울어 보이지 않게 한다
     */
    let current: View = 'angle';
    let touched = false;
    const radius = Math.hypot(props.widthM, props.depthM, props.layout.heightM ?? CEILING_H) / 2;
    viewRef.current = (v) => {
      current = v;
      touched = false;
      camera.fov = v === 'angle' ? 40 : 22;
      camera.updateProjectionMatrix();
      const vHalf = THREE.MathUtils.degToRad(camera.fov / 2);
      const hHalf = Math.atan(Math.tan(vHalf) * camera.aspect);
      const dist = (radius / Math.sin(Math.min(vHalf, hHalf))) * (v === 'angle' ? 0.8 : 0.78);
      const dir = v === 'angle' ? new THREE.Vector3(0.2, 1.05, 0.95).normalize() : new THREE.Vector3(0, 1, 0.0005);
      controls.target.set(0, 0.3, 0);
      camera.position.copy(dir.multiplyScalar(dist)).add(controls.target);
      controls.update();
    };
    // 사용자가 돌리거나 확대한 뒤에는 칸 크기가 바뀌어도 시점을 건드리지 않는다
    controls.addEventListener('start', () => (touched = true));
    // 다시 만든 장면이면 고른 보기(비스듬히·위에서)를 이어 쓴다
    const kept = keptCamera.current;
    if (kept) current = kept.view;

    const resize = () => {
      const w = host.clientWidth;
      const h = host.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      edl?.setSize(w * renderer.getPixelRatio(), h * renderer.getPixelRatio());
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      if (!touched) viewRef.current(current);
    };
    resize();
    // 사용자가 돌리거나 확대해 둔 시점이면 그 자리로 돌려놓는다
    if (kept?.touched) {
      camera.position.copy(kept.pos);
      controls.target.copy(kept.target);
      controls.update();
      touched = true;
    }
    const ro = new ResizeObserver(resize);
    ro.observe(host);

    const cutaways = room.children.filter((o) => o.userData.outward);
    const eye = new THREE.Vector2();
    let frame = 0;
    const loop = () => {
      controls.update();
      // 위에서 볼 때는 다 보이고, 비스듬히 볼 때는 카메라 쪽 벽이 사라진다
      eye.set(camera.position.x, camera.position.z);
      const tilt = eye.length() / Math.max(camera.position.length(), 1e-6);
      eye.normalize();
      for (const o of cutaways) o.visible = tilt < 0.3 || (o.userData.outward as THREE.Vector2).dot(eye) < CUTAWAY;
      // 신호 위치 고리는 2초마다 점에서 원 밖(1.8배)까지 퍼지며 옅어진다 (2D 평면도와 같은 박자)
      const now = performance.now() / 2000;
      overlay.traverse((o) => {
        if (typeof o.userData.pulse !== 'number') return;
        const t = (now + o.userData.pulse) % 1;
        o.scale.set(0.3 + t * 1.5, 0.3 + t * 1.5, 1);
        ((o as THREE.Mesh).material as THREE.MeshBasicMaterial).opacity = 0.9 * (1 - t);
      });
      if (edl && points?.visible) edl.render(renderer, scene);
      else renderer.render(scene, camera);
      frame = requestAnimationFrame(loop);
    };
    loop();

    return () => {
      keptCamera.current = { pos: camera.position.clone(), target: controls.target.clone(), view: current, touched };
      cancelAnimationFrame(frame);
      ro.disconnect();
      controls.dispose();
      edl?.dispose();
      dispose(scene);
      renderer.dispose();
      renderer.domElement.remove();
    };
    // 배치 데이터나 점군이 바뀔 때만 장면을 다시 만든다 (점군은 커서 문자열로 비교하지 않는다)
  }, [JSON.stringify([props.widthM, props.depthM, props.layout, props.sensors, props.sensorNodes?.map((n) => n.status), props.extraDesks, props.path]), props.cloud]);

  // 탐지 표시는 장면을 그대로 두고 색과 원만 바꾼다
  useEffect(
    () => overlayRef.current(props.alertSeatIds, props.hits, props.suspectSeatIds),
    [JSON.stringify([[...(props.alertSeatIds ?? [])], [...(props.suspectSeatIds ?? [])], props.hits])],
  );
  useEffect(() => cloudRef.current(showCloud), [showCloud]);
  useEffect(() => pathRef.current(showPath), [showPath]);

  return (
    <div className="room3d" ref={hostRef}>
      {error ? (
        <p className="center-msg">{error}</p>
      ) : (
        <div className="room3d-views" role="group" aria-label="3D 보기 방향">
          {(
            [
              ['angle', '비스듬히'],
              ['top', '위에서'],
            ] as const
          ).map(([v, text]) => (
            <button
              key={v}
              type="button"
              className={view === v ? 'on' : ''}
              onClick={() => {
                setView(v);
                viewRef.current(v);
              }}
            >
              {text}
            </button>
          ))}
          {!!props.cloud?.count && (
            <button type="button" className={showCloud ? 'on' : ''} onClick={() => setShowCloud((v) => !v)} title="영상으로 재구성한 실제 교실 점을 모형 뒤에 깔기">
              실제 교실
            </button>
          )}
          {(props.path?.length ?? 0) > 1 && (
            <button type="button" className={showPath ? 'on' : ''} onClick={() => setShowPath((v) => !v)} title="영상을 찍으며 걸은 경로">
              걸은 경로
            </button>
          )}
        </div>
      )}
    </div>
  );
}
