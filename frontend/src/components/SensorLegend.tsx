import { SENSOR_LEGEND } from '../lib/sensorTone';

/** 평면도 아래 범례: 센서 연결 상태와 신호 표시 (S15P31B104-206). 모양은 평면도 센서·신호와 같다 */
export function SensorLegend() {
  return (
    <ul className="sensor-legend" aria-label="평면도 범례">
      {SENSOR_LEGEND.map((item) => (
        <li key={item.tone}>
          <svg viewBox="-1 -1 2 2" width="14" height="14" aria-hidden="true" className={`sensor-legend-mark tone-${item.tone}`}>
            {item.tone === 'hit' ? (
              <circle className="legend-hit" r="0.6" />
            ) : (
              <>
                <circle className="legend-ring" r="0.85" />
                <circle className="legend-dot" r="0.38" />
              </>
            )}
          </svg>
          {item.label}
        </li>
      ))}
    </ul>
  );
}
