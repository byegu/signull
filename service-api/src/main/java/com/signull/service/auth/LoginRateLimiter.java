package com.signull.service.auth;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;

/** 단일 서버의 로그인 CPU 사용을 제한합니다. 다중 인스턴스의 전역 제한을 대신하지 않습니다. */
public class LoginRateLimiter {
    private static final int MAX_CLIENTS=10_000;
    private final int maxAttempts;
    private final Duration duration;
    private final Clock clock;
    private final Map<String,Window> windows=new HashMap<>();

    /** 서버별 로그인 구간을 구성합니다.
     * @param maxAttempts 한 구간의 최대 시도
     * @param duration 구간 길이
     * @param clock 서버 시계
     */
    public LoginRateLimiter(int maxAttempts,Duration duration,Clock clock) {
        if(maxAttempts<1 || duration.toSeconds()<1) throw new IllegalArgumentException("Invalid login rate settings");
        this.maxAttempts=maxAttempts; this.duration=duration; this.clock=clock;
    }
    record Decision(boolean allowed,long retryAfterSeconds) { }
    private static class Window { final Instant start; int count; Window(Instant start){this.start=start;} }

    synchronized Decision acquire(String client) {
        var now=clock.instant();
        var window=windows.get(client);
        if(window==null || !now.isBefore(window.start.plus(duration))) {
            if(windows.size()>=MAX_CLIENTS) windows.entrySet().removeIf(entry->!now.isBefore(entry.getValue().start.plus(duration)));
            if(!windows.containsKey(client) && windows.size()>=MAX_CLIENTS) return new Decision(false,1);
            window=new Window(now); windows.put(client,window);
        }
        if(window.count>=maxAttempts) {
            var remaining=Duration.between(now,window.start.plus(duration));
            return new Decision(false,Math.max(1,remaining.getSeconds()+(remaining.getNano()>0 ? 1 : 0)));
        }
        window.count++;
        return new Decision(true,0);
    }
}
