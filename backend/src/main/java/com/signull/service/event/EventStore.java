package com.signull.service.event;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.common.ApiProblem;
import com.signull.service.common.ListQuery;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Clock;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import com.signull.service.control.SessionEndedEvent;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 탐지 사건을 고사실의 교시 세션에 저장하고 실시간 전달 메시지(docs/event-stream-sse.md)를 만듭니다.
 * <p>같은 세션에서 같은 원본 사건 ID가 다시 오면 새 행을 만들지 않고 revision·version을 올립니다.
 * 저장한 뒤 메시지를 보내는 일은 호출한 쪽이 트랜잭션 커밋 뒤에 {@link EventStreamHub#publish}로 합니다.
 */
@Service
public class EventStore {
    /**
     * 사건을 저장할 고사실 세션 순서: 진행 중 세션 → 끝나지 않았고 지금이 교시 예정 시간 안인 세션 → 끝나지 않은 세션 → 가장 최근 세션.
     * 분석 서버가 없어 교시가 시작 상태가 되지 않아도 지금 교시의 사건이 그 교시 세션(보고서)에 들어가게 합니다(S15P31B104-217).
     * 교시 사이에 들어온 사건은 끝나지 않은 다음 교시 세션에 들어갑니다. 모든 세션이 끝났을 때만 가장 최근(끝난) 세션에 넣고,
     * 그때는 보고서를 다시 만들어 사건과 보고서가 어긋나지 않게 합니다(별칭 s). 지금 시각은 서버 Clock 을 :now 로 넘깁니다.
     */
    static final String CURRENT_SESSION_ORDER = "ORDER BY s.state IN ('STARTING','RUNNING','STOPPING') DESC, "
            + "(s.state <> 'ENDED' AND EXISTS(SELECT 1 FROM exam_period cp WHERE cp.period_id=s.period_id AND CAST(:now AS timestamptz) >= cp.scheduled_start AND CAST(:now AS timestamptz) < cp.scheduled_end)) DESC, "
            + "(s.state <> 'ENDED') DESC, s.session_id DESC";
    /**
     * 고사실 사건 목록이 보여 줄 세션 순서. 저장 순서와 같되, 지금 교시가 없으면 가장 최근에 끝난 세션을 먼저 보여 줍니다.
     * 교시가 끝난 뒤(6시간 안) 다음 교시 전까지 미처리 사건에 현장 결과를 남길 수 있게 합니다. 다음 교시가 시작되면 그 교시를 보여 줍니다.
     */
    static final String LISTED_SESSION_ORDER = "ORDER BY s.state IN ('STARTING','RUNNING','STOPPING') DESC, "
            + "(s.state <> 'ENDED' AND EXISTS(SELECT 1 FROM exam_period cp WHERE cp.period_id=s.period_id AND CAST(:now AS timestamptz) >= cp.scheduled_start AND CAST(:now AS timestamptz) < cp.scheduled_end)) DESC, "
            + "(s.ended_at > CAST(:now AS timestamptz) - interval '6 hours') DESC NULLS LAST, s.ended_at DESC NULLS LAST, s.session_id DESC";
    private static final Set<String> SEVERITY = Set.of("INFO", "SUSPICIOUS", "HIGH");
    private static final Set<String> STATUS = Set.of("OPEN", "REVIEWING", "RELAYED", "CLOSED");
    private final JdbcClient jdbc;
    private final ObjectMapper json;
    private final Clock clock;

    private final ApplicationEventPublisher events;

    EventStore(JdbcClient jdbc, ObjectMapper json, Clock clock, ApplicationEventPublisher events) { this.jdbc = jdbc; this.json = json; this.clock = clock; this.events = events; }

    /**
     * 사건을 저장하고 보낼 메시지를 돌려줍니다.
     * @param organizationId 보낸 주체의 기관. 고사실이 이 기관 소속이 아니면 403입니다
     * @param input event 객체. roomId·sourceEventId(없으면 eventId)·severity 필수, sessionId·status·lastObservedAt·signalKey·seatCandidates·message 선택
     * @return messageId·type·occurredAt·event를 담은 메시지
     */
    @Transactional
    public ObjectNode record(long organizationId, ObjectNode input) {
        long roomId = ListQuery.id(text(input, "roomId"));
        boolean own = jdbc.sql("SELECT EXISTS(SELECT 1 FROM exam_room WHERE exam_room_id=:room AND organization_id=:org)")
                .param("room", roomId).param("org", organizationId).query(Boolean.class).single();
        if (!own) throw new AccessDeniedException("room");
        String requested = text(input, "sessionId");
        // 세션을 지정하지 않으면 진행 중인 세션, 없으면 가장 최근 세션에 넣는다
        var session = jdbc.sql("""
                SELECT s.session_id, s.data_kind, s.state, ep.period_id, ep.exam_id, r.name AS room_name
                FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE s.exam_room_id=:room AND (CAST(:session AS bigint) IS NULL OR s.session_id=CAST(:session AS bigint))
                """ + CURRENT_SESSION_ORDER + " LIMIT 1").param("room", roomId).param("now", java.sql.Timestamp.from(clock.instant())).param("session", requested == null ? null : ListQuery.id(requested))
                .query((r, n) -> new Session(r.getLong("session_id"), r.getString("data_kind"), r.getString("state"), r.getLong("period_id"), r.getLong("exam_id"), r.getString("room_name")))
                .optional().orElseThrow(() -> new ApiProblem(HttpStatus.CONFLICT, "SESSION_REQUIRED",
                        "이 고사실에 교시 세션이 없습니다. POST /api/v1/periods/{periodId}/sessions로 먼저 만들어 주세요.", Map.of("roomId", Long.toString(roomId))));
        String source = text(input, "sourceEventId") != null ? text(input, "sourceEventId") : text(input, "eventId");
        String severity = text(input, "severity");
        String status = text(input, "status") == null ? "OPEN" : text(input, "status");
        String signalKey = text(input, "signalKey") == null ? "dev" : text(input, "signalKey");
        if (source == null || source.isBlank() || source.length() > 100 || signalKey.length() > 128
                || !SEVERITY.contains(severity) || !STATUS.contains(status)) throw ApiProblem.invalid();
        Instant observed = observed(input);
        ObjectNode analysis = json.createObjectNode();
        analysis.set("seatCandidates", input.get("seatCandidates"));
        analysis.set("message", input.get("message"));
        var row = jdbc.sql("""
                INSERT INTO detection_event(session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at)
                VALUES (:session,:source,1,:key,:severity,:status,CAST(:analysis AS jsonb),:at,:at)
                ON CONFLICT (session_id,source_event_id) DO UPDATE SET revision=detection_event.revision+1, signal_key=EXCLUDED.signal_key,
                  severity=EXCLUDED.severity, status=EXCLUDED.status, analysis_json=EXCLUDED.analysis_json,
                  last_observed_at=GREATEST(detection_event.last_observed_at,EXCLUDED.last_observed_at), updated_at=now(), version=detection_event.version+1
                RETURNING detection_event_id, revision, version, first_observed_at, last_observed_at, xmax=0 AS created
                """).param("session", session.id()).param("source", source).param("key", signalKey).param("severity", severity)
                .param("status", status).param("analysis", analysis.toString()).param("at", java.sql.Timestamp.from(observed))
                .query((r, n) -> stored(r)).single();
        var event = json.createObjectNode()
                .put("eventId", Long.toString(row.id())).put("eventVersion", Long.toString(row.version())).put("revision", row.revision())
                .put("examId", Long.toString(session.examId())).put("periodId", Long.toString(session.periodId()))
                .put("sessionId", Long.toString(session.id())).put("roomId", Long.toString(roomId)).put("roomName", session.roomName())
                .put("severity", severity).put("status", status).put("dataKind", session.dataKind())
                .put("firstObservedAt", row.first().toString()).put("lastObservedAt", row.last().toString());
        event.set("seatCandidates", analysis.get("seatCandidates"));
        event.set("message", analysis.get("message"));
        var message = json.createObjectNode().put("messageId", UUID.randomUUID().toString())
                .put("type", row.created() ? "EVENT_CREATED" : "EVENT_UPDATED").put("occurredAt", clock.instant().toString());
        message.set("event", event);
        // 끝난 세션에 들어간 사건은 커밋 뒤 그 세션 보고서를 다시 만든다(ReportService.onSessionEnded)
        if ("ENDED".equals(session.state())) events.publishEvent(new SessionEndedEvent(session.id()));
        return message;
    }

    /**
     * 조치가 기록된 사건의 현재 모습과 그 조치를 담은 ACTION_RECORDED 메시지를 만듭니다(S15P31B104-217).
     * 본부의 현장 전달·감독관의 현장 응답을 화면이 바로 알 수 있게 합니다. 보내기는 호출한 쪽이 커밋 뒤에 합니다.
     * @param eventId 사건
     * @param action actionId·actionType·result·note·actedAt·actor
     * @return messageId·type·occurredAt·event·action을 담은 메시지
     */
    public ObjectNode actionMessage(long eventId, ObjectNode action) {
        var event = jdbc.sql("""
                SELECT d.detection_event_id, d.version, d.revision, d.severity, d.status, d.field_result, d.analysis_json::text AS analysis,
                       d.first_observed_at, d.last_observed_at, s.session_id, s.data_kind, ep.period_id, ep.exam_id, r.exam_room_id, r.name AS room_name
                FROM detection_event d JOIN exam_room_session s ON s.session_id=d.session_id
                JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE d.detection_event_id=:id
                """).param("id", eventId).query((r, n) -> {
                    JsonNode analysis = readAnalysis(r.getString("analysis"));
                    var node = json.createObjectNode()
                            .put("eventId", Long.toString(r.getLong("detection_event_id"))).put("eventVersion", Long.toString(r.getLong("version")))
                            .put("revision", r.getInt("revision")).put("examId", Long.toString(r.getLong("exam_id")))
                            .put("periodId", Long.toString(r.getLong("period_id"))).put("sessionId", Long.toString(r.getLong("session_id")))
                            .put("roomId", Long.toString(r.getLong("exam_room_id"))).put("roomName", r.getString("room_name"))
                            .put("severity", r.getString("severity")).put("status", r.getString("status")).put("fieldResult", r.getString("field_result"))
                            .put("dataKind", r.getString("data_kind"))
                            .put("firstObservedAt", r.getTimestamp("first_observed_at").toInstant().toString())
                            .put("lastObservedAt", r.getTimestamp("last_observed_at").toInstant().toString());
                    node.set("seatCandidates", analysis.path("seatCandidates").isMissingNode() ? null : analysis.get("seatCandidates"));
                    node.set("message", analysis.path("message").isMissingNode() ? null : analysis.get("message"));
                    return node;
                }).single();
        var message = json.createObjectNode().put("messageId", UUID.randomUUID().toString()).put("type", "ACTION_RECORDED")
                .put("occurredAt", clock.instant().toString());
        message.set("event", event);
        message.set("action", action);
        return message;
    }

    private JsonNode readAnalysis(String text) {
        try { return text == null ? json.createObjectNode() : json.readTree(text); }
        catch (java.io.IOException error) { return json.createObjectNode(); }
    }

    private Instant observed(ObjectNode input) {
        String at = text(input, "lastObservedAt");
        try { return at == null ? clock.instant() : Instant.parse(at); }
        catch (DateTimeParseException error) { throw ApiProblem.invalid(); }
    }
    /** 문자열 필드만 받습니다. 없거나 null이면 null, 문자열이 아니면 400입니다. */
    private static String text(ObjectNode input, String field) {
        JsonNode value = input.get(field);
        if (value == null || value.isNull()) return null;
        if (!value.isTextual()) throw ApiProblem.invalid();
        return value.asText();
    }
    private static Stored stored(ResultSet r) throws SQLException {
        return new Stored(r.getLong("detection_event_id"), r.getInt("revision"), r.getLong("version"),
                r.getTimestamp("first_observed_at").toInstant(), r.getTimestamp("last_observed_at").toInstant(), r.getBoolean("created"));
    }
    private record Session(long id, String dataKind, String state, long periodId, long examId, String roomName) { }
    private record Stored(long id, int revision, long version, Instant first, Instant last, boolean created) { }
}
