package com.signull.service.event;

import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.auth.AuthStore;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiProblem;
import com.signull.service.common.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 * 개발 서버에서 사건을 직접 넣어 보는 임시 API입니다. 받은 사건을 고사실 세션에 저장({@link EventStore})한 뒤 연결된 화면에 보냅니다.
 * <p>개발용 감독관 로그인과 같은 {@code signull.dev-proctor.enabled=true}에서만 열립니다(운영 Compose는 false).
 * 로그인한 주체와 같은 기관의 고사실에만 넣을 수 있습니다.
 */
@RestController
@ConditionalOnProperty(name = "signull.dev-proctor.enabled", havingValue = "true")
public class DevEventPublishController {
    /** 보안 설정이 함께 쓰는 경로입니다. */
    public static final String PATH = "/api/v1/dev/events/publish";
    private final EventStreamHub hub;
    private final EventStore store;
    private final AuthStore auth;

    DevEventPublishController(EventStreamHub hub, EventStore store, AuthStore auth) {
        this.hub = hub; this.store = store; this.auth = auth;
    }

    /** 저장이 커밋된 뒤 보내고, 저장된 사건 ID와 받은 연결 수를 돌려줍니다. */
    @PostMapping(PATH)
    ApiResponse<Published> publish(@AuthenticationPrincipal SignullPrincipal principal, @RequestBody ObjectNode body, HttpServletRequest request) {
        var p = auth.resolve(principal.type(), principal.subjectId());
        if (!(body.get("event") instanceof ObjectNode input)) throw ApiProblem.invalid();
        var message = store.record(p.organizationId(), input);
        var event = message.path("event");
        return ApiResponse.of(new Published(message.path("messageId").asText(), message.path("type").asText(), event.path("eventId").asText(),
                event.path("eventVersion").asText(), event.path("sessionId").asText(), hub.publish(message)), request);
    }

    /** 저장·발행 결과입니다.
     * @param messageId 보낸 메시지 ID
     * @param type 처음 저장이면 EVENT_CREATED, 같은 원본 사건 갱신이면 EVENT_UPDATED
     * @param eventId 저장된 사건 ID (detection_event_id)
     * @param eventVersion 저장된 사건 버전
     * @param sessionId 사건이 들어간 세션
     * @param delivered 이 메시지를 받은 연결 수. 0이어도 저장은 됐습니다
     */
    record Published(String messageId, String type, String eventId, String eventVersion, String sessionId, int delivered) { }
}
