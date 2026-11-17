package com.signull.service.sensor;

import static org.assertj.core.api.Assertions.*;

import java.time.*;
import org.junit.jupiter.api.Test;

class SensorLivenessTest {
    static final Instant NOW=Instant.parse("2026-11-17T01:00:00Z");
    final SensorLiveness liveness=new SensorLiveness(Clock.fixed(NOW,ZoneOffset.UTC),Duration.ofSeconds(15));

    @Test void staleOnlineOrDelayedIsReportedOffline() {
        assertThat(liveness.status("ONLINE",NOW.minusSeconds(16))).isEqualTo("OFFLINE");
        assertThat(liveness.status("DELAYED",NOW.minusSeconds(60))).isEqualTo("OFFLINE");
        assertThat(liveness.status("ONLINE",null)).isEqualTo("OFFLINE");
    }
    @Test void recentReportKeepsStoredStatus() {
        assertThat(liveness.status("ONLINE",NOW.minusSeconds(2))).isEqualTo("ONLINE");
        assertThat(liveness.status("DELAYED",NOW.minusSeconds(15))).isEqualTo("DELAYED");
    }
    @Test void unknownAndOfflineAreNeverRewritten() {
        assertThat(liveness.status("UNKNOWN",null)).isEqualTo("UNKNOWN");
        assertThat(liveness.status("UNKNOWN",NOW.minusSeconds(600))).isEqualTo("UNKNOWN");
        assertThat(liveness.status("OFFLINE",NOW)).isEqualTo("OFFLINE");
    }
    @Test void nonPositiveThresholdFailsStartup() {
        assertThatThrownBy(()->new SensorLiveness(Clock.systemUTC(),Duration.ZERO)).isInstanceOf(IllegalStateException.class);
    }
}
