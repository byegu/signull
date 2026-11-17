package com.signull.service.event.internal;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.common.ApiProblem;
import com.signull.service.common.ListQuery;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.DateTimeException;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 분석 서비스가 보낸 사건 콜백({@code PUT /internal/v1/sessions/{sessionId}/events/{sourceEventId}})을 {@code detection_event}에 반영합니다.
 * <p>키는 {@code (session_id, source_event_id)}입니다. 처음 오면 만들고, 저장된 것보다 높은 {@code revision}일 때만 분석 필드
 * (severity·signalKey·관측 시각·좌석 후보·메시지·분석 원문)를 갱신합니다. 같거나 낮은 revision은 아무것도 바꾸지 않고 결과 종류만 알려 줍니다.
 * <p>감독관이 정한 {@code status}와 현장 결과({@code field_result})는 콜백이 바꾸지 않습니다. 본문에 {@code status}·{@code fieldResult}가 있으면 400입니다.
 * <p>실시간 전달은 이 트랜잭션이 커밋된 뒤 호출한 쪽이 {@link Result#message()}를 {@code EventStreamHub#publish}로 보냅니다.
 * <p>주의: 진행 중 세션(STARTING·RUNNING·STOPPING)만 받습니다. 시작 전·종료 세션 경계는 명세 미정이라 보수적으로 409로 거부합니다.
 */
@Service
public class AnalysisEventCallbackService {
    private static final Set<String> SEVERITY = Set.of("INFO", "SUSPICIOUS", "HIGH");
    private static final Set<String> ACTIVE = Set.of("STARTING", "RUNNING", "STOPPING");
    /** 시연 모드(signull.demo.open, 기본 꺼짐. 서버 .env 의 SIGNULL_DEMO_OPEN=true). 켜면 세션 상태와 상관없이 사건을 받습니다(활성 고사실 목록과 같은 기준). 운영에서는 켜지 않습니다(S15P31B104-221). */
    @Value("${signull.demo.open:false}") boolean demoOpen;
    private final JdbcClient jdbc;
    private final ObjectMapper json;
    private final Clock clock;

    AnalysisEventCallbackService(JdbcClient jdbc, ObjectMapper json, Clock clock) { this.jdbc = jdbc; this.json = json; this.clock = clock; }

    /** 콜백 처리 결과 종류입니다. 모두 HTTP 200이며 분석 서비스는 이 값으로 반영 여부를 구분합니다. */
    public enum Outcome {
        /** 새 사건을 만들었습니다. */
        CREATED,
        /** 더 높은 revision이라 분석 필드를 갱신했습니다. */
        UPDATED,
        /** 같은 revision·같은 본문의 재전송입니다. 변경 없음. */
        DUPLICATE,
        /** 같은 revision인데 본문이 다릅니다. 처리 규칙이 명세 미정이라 변경 없이 무시합니다. */
        REVISION_CONFLICT_IGNORED,
        /** 저장된 것보다 낮은 revision입니다. 변경 없음. */
        STALE_IGNORED;

        /** 저장 내용이 바뀌어 실시간 전달이 필요한지입니다.
         * @return CREATED·UPDATED이면 true
         */
        public boolean applied() { return this == CREATED || this == UPDATED; }
    }

    /**
     * 처리 결과입니다.
     * @param outcome 결과 종류
     * @param eventId 사건 ID(detection_event_id)
     * @param eventVersion 처리 후 사건 자원 버전
     * @param revision 처리 후 저장된 분석 revision. 무시된 요청이면 기존 값입니다
     * @param message 반영됐을 때 보낼 실시간 메시지. 반영되지 않았으면 비어 있습니다
     */
    public record Result(Outcome outcome, long eventId, long eventVersion, int revision, Optional<ObjectNode> message) { }

    /**
     * 콜백 하나를 검증하고 반영합니다.
     * @param sessionIdText 경로의 세션 ID
     * @param sourceEventId 경로의 분석 측 원본 사건 ID(1~100자)
     * @param body 01-pipeline-design §4.8 본문
     * @return 결과 종류와 저장 상태
     */
    @Transactional
    public Result apply(String sessionIdText, String sourceEventId, JsonNode body) {
        long sessionId = ListQuery.id(sessionIdText);
        if (sourceEventId == null || sourceEventId.isBlank() || sourceEventId.length() > 100 || sourceEventId.chars().anyMatch(Character::isISOControl))
            throw invalid("sourceEventId");
        Input in = parse(body);
        Session session = jdbc.sql("""
                SELECT s.session_id, s.state, s.data_kind, s.exam_room_id, ep.period_id, ep.exam_id, r.name AS room_name,
                  COALESCE(s.config_snapshot->'layout'->'seats', r.layout_json->'seats')::text AS seats
                FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE s.session_id=:session""").param("session", sessionId)
                .query((r, n) -> new Session(r.getLong("session_id"), r.getString("state"), r.getString("data_kind"), r.getLong("exam_room_id"),
                        r.getLong("period_id"), r.getLong("exam_id"), r.getString("room_name"), r.getString("seats")))
                .optional().orElseThrow(() -> new ApiProblem(HttpStatus.NOT_FOUND, "RESOURCE_NOT_FOUND", "세션을 찾을 수 없습니다.", Map.of("sessionId", Long.toString(sessionId))));
        if (session.roomId() != in.roomId()) throw invalid("roomId");
        if (!demoOpen && !ACTIVE.contains(session.state()))
            throw new ApiProblem(HttpStatus.CONFLICT, "SESSION_STATE_CONFLICT", "진행 중인 세션에만 사건을 넣을 수 있습니다.",
                    Map.of("reason", "SESSION_NOT_ACTIVE", "state", session.state()));

        labelSeats(in.analysisJson().get("seatCandidates"), session.seats());
        String analysis = in.analysisJson().toString();
        Optional<Stored> created = jdbc.sql("""
                INSERT INTO detection_event(session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at)
                VALUES (:session,:source,:revision,:key,:severity,'OPEN',CAST(:analysis AS jsonb),:first,:last)
                ON CONFLICT (session_id,source_event_id) DO NOTHING
                RETURNING detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis
                """).param("session", sessionId).param("source", sourceEventId).param("revision", in.revision()).param("key", in.signalKey())
                .param("severity", in.severity()).param("analysis", analysis).param("first", Timestamp.from(in.first())).param("last", Timestamp.from(in.last()))
                .query((r, n) -> stored(r, false)).optional();
        if (created.isPresent()) return result(Outcome.CREATED, created.get(), session);

        Stored current = jdbc.sql("""
                SELECT detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis,
                  (severity=:severity AND signal_key=:key AND first_observed_at=:first AND last_observed_at=:last AND analysis_json=CAST(:analysis AS jsonb)) AS same
                FROM detection_event WHERE session_id=:session AND source_event_id=:source FOR UPDATE
                """).param("session", sessionId).param("source", sourceEventId).param("key", in.signalKey()).param("severity", in.severity())
                .param("analysis", analysis).param("first", Timestamp.from(in.first())).param("last", Timestamp.from(in.last()))
                .query((r, n) -> stored(r, r.getBoolean("same"))).single();
        if (in.revision() < current.revision()) return result(Outcome.STALE_IGNORED, current, session);
        if (in.revision() == current.revision()) return result(current.same() ? Outcome.DUPLICATE : Outcome.REVISION_CONFLICT_IGNORED, current, session);

        // status·field_result는 건드리지 않는다(감독관 상태·현장 결과 보존)
        Stored updated = jdbc.sql("""
                UPDATE detection_event SET revision=:revision, signal_key=:key, severity=:severity, analysis_json=CAST(:analysis AS jsonb),
                  first_observed_at=:first, last_observed_at=:last, updated_at=now(), version=version+1
                WHERE detection_event_id=:id
                RETURNING detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis
                """).param("id", current.id()).param("revision", in.revision()).param("key", in.signalKey()).param("severity", in.severity())
                .param("analysis", analysis).param("first", Timestamp.from(in.first())).param("last", Timestamp.from(in.last()))
                .query((r, n) -> stored(r, false)).single();
        return result(Outcome.UPDATED, updated, session);
    }

    private Result result(Outcome outcome, Stored row, Session session) {
        if (!outcome.applied()) return new Result(outcome, row.id(), row.version(), row.revision(), Optional.empty());
        JsonNode analysis = read(row.analysis());
        // 개발 publish(EventStore)와 같은 메시지 모양을 쓴다(docs/event-stream-sse.md)
        var event = json.createObjectNode()
                .put("eventId", Long.toString(row.id())).put("eventVersion", Long.toString(row.version())).put("revision", row.revision())
                .put("examId", Long.toString(session.examId())).put("periodId", Long.toString(session.periodId()))
                .put("sessionId", Long.toString(session.id())).put("roomId", Long.toString(session.roomId())).put("roomName", session.roomName())
                .put("severity", row.severity()).put("status", row.status()).put("dataKind", session.dataKind())
                .put("firstObservedAt", row.first().toString()).put("lastObservedAt", row.last().toString());
        event.set("seatCandidates", analysis.get("seatCandidates"));
        event.set("message", analysis.get("message"));
        var message = json.createObjectNode().put("messageId", UUID.randomUUID().toString())
                .put("type", outcome == Outcome.CREATED ? "EVENT_CREATED" : "EVENT_UPDATED").put("occurredAt", clock.instant().toString());
        message.set("event", event);
        return new Result(outcome, row.id(), row.version(), row.revision(), Optional.of(message));
    }

    /** 본문을 검증해 저장할 값으로 바꿉니다. 필수 필드가 없거나 형식·허용값이 다르면 400입니다. */
    private Input parse(JsonNode body) {
        if (body == null || !body.isObject()) throw ApiProblem.invalid();
        if (body.has("status")) throw invalid("status");
        if (body.has("fieldResult")) throw invalid("fieldResult");
        JsonNode version = body.get("schemaVersion");
        if (version == null || !version.isIntegralNumber() || version.asLong() != 1) throw invalid("schemaVersion");
        JsonNode revision = body.get("revision");
        if (revision == null || !revision.isIntegralNumber() || !revision.canConvertToInt() || revision.intValue() < 1) throw invalid("revision");
        long roomId;
        try { roomId = ListQuery.id(text(body, "roomId", 20)); } catch (ApiProblem e) { throw invalid("roomId"); }
        String severity = text(body, "severity", 20);
        if (!SEVERITY.contains(severity)) throw invalid("severity");
        String signalKey = text(body, "signalKey", 128);
        Instant first = instant(body, "firstObservedAt"), last = instant(body, "lastObservedAt");
        if (last.isBefore(first)) throw invalid("lastObservedAt");
        if (!body.has("seatCandidates")) throw invalid("seatCandidates");
        JsonNode seats = body.get("seatCandidates");
        if (!seats.isNull() && !(seats.isArray() && iterableObjects(seats))) throw invalid("seatCandidates");
        JsonNode message = body.get("message");
        if (message != null && !message.isNull() && !message.isTextual()) throw invalid("message");
        JsonNode analysis = body.get("analysis");
        if (analysis == null || !analysis.isObject()) throw invalid("analysis");
        // analysis_json: 조회 API가 읽는 seatCandidates·message는 기존 키 그대로, 분석 근거는 analysis 아래에 둔다
        ObjectNode stored = json.createObjectNode().put("schemaVersion", 1);
        stored.set("seatCandidates", seats);
        stored.set("message", message == null ? json.nullNode() : message);
        stored.set("analysis", analysis);
        return new Input(revision.intValue(), roomId, severity, signalKey, first, last, stored);
    }

    /**
     * 좌석 후보의 seatLabel을 세션 배치(시작 때 고정한 구성, 없으면 지금 고사실 배치)의 좌석 번호로 맞춥니다.
     * 분석기는 지문 지도에 좌석 표기가 없거나 배치와 다르면 seatId만 맞게 보내는데, 본부 화면은 좌석 번호로 좌석을 찾아 그립니다.
     * 배치에 없는 seatId는 분석기가 보낸 값을 그대로 둡니다.
     */
    private void labelSeats(JsonNode candidates, String layoutSeats) {
        if (candidates == null || !candidates.isArray() || layoutSeats == null) return;
        var labels = new HashMap<String, String>();
        for (JsonNode seat : read(layoutSeats))
            if (seat.path("id").isTextual() && seat.path("label").isTextual()) labels.put(seat.get("id").textValue(), seat.get("label").textValue());
        for (JsonNode candidate : candidates) {
            String label = labels.get(candidate.path("seatId").asText(""));
            if (label != null) ((ObjectNode) candidate).put("seatLabel", label);
        }
    }

    private static boolean iterableObjects(JsonNode array) {
        for (JsonNode item : array) if (!item.isObject()) return false;
        return true;
    }
    private static String text(JsonNode body, String field, int max) {
        JsonNode v = body.get(field);
        if (v == null || !v.isTextual() || v.textValue().isBlank() || v.textValue().length() > max || v.textValue().indexOf(0) >= 0) throw invalid(field);
        return v.textValue();
    }
    /** DB timestamptz가 마이크로초까지 저장하므로 같은 본문 비교가 흔들리지 않게 미리 자릅니다. */
    private static Instant instant(JsonNode body, String field) {
        try { return Instant.parse(text(body, field, 64)).truncatedTo(ChronoUnit.MICROS); }
        catch (DateTimeException e) { throw invalid(field); }
    }
    private static ApiProblem invalid(String field) {
        return new ApiProblem(HttpStatus.BAD_REQUEST, "INVALID_REQUEST", "요청 내용을 확인해 주세요.", Map.of("field", field));
    }
    private JsonNode read(String value) {
        try { return json.readTree(value); } catch (Exception e) { throw new IllegalStateException("Invalid stored analysis JSON", e); }
    }
    private static Stored stored(ResultSet r, boolean same) throws SQLException {
        return new Stored(r.getLong("detection_event_id"), r.getInt("revision"), r.getLong("version"), r.getString("status"), r.getString("severity"),
                r.getTimestamp("first_observed_at").toInstant(), r.getTimestamp("last_observed_at").toInstant(), r.getString("analysis"), same);
    }
    private record Input(int revision, long roomId, String severity, String signalKey, Instant first, Instant last, ObjectNode analysisJson) { }
    private record Session(long id, String state, String dataKind, long roomId, long periodId, long examId, String roomName, String seats) { }
    private record Stored(long id, int revision, long version, String status, String severity, Instant first, Instant last, String analysis, boolean same) { }
}
