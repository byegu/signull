package com.signull.service.auth;

import static org.assertj.core.api.Assertions.assertThat;
import java.time.*;
import org.junit.jupiter.api.Test;

class LoginRateLimiterTest {
    @Test void limitsOneClientWithoutConsumingAnotherClientsBudget() {
        var limiter=new LoginRateLimiter(2,Duration.ofMinutes(1),Clock.fixed(Instant.EPOCH,ZoneOffset.UTC));
        assertThat(limiter.acquire("client-a").allowed()).isTrue();
        assertThat(limiter.acquire("client-a").allowed()).isTrue();
        var limited=limiter.acquire("client-a");
        assertThat(limited.allowed()).isFalse();
        assertThat(limited.retryAfterSeconds()).isEqualTo(60);
        assertThat(limiter.acquire("client-b").allowed()).isTrue();
    }
    @Test void allowsRetryAfterWindowExpires() {
        var clock=new MutableClock();
        var limiter=new LoginRateLimiter(1,Duration.ofSeconds(10),clock);
        assertThat(limiter.acquire("client").allowed()).isTrue();
        assertThat(limiter.acquire("client").allowed()).isFalse();
        clock.now=Instant.EPOCH.plusSeconds(10);
        assertThat(limiter.acquire("client").allowed()).isTrue();
    }
    private static class MutableClock extends Clock {
        Instant now=Instant.EPOCH;
        @Override public ZoneId getZone(){return ZoneOffset.UTC;}
        @Override public Clock withZone(ZoneId zone){return this;}
        @Override public Instant instant(){return now;}
    }
}
