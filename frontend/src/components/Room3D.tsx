import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { RoomLayout, SensorNode, SensorPlacement, WallSegment, Zone } from '../api';
import { CEILING_H, CHAIR_D, CHAIR_W, DESK_H, seatParts } from '../lib/grid';

interface Props {
  widthM: number;
  depthM: number;
  layout: RoomLayout;
  sensors?: SensorPlacement[];
  sensorNodes?: SensorNode[];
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
};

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

function buildRoom(props: Props): THREE.Group {
  const { widthM: W, depthM: D, layout, sensors = [], sensorNodes = [] } = props;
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

  // 칠판: 2D 평면도처럼 앞쪽 벽 가운데
  const board = box(W * 0.4, 1.1, 0.03, COLOR.board);
  board.position.copy(at(W / 2, WALL_T, 1.5));
  room.add(board);

  for (const z of layout.zones) {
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
  for (const s of layout.seats) {
    const { rad, desk, chair } = seatParts(s, deskD);
    const deskG = new THREE.Group();
    const top = box(deskW, 0.03, deskD, COLOR.desk);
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
  }

  return room;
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
 */
export function Room3D(props: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const viewRef = useRef<(v: View) => void>(() => {});
  const [view, setView] = useState<View>('angle');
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
    const room = buildRoom(props);
    scene.add(room);

    const span = Math.max(props.widthM, props.depthM);
    const camera = new THREE.PerspectiveCamera(42, 1, 0.05, 200);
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

    const resize = () => {
      const w = host.clientWidth;
      const h = host.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      if (!touched) viewRef.current(current);
    };
    resize();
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
      renderer.render(scene, camera);
      frame = requestAnimationFrame(loop);
    };
    loop();

    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
      controls.dispose();
      dispose(scene);
      renderer.dispose();
      renderer.domElement.remove();
    };
    // 배치 데이터가 바뀔 때만 장면을 다시 만든다
  }, [JSON.stringify([props.widthM, props.depthM, props.layout, props.sensors, props.sensorNodes?.map((n) => n.status)])]);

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
        </div>
      )}
    </div>
  );
}
