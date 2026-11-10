package com.signull.service.event;

import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.auth.AuthStore;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiProblem;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.ListQuery;
import jakarta.servlet.http.HttpServletRequest;
import java.time.Clock;
import java.util.UUID;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 * 개발 서버에서 화면 알림을 확인하는 임시 API입니다. 받은 메시지를 DB에 저장하지 않고 연결된 화면에 그대로 보냅니다.
 * <p>개발용 감독관 로그인과 같은 {@code signull.dev-proctor.enabled=true}에서만 열립니다(운영 Compose는 false).
 * 로그인한 주체와 같은 기관의 고사실에만 보낼 수 있습니다.
 */
@RestController
@ConditionalOnProperty(name = "signull.dev-proctor.enabled", havingValue = "true")
public class DevEventPublishController {
    /** 보안 설정이 함께 쓰는 경로입니다. */
    public static final String PATH = "/api/v1/dev/events/publish";
    private final EventStreamHub hub;
    private final AuthStore auth;
    private final JdbcClient jdbc;
    private final Clock clock;

    DevEventPublishController(EventStreamHub hub, AuthStore auth, JdbcClient jdbc, Clock clock) {
        this.hub = hub; this.auth = auth; this.jdbc = jdbc; this.clock = clock;
    }

    /** messageId·type·occurredAt이 없으면 채워서 보내고, 받은 연결 수를 돌려줍니다. */
    @PostMapping(PATH)
    ApiResponse<Published> publish(@AuthenticationPrincipal SignullPrincipal principal, @RequestBody ObjectNode message, HttpServletRequest request) {
        var p = auth.resolve(principal.type(), principal.subjectId());
        if (!(message.get("event") instanceof ObjectNode event)) throw ApiProblem.invalid();
        long roomId = ListQuery.id(event.path("roomId").isTextual() ? event.path("roomId").asText() : null);
        boolean own = jdbc.sql("SELECT EXISTS(SELECT 1 FROM exam_room WHERE exam_room_id=:room AND organization_id=:org)")
                .param("room", roomId).param("org", p.organizationId()).query(Boolean.class).single();
        if (!own) throw new AccessDeniedException("room");
        if (!message.hasNonNull("messageId")) message.put("messageId", UUID.randomUUID().toString());
        if (!message.hasNonNull("type")) message.put("type", "EVENT_CREATED");
        if (!message.hasNonNull("occurredAt")) message.put("occurredAt", clock.instant().toString());
        return ApiResponse.of(new Published(message.path("messageId").asText(), hub.publish(message)), request);
    }

    /** 발행 결과입니다.
     * @param messageId 보낸 메시지 ID
     * @param delivered 이 메시지를 받은 연결 수. 0이면 그 고사실을 보는 화면이 없습니다
     */
    record Published(String messageId, int delivered) { }
}
