package com.signull.service.event.internal;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.common.ApiResponse;
import com.signull.service.event.EventStreamHub;
import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 * 분석 서비스의 사건 콜백 경로입니다. 사용자 JWT가 아니라 내부 서비스 체인({@code ControlConfiguration})의
 * {@code Authorization: Bearer <CONTROL_SERVICE_TOKEN>}·{@code ANALYSIS_SERVICE} 역할로만 들어옵니다.
 * <p>저장은 {@link AnalysisEventCallbackService}가 트랜잭션 안에서 하고, 반영된 경우에만 커밋 뒤 기존 SSE 경로({@link EventStreamHub})로 보냅니다.
 */
@RestController
class AnalysisEventCallbackController {
    private static final Logger log = LoggerFactory.getLogger(AnalysisEventCallbackController.class);
    /** 보안 설정이 함께 쓰는 경로 패턴입니다. */
    static final String PATH = "/internal/v1/sessions/{sessionId}/events/{sourceEventId}";
    private final AnalysisEventCallbackService service;
    private final EventStreamHub hub;

    AnalysisEventCallbackController(AnalysisEventCallbackService service, EventStreamHub hub) { this.service = service; this.hub = hub; }

    /** 콜백을 반영하고 결과 종류를 돌려줍니다. 무시된 요청(같은·낮은 revision)도 200이며 {@code outcome}으로 구분합니다. */
    @PutMapping(PATH)
    ResponseEntity<ApiResponse<Received>> put(@PathVariable String sessionId, @PathVariable String sourceEventId, @RequestBody JsonNode body, HttpServletRequest request) {
        var result = service.apply(sessionId, sourceEventId, body);
        int delivered = result.message().map(hub::publish).orElse(0);
        // 분석 서버가 보낸 사건 본문을 받은 그대로 남긴다(비밀값 없음). 서버에서 docker compose logs api 로 본다
        log.info("분석 사건 수신 session={} source={} outcome={} eventId={} delivered={} body={}", sessionId, sourceEventId, result.outcome(), result.eventId(), delivered, body);
        var data = new Received(result.outcome().name(), result.outcome().applied(), Long.toString(result.eventId()), Long.toString(result.eventVersion()),
                result.revision(), sessionId, sourceEventId, delivered);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(data, request));
    }

    /**
     * 콜백 처리 결과입니다.
     * @param outcome CREATED / UPDATED / DUPLICATE / REVISION_CONFLICT_IGNORED / STALE_IGNORED
     * @param applied 저장 내용이 바뀌었는지
     * @param eventId 사건 ID(detection_event_id)
     * @param eventVersion 처리 후 사건 자원 버전
     * @param revision 처리 후 저장된 분석 revision
     * @param sessionId 경로의 세션 ID
     * @param sourceEventId 경로의 원본 사건 ID
     * @param delivered 실시간 메시지를 받은 연결 수. 반영되지 않았거나 보는 화면이 없으면 0입니다
     */
    record Received(String outcome, boolean applied, String eventId, String eventVersion, int revision, String sessionId, String sourceEventId, int delivered) { }
}
