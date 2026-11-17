package com.signull.service.sensor;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/**
 * 저장된 센서 연결 상태를 응답 시점 기준으로 다시 판정합니다(LR-11, S15P31B104-213).
 * <p>현장 노트북이 {@code PUT /api/v1/rooms/{roomId}/sensor-heartbeats}로 보낸 상태는 {@code SensorHeartbeatService}가 그대로 저장하므로,
 * 노트북 프로그램이 죽으면 마지막 {@code ONLINE}이 계속 남습니다. 이 클래스는 조회 응답에서만 {@code last_seen_at}(서버 수신 시각)이
 * {@code signull.sensor.heartbeat-stale}보다 오래된 {@code ONLINE}·{@code DELAYED}를 {@code OFFLINE}으로 내립니다.
 * <p>저장값은 바꾸지 않습니다. 배치 작업 없이 조회마다 같은 기준으로 계산하므로 재시작·작업 지연과 무관하고, 노트북이 다시 보고하면 바로 저장 상태로 돌아갑니다.
 * {@code UNKNOWN}(한 번도 보고 없음)과 {@code OFFLINE}은 그대로 둡니다.
 * <p>준비 증거의 신선도({@code control.heartbeat-max-age})와는 별개 값입니다.
 */
@Component
public class SensorLiveness {
    private final Clock clock;
    private final Duration stale;

    /**
     * @param clock 서버 시각(UTC)
     * @param stale 마지막 서버 수신 뒤 이 시간이 지나면 OFFLINE으로 응답합니다. 양수여야 합니다
     */
    SensorLiveness(Clock clock,@Value("${signull.sensor.heartbeat-stale:PT15S}") Duration stale) {
        if(stale==null||stale.isNegative()||stale.isZero()) throw new IllegalStateException("signull.sensor.heartbeat-stale must be positive");
        this.clock=clock;this.stale=stale;
    }

    /**
     * 응답에 쓸 연결 상태를 돌려줍니다.
     * @param stored {@code sensor_node.status} 저장값
     * @param lastSeenAt {@code sensor_node.last_seen_at}. 없으면 수신 기록이 없는 것으로 봅니다
     * @return {@code ONLINE}·{@code DELAYED}인데 마지막 수신이 없거나 임계 시간보다 오래되면 {@code OFFLINE}, 그 밖에는 저장값
     */
    public String status(String stored,Instant lastSeenAt) {
        if(!"ONLINE".equals(stored)&&!"DELAYED".equals(stored)) return stored;
        if(lastSeenAt==null||lastSeenAt.isBefore(clock.instant().minus(stale))) return "OFFLINE";
        return stored;
    }
}
