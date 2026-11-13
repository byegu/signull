import type { SensorNode, SensorPlacement } from '../api/types';
import { SENSOR_LEGEND, silentSensorCount } from '../lib/sensorTone';

/** 평면도 아래 범례: 센서 연결 상태와 신호 표시 (S15P31B104-206). 모양은 평면도 센서·신호와 같다 */
export function SensorLegend() {
  return (
    <ul className="sensor-legend" aria-label="평면도 범례">
      {SENSOR_LEGEND.map((item) => (
        <li key={item.tone}>
          <LegendMark tone={item.tone} />
          {item.label}
        </li>
      ))}
    </ul>
  );
}

interface SilentProps {
  sensors: Pick<SensorPlacement, 'sensorNodeId'>[];
  sensorNodes: SensorNode[];
}

/**
 * 평면도 위 경고 띠: 배치한 센서(제외 빼고)가 모두 응답 없을 때만 보인다 (S15P31B104-206).
 * 탐지가 멈춘 상태라 평면도와 같이 눈에 들어오게 위에 둔다. 이때 평면도는 센서마다 "응답 없음"을 달지 않는다.
 * 빨강은 신호 전용이라 호박색 경고 색을 쓴다.
 */
export function SilentSensorBanner({ sensors, sensorNodes }: SilentProps) {
  const silent = silentSensorCount(sensors, sensorNodes);
  if (silent === null) return null;
  return (
    <div className="sensor-silent-banner" role="status">
      <LegendMark tone="offline" />
      <p>
        <strong>센서 {silent}개 모두 응답 없음</strong>
        <span>탐지가 멈춰 있어요. 센서 전원과 수집기 연결을 확인해 주세요.</span>
      </p>
    </div>
  );
}

function LegendMark({ tone }: { tone: string }) {
  return (
    <svg viewBox="-1 -1 2 2" width="14" height="14" aria-hidden="true" className={`sensor-legend-mark tone-${tone}`}>
      {tone === 'hit' ? (
        <circle className="legend-hit" r="0.6" />
      ) : (
        <>
          <circle className="legend-ring" r="0.85" />
          <circle className="legend-dot" r="0.38" />
        </>
      )}
    </svg>
  );
}
