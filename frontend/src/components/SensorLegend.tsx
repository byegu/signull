import type { SensorNode, SensorPlacement } from '../api/types';
import { SENSOR_LEGEND, silentSensorCount } from '../lib/sensorTone';

interface Props {
  /** 넘기면 센서가 모두 응답 없을 때 범례 아래 한 줄로 알린다 (평면도는 이때 센서마다 문구를 달지 않는다) */
  sensors?: Pick<SensorPlacement, 'sensorNodeId'>[];
  sensorNodes?: SensorNode[];
}

/** 평면도 아래 범례: 센서 연결 상태와 신호 표시 (S15P31B104-206). 모양은 평면도 센서·신호와 같다 */
export function SensorLegend({ sensors = [], sensorNodes = [] }: Props) {
  const silent = silentSensorCount(sensors, sensorNodes);
  return (
    <>
      <ul className="sensor-legend" aria-label="평면도 범례">
        {SENSOR_LEGEND.map((item) => (
          <li key={item.tone}>
            <LegendMark tone={item.tone} />
            {item.label}
          </li>
        ))}
      </ul>
      {silent !== null && (
        <p className="sensor-legend-note" role="status">
          <LegendMark tone="offline" />
          센서 {silent}개가 모두 응답이 없어요. 센서 전원과 수집기 연결을 확인해 주세요.
        </p>
      )}
    </>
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
