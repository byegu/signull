package com.signull.service.event;

import com.signull.service.auth.SignullPrincipal;
import java.io.IOException;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/** 사건 실시간 전달(SSE) 연결 경계입니다. 범위 계산과 전송은 {@link EventStreamHub}가 합니다. */
@RestController
public class EventStreamController {
    private final EventStreamHub hub;
    EventStreamController(EventStreamHub hub) { this.hub = hub; }

    /** nginx가 응답을 모았다가 보내지 않게 X-Accel-Buffering을 끕니다. */
    @GetMapping("/api/v1/events/stream")
    ResponseEntity<SseEmitter> stream(@AuthenticationPrincipal SignullPrincipal principal) throws IOException {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).header("X-Accel-Buffering", "no").body(hub.subscribe(principal));
    }
}
