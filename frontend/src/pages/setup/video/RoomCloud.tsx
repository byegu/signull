import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { LayoutDeskObject, VideoLayoutResult } from '../../../api/layout';
import { decodeCloud, sortByHeight } from '../../../lib/video/cloud';

/** 기본으로 이 높이(m) 위 점은 자른다: 카메라 쪽 벽·천장이 교실 안(책상·바닥)을 가리지 않게 */
const CUT_H = 1.3;

const COLOR = { seat: 0x2f6fdb, extra: 0x9aa0aa, board: 0x2e8b57, path: 0xe5484d, room: 0x5b6070 };

const isDesk = (o: { type: string }): o is LayoutDeskObject => o.type === 'desk';

/** 책상 윤곽 상자 (교실 좌표 x·y·각도 → 장면). 장면 좌표는 3D 교실 보기와 같다: (x - w/2, 높이, y - d/2) */
function deskBox(x: number, y: number, angleDeg: number, size: { w: number; d: number; h: number }, w: number, d: number, color: number) {
  const box = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(size.w, size.h, size.d)),
    new THREE.LineBasicMaterial({ color }),
  );
  box.position.set(x - w / 2, size.h / 2, y - d / 2);
  // 교실 각도는 x → y(뒤쪽) 방향이 + → 장면에서는 y 축 둘레 음의 회전
  box.rotation.y = -THREE.MathUtils.degToRad(angleDeg);
  return box;
}

function line(points: THREE.Vector3[], color: number, width = 1) {
  return new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), new THREE.LineBasicMaterial({ color, linewidth: width }));
}

/**
 * 영상 분석 결과 확인용 실제 교실 3D: 영상으로 재구성한 색 있는 점군 위에 좌석 책상(파랑), 좌석에서 뺀 책상(회색),
 * 칠판(초록), 걸은 경로(빨강), 교실 테두리를 겹쳐 그린다. 휴대폰 영상 재구성이라 벽·바닥에 빈 곳과 잡음이 있다.
 */
export function RoomCloud({ result }: { result: VideoLayoutResult }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [pointSize, setPointSize] = useState(2);
  const [cut, setCut] = useState(true);
  const sizeRef = useRef<(px: number) => void>(() => {});
  const cutRef = useRef<(on: boolean) => void>(() => {});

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
    renderer.setClearColor(0x1b1e24);
    host.appendChild(renderer.domElement);

    const { w, d, h } = result.room;
    const scene = new THREE.Scene();
    const cloud = sortByHeight(decodeCloud(result.cloud, w, d));
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(cloud.positions, 3));
    geo.setAttribute('color', new THREE.BufferAttribute(cloud.colors, 3));
    const mat = new THREE.PointsMaterial({ size: 2, sizeAttenuation: false, vertexColors: true });
    scene.add(new THREE.Points(geo, mat));
    sizeRef.current = (px) => {
      mat.size = px;
    };
    cutRef.current = (on) => geo.setDrawRange(0, on ? cloud.below(CUT_H) : cloud.count);
    cutRef.current(true);

    // 교실 바닥 테두리
    const c = [
      [0, 0],
      [w, 0],
      [w, d],
      [0, d],
      [0, 0],
    ].map(([x, y]) => new THREE.Vector3(x - w / 2, 0.01, y - d / 2));
    scene.add(line(c, COLOR.room));
    const size = result.desk;
    for (const o of result.twin.objects.filter(isDesk)) scene.add(deskBox(o.pose.x, o.pose.y, o.pose.yaw_deg, size, w, d, COLOR.seat));
    for (const e of result.extra_desks ?? []) scene.add(deskBox(e.x, e.y, e.angle, size, w, d, COLOR.extra));
    const board = result.cloud.board;
    if (board) {
      // 칠판: 앞 벽에 붙은 얇은 판 (폭 3 m, 높이 0.9~2.0 m). 선은 1px 라 잘 안 보여 면으로 그린다
      const plate = new THREE.Mesh(
        new THREE.BoxGeometry(3, 1.1, 0.04),
        new THREE.MeshBasicMaterial({ color: COLOR.board, transparent: true, opacity: 0.8 }),
      );
      plate.position.set(board[0] - w / 2, 1.45, board[1] - d / 2);
      scene.add(plate);
    }
    if (result.cloud.path.length > 1) {
      scene.add(line(result.cloud.path.map(([x, y, z]) => new THREE.Vector3(x - w / 2, z, y - d / 2)), COLOR.path));
    }

    // 교실 뒤쪽 위에서 칠판을 바라본다
    const camera = new THREE.PerspectiveCamera(45, 1, 0.05, 200);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    const span = Math.max(w, d);
    controls.maxDistance = span * 4;
    controls.target.set(0, 0.4, 0);
    camera.position.set(span * 0.15, Math.max(h, span * 0.75), d / 2 + span * 0.55);
    controls.update();

    const resize = () => {
      const cw = host.clientWidth;
      const ch = host.clientHeight;
      if (!cw || !ch) return;
      renderer.setSize(cw, ch);
      camera.aspect = cw / ch;
      camera.updateProjectionMatrix();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(host);

    let frame = 0;
    const loop = () => {
      controls.update();
      renderer.render(scene, camera);
      frame = requestAnimationFrame(loop);
    };
    loop();

    return () => {
      cancelAnimationFrame(frame);
      ro.disconnect();
      controls.dispose();
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        (Array.isArray(m.material) ? m.material : [m.material]).forEach((x) => x?.dispose());
      });
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [result]);

  useEffect(() => sizeRef.current(pointSize), [pointSize]);
  useEffect(() => cutRef.current(cut), [cut, result]);

  return (
    <div className="fields" style={{ gap: 8 }}>
      <div className="room3d" ref={hostRef}>
        {error ? (
          <p className="center-msg">{error}</p>
        ) : (
          <div className="room3d-views" role="group" aria-label="3D 보기 설정">
            <button type="button" className={cut ? 'on' : ''} onClick={() => setCut((v) => !v)} title={`${CUT_H} m 위 점(벽 위쪽·천장)을 숨겨 교실 안이 보이게`}>
              {CUT_H} m 위 자르기
            </button>
            {[1, 2, 3].map((px) => (
              <button key={px} type="button" className={pointSize === px ? 'on' : ''} onClick={() => setPointSize(px)}>
                점 {['작게', '보통', '크게'][px - 1]}
              </button>
            ))}
          </div>
        )}
      </div>
      <p className="muted" style={{ fontSize: 12, margin: 0 }}>
        영상으로 재구성한 실제 교실 · 점 {result.cloud.count.toLocaleString()}개 · 파랑 좌석 책상 · 회색 좌석에서 뺀 책상 · 초록 칠판 · 빨강
        걸은 경로 · 끌어서 돌리기, 휠로 확대
      </p>
    </div>
  );
}
