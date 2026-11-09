import type { LayoutResult, VideoLayoutResult } from '../layout';
import type { RoomCloud, RoomLayout } from '../types';
import { scanLayout } from '../../lib/grid';
import { toScanLayoutInput } from '../../lib/photo/toLayout';
import { videoSensors } from '../../lib/video/sensors';
import result from './fixtures/room103.json';

/**
 * 실제 103호 영상(103_test_4.MOV, 2026-11-06)을 영상 분석 서버(ai/layout-api /api/video)로 모델링한 결과.
 * 교실 크기는 실측 없이 추정한 값이다. 영상 등록 확정과 같은 변환(toScanLayoutInput → scanLayout)을 거친다.
 * 목업 화면(본부·리포트)의 예시 고사실로 쓴다. 감독관 사전 세팅은 여전히 빈 상태에서 등록부터 시작한다.
 */
export function room103(): { widthM: number; depthM: number; layout: RoomLayout } {
  const r = result as unknown as LayoutResult & Pick<VideoLayoutResult, 'sensors'>;
  const input = toScanLayoutInput(r, '103호', videoSensors(r));
  return { widthM: input.widthM, depthM: input.depthM, layout: scanLayout(input, [1, 2, 3, 4], 1) };
}

/** 같은 영상의 점군 (약 1 MB). 3D 를 열 때만 불러온다 */
export const room103Cloud = () => import('./fixtures/room103-cloud.json').then((m) => m.default as RoomCloud);
