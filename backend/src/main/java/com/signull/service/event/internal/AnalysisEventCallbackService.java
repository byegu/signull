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
import java.util.List;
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
 * <p>감독관 확인 사건(S15P31B104-229): 감독관이 실물을 확인하고 노트북 단축키로 자리를 확정하면 {@link #toggleManual}이 처리합니다.
 * 화면에 떠 있는 분석 사건이 있으면 새 사건을 만들지 않고 그 사건의 자리를 누른 자리로 바꾸고({@code analysis_json.manual}),
 * 없을 때만 {@code source_event_id = manual-<n>-<seatId>}로 사건을 만듭니다. 같은 자리를 다시 누르면 확정을 풀고, 다른 자리를 누르면
 * 확정 중인 그 사건의 자리를 옮깁니다(한 신호 = 한 사건, 화면에 자리가 둘 뜨지 않게).
 * 그 세션에 확정 중인 사건이 있는 동안 분석 콜백은 저장·전달하지 않고 {@link Outcome#SUPPRESSED_MANUAL}로 답합니다(세션 전체 억제,
 * 같은 안경의 중복 알림 방지). 확정을 풀면 다시 받습니다. 두 경로는 세션별 advisory lock으로 순서를 맞춥니다.
 * {@code manual-}로 시작하는 원본 사건 ID는 확정 사건 전용이라 분석 콜백에서는 400입니다.
 */
@Service
public class AnalysisEventCallbackService {
    private static final Set<String> SEVERITY = Set.of("INFO", "SUSPICIOUS", "HIGH");
    private static final Set<String> ACTIVE = Set.of("STARTING", "RUNNING", "STOPPING");
    /** 감독관 확인 사건 전용 원본 사건 ID 머리말입니다. 분석기 트랙 ID({@code trk-<uuid>})와 겹치지 않습니다. */
    static final String MANUAL_PREFIX = "manual-";
    /** 확정 중인 사건 조건: 감독관 확인 사건({@code analysis.active}) 또는 감독관이 자리를 바꾼 분석 사건({@code manual.active}). */
    private static final String FIXED = "((source_event_id LIKE 'manual-%' AND analysis_json->'analysis'->>'active'='true') OR analysis_json->'manual'->>'active'='true')";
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
        STALE_IGNORED,
        /** 이 세션에 확정 중인 감독관 확인 사건이 있어 분석 사건을 저장·전달하지 않았습니다. 분석 서비스는 완료로 처리하면 됩니다. */
        SUPPRESSED_MANUAL;

        /** 저장 내용이 바뀌어 실시간 전달이 필요한지입니다.
         * @return CREATED·UPDATED이면 true
         */
        public boolean applied() { return this == CREATED || this == UPDATED; }
    }

    /**
     * 처리 결과입니다.
     * @param outcome 결과 종류
     * @param eventId 사건 ID(detection_event_id). {@link Outcome#SUPPRESSED_MANUAL}이면 억제 근거인 감독관 확인 사건의 ID입니다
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
        if (sourceEventId == null || sourceEventId.isBlank() || sourceEventId.length() > 100 || sourceEventId.chars().anyMatch(Character::isISOControl)
                || sourceEventId.startsWith(MANUAL_PREFIX))
            throw invalid("sourceEventId");
        Input in = parse(body);
        Session session = activeSession(sessionId);
        if (session.roomId() != in.roomId()) throw invalid("roomId");
        Optional<Stored> manual = jdbc.sql("""
                SELECT detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis
                FROM detection_event WHERE session_id=:session AND """ + FIXED + """
                ORDER BY detection_event_id LIMIT 1
                """).param("session", sessionId).query((r, n) -> stored(r, false)).optional();
        if (manual.isPresent()) return result(Outcome.SUPPRESSED_MANUAL, manual.get(), session);

        labelSeats(in.analysisJson().get("seatCandidates"), session.seats());
        String analysis = in.analysisJson().toString();
        Optional<Stored> created = insert(sessionId, sourceEventId, in);
        if (created.isPresent()) return result(Outcome.CREATED, created.get(), session);

        Stored current = jdbc.sql("""
                SELECT detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis,
                  (severity=:severity AND signal_key=:key AND first_observed_at=:first AND last_observed_at=:last AND (analysis_json - 'manual')=CAST(:analysis AS jsonb)) AS same
                FROM detection_event WHERE session_id=:session AND source_event_id=:source FOR UPDATE
                """).param("session", sessionId).param("source", sourceEventId).param("key", in.signalKey()).param("severity", in.severity())
                .param("analysis", analysis).param("first", Timestamp.from(in.first())).param("last", Timestamp.from(in.last()))
                .query((r, n) -> stored(r, r.getBoolean("same"))).single();
        if (in.revision() < current.revision()) return result(Outcome.STALE_IGNORED, current, session);
        if (in.revision() == current.revision()) return result(current.same() ? Outcome.DUPLICATE : Outcome.REVISION_CONFLICT_IGNORED, current, session);

        // status·field_result는 건드리지 않는다(감독관 상태·현장 결과 보존). 감독관이 자리를 바꿨던 기록(manual)도 남긴다
        Stored updated = jdbc.sql("""
                UPDATE detection_event SET revision=:revision, signal_key=:key, severity=:severity,
                  analysis_json=CAST(:analysis AS jsonb) || CASE WHEN analysis_json->'manual' IS NOT NULL THEN jsonb_build_object('manual', analysis_json->'manual') ELSE '{}'::jsonb END,
                  first_observed_at=:first, last_observed_at=:last, updated_at=now(), version=version+1
                WHERE detection_event_id=:id
                RETURNING detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis
                """).param("id", current.id()).param("revision", in.revision()).param("key", in.signalKey()).param("severity", in.severity())
                .param("analysis", analysis).param("first", Timestamp.from(in.first())).param("last", Timestamp.from(in.last()))
                .query((r, n) -> stored(r, false)).single();
        return result(Outcome.UPDATED, updated, session);
    }

    /** 감독관 확인 단축키 한 번의 결과 종류입니다. */
    public enum ManualOutcome {
        /** 확정이 없던 세션에서 이 자리로 확정했습니다. 떠 있던 분석 사건의 자리를 바꿨으면 그 사건 갱신, 없으면 새 사건. */
        CONFIRMED,
        /** 확정 중인 사건의 자리를 이 자리로 옮겼습니다. 같은 사건 갱신(새 사건 없음). */
        SWITCHED,
        /** 이 자리가 확정 중이라 확정을 풀었습니다. 측정 모드로 돌아가 분석 사건을 다시 받습니다. 알림 없음. */
        CANCELLED
    }

    /**
     * 감독관 확인 단축키의 처리 결과입니다.
     * @param outcome 결과 종류
     * @param eventId 확정한(새로 만들었거나 자리를 바꾼) 사건 ID. {@link ManualOutcome#CANCELLED}이면 확정을 푼 사건 ID
     * @param message 커밋 뒤 보낼 실시간 메시지(새 사건 {@code EVENT_CREATED}, 자리를 바꾼 사건 {@code EVENT_UPDATED}). 취소면 비어 있습니다
     * @param seatId 누른 자리의 배치 좌석 ID
     * @param seatLabel 누른 자리의 배치 좌석 번호
     * @param previousSeatLabel 이번 처리로 확정이 풀린 자리. 없었으면 null
     */
    public record ManualResult(ManualOutcome outcome, long eventId, Optional<ObjectNode> message, String seatId, String seatLabel, String previousSeatLabel) { }

    /**
     * 감독관이 실물을 확인한 자리의 확정을 켜고 끕니다(단축키 토글). 세션에는 확정 사건이 많아야 하나이고, 한 신호는 한 사건으로 둡니다.
     * <ul>
     *   <li>확정이 없고 화면에 떠 있는 사건(종료·현장 결과·감독관 확인 없음. 분석 사건이나 취소 뒤 남은 확인 사건)이 있으면 가장 최근
     *       것의 자리를 이 자리로 바꿉니다(CONFIRMED, 같은 사건 {@code EVENT_UPDATED}). 분석 사건의 원래 후보는
     *       {@code analysis_json.manual.originalSeatCandidates}에 남깁니다.</li>
     *   <li>확정이 없고 떠 있는 사건도 없으면 이 자리로 새 사건을 만듭니다(CONFIRMED, {@code EVENT_CREATED}).</li>
     *   <li>이 자리가 확정 중이면 풀고 측정 모드로 돌아갑니다(CANCELLED). 사건 행·자리·감독관 상태는 그대로 두고 확정 표시만 끕니다.</li>
     *   <li>다른 자리가 확정 중이면 그 사건의 자리를 이 자리로 옮깁니다(SWITCHED, 같은 사건 {@code EVENT_UPDATED}).</li>
     * </ul>
     * 새 사건의 저장 행·실시간 메시지는 분석 사건과 같고({@code severity=SUSPICIOUS}, 후보 1개·score 1.0), 출처·확정 상태는
     * {@code analysis_json.analysis}의 {@code source=MANUAL}, {@code active}, {@code confirmedBy}/{@code releasedBy}/{@code releasedAt}에 남깁니다.
     * 분석 사건의 자리를 바꾼 경우는 {@code analysis_json.manual}({@code active}, {@code seatId}, {@code seatLabel}, {@code confirmedBy},
     * {@code confirmedAt}, {@code originalSeatCandidates}, 풀 때 {@code releasedBy}/{@code releasedAt})에 남깁니다.
     * 확정 표시는 조회 API가 노출하지 않는 분석 필드라 풀 때 사건 {@code version}·실시간 메시지는 바꾸지 않습니다.
     * <p>권한·세션 선택은 호출한 쪽({@link ManualDetectionService})이 맡습니다.
     * @param sessionId 고사실의 진행 중 세션(시연 모드면 활성 고사실 목록이 고른 세션)
     * @param seatLabel 배치의 좌석 번호(대소문자·앞뒤 공백 무시)
     * @param actor 누른 담당자 {operatorId, role}
     * @return 처리 결과와 좌석
     * @throws ApiProblem 세션 없음(404), 진행 중이 아님(409), 배치에 없는 좌석(404)
     */
    @Transactional
    public ManualResult toggleManual(long sessionId, String seatLabel, ObjectNode actor) {
        Session session = activeSession(sessionId);
        String wanted = seatLabel == null ? "" : seatLabel.trim();
        JsonNode seat = null;
        if (session.seats() != null)
            for (JsonNode s : read(session.seats()))
                if (s.path("id").isTextual() && s.path("label").isTextual() && s.get("label").textValue().trim().equalsIgnoreCase(wanted)) { seat = s; break; }
        if (wanted.isEmpty() || seat == null)
            throw new ApiProblem(HttpStatus.NOT_FOUND, "RESOURCE_NOT_FOUND", "배치에 없는 좌석입니다.", Map.of("seatLabel", wanted));
        String seatId = seat.get("id").textValue(), label = seat.get("label").textValue();
        Instant now = clock.instant().truncatedTo(ChronoUnit.MICROS);
        String candidates = json.createArrayNode().add(json.createObjectNode().put("seatId", seatId).put("seatLabel", label).put("score", 1.0)).toString();

        // 확정 중인 사건(정상이면 하나). 누른 자리면 취소, 아니면 그 사건의 자리를 옮긴다
        List<Fixed> fixed = jdbc.sql("""
                SELECT detection_event_id, source_event_id LIKE 'manual-%' AS own,
                  analysis_json->'seatCandidates'->0->>'seatId' AS seat_id, analysis_json->'seatCandidates'->0->>'seatLabel' AS seat_label
                FROM detection_event WHERE session_id=:session AND """ + FIXED + """
                ORDER BY detection_event_id
                """).param("session", sessionId)
                .query((r, n) -> new Fixed(r.getLong("detection_event_id"), r.getBoolean("own"), r.getString("seat_id"), r.getString("seat_label"))).list();
        for (Fixed f : fixed)
            if (seatId.equals(f.seatId())) {
                release(sessionId, null, actor, now);
                return new ManualResult(ManualOutcome.CANCELLED, f.id(), Optional.empty(), seatId, label, f.seatLabel());
            }
        if (!fixed.isEmpty()) {
            Fixed moving = fixed.get(fixed.size() - 1);
            release(sessionId, moving.id(), actor, now);   // 예전 방식으로 둘 이상 남은 확정은 정리한다
            Stored moved = place(moving.id(), moving.own(), seatId, label, candidates, actor, now, false);
            return new ManualResult(ManualOutcome.SWITCHED, moved.id(), result(Outcome.UPDATED, moved, session).message(), seatId, label, moving.seatLabel());
        }

        // 확정 전: 화면에 떠 있는 사건(웹이 경고로 그리는 것 — 분석 사건, 또는 취소 뒤 남은 확인 사건)이 있으면 그 사건의 자리를 바꾼다
        Optional<Fixed> shown = jdbc.sql("""
                SELECT detection_event_id, source_event_id LIKE 'manual-%' AS own FROM detection_event e
                WHERE session_id=:session AND status<>'CLOSED' AND field_result IS NULL
                  AND NOT EXISTS (SELECT 1 FROM event_action a WHERE a.detection_event_id=e.detection_event_id AND a.action_type='PROCTOR_ACK')
                ORDER BY last_observed_at DESC, detection_event_id DESC LIMIT 1
                """).param("session", sessionId).query((r, n) -> new Fixed(r.getLong("detection_event_id"), r.getBoolean("own"), null, null)).optional();
        if (shown.isPresent()) {
            Stored moved = place(shown.get().id(), shown.get().own(), seatId, label, candidates, actor, now, true);
            return new ManualResult(ManualOutcome.CONFIRMED, moved.id(), result(Outcome.UPDATED, moved, session).message(), seatId, label, null);
        }

        int n = jdbc.sql("SELECT count(*) FROM detection_event WHERE session_id=:session AND source_event_id LIKE 'manual-%'")
                .param("session", sessionId).query(Integer.class).single() + 1;
        String source = MANUAL_PREFIX + n + "-" + seatId;
        if (source.length() > 100) throw invalid("seatId");
        ObjectNode stored = json.createObjectNode().put("schemaVersion", 1);
        stored.set("seatCandidates", read(candidates));
        stored.putNull("message");
        ObjectNode analysis = stored.putObject("analysis").put("source", "MANUAL").put("active", true).put("dataKind", session.dataKind());
        analysis.putObject("location").put("state", "CONFIRMED");
        analysis.set("confirmedBy", actor);
        Stored created = insert(sessionId, source, new Input(1, session.roomId(), "SUSPICIOUS", "manual:" + seatId, now, now, stored))
                .orElseThrow(() -> new IllegalStateException("Manual detection insert conflicted under session lock"));
        Result result = result(Outcome.CREATED, created, session);
        return new ManualResult(ManualOutcome.CONFIRMED, created.id(), result.message(), seatId, label, null);
    }

    /** 세션의 확정을 모두 풉니다({@code keep} 사건은 빼고). 확정 표시만 끄고 사건 버전·자리·알림은 그대로 둡니다. */
    private void release(long sessionId, Long keep, ObjectNode actor, Instant now) {
        ObjectNode patch = json.createObjectNode().put("active", false).put("releasedAt", now.toString());
        patch.set("releasedBy", actor);
        jdbc.sql("""
                UPDATE detection_event SET updated_at=now(), analysis_json=CASE WHEN source_event_id LIKE 'manual-%'
                  THEN jsonb_set(analysis_json,'{analysis}',(analysis_json->'analysis') || CAST(:patch AS jsonb))
                  ELSE jsonb_set(analysis_json,'{manual}',(analysis_json->'manual') || CAST(:patch AS jsonb)) END
                WHERE session_id=:session AND """ + FIXED + """
                 AND detection_event_id<>:keep
                """).param("session", sessionId).param("keep", keep == null ? -1L : keep).param("patch", patch.toString()).update();
    }

    /**
     * 사건의 자리를 감독관이 누른 자리로 바꾸고 확정으로 둡니다(사건 version+1). 감독관 확인 사건이면 {@code analysis}에,
     * 분석 사건이면 {@code manual}에 확정 기록을 남깁니다. {@code first}면 분석 사건의 원래 후보를 {@code originalSeatCandidates}로 보관합니다.
     */
    private Stored place(long eventId, boolean own, String seatId, String label, String candidates, ObjectNode actor, Instant now, boolean first) {
        ObjectNode patch = json.createObjectNode().put("active", true).put("seatId", seatId).put("seatLabel", label).put("confirmedAt", now.toString());
        patch.set("confirmedBy", actor);
        return jdbc.sql("""
                UPDATE detection_event SET version=version+1, updated_at=now(),
                  signal_key=CASE WHEN :own THEN 'manual:' || :seatId ELSE signal_key END,
                  analysis_json=jsonb_set(analysis_json,'{seatCandidates}',CAST(:candidates AS jsonb)) || CASE
                    WHEN :own THEN jsonb_build_object('analysis', (analysis_json->'analysis') || CAST(:patch AS jsonb))
                    WHEN :first THEN jsonb_build_object('manual', CAST(:patch AS jsonb) || jsonb_build_object('originalSeatCandidates',
                      COALESCE(analysis_json->'manual'->'originalSeatCandidates', analysis_json->'seatCandidates')))
                    ELSE jsonb_build_object('manual', (analysis_json->'manual') || CAST(:patch AS jsonb)) END
                WHERE detection_event_id=:id
                RETURNING detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis
                """).param("id", eventId).param("own", own).param("first", first).param("seatId", seatId).param("candidates", candidates)
                .param("patch", patch.toString()).query((r, n) -> stored(r, false)).single();
    }

    /**
     * 세션에서 지금 확정 중인 자리 번호입니다. 확정이 없으면(측정 모드) 비어 있습니다.
     * @param sessionId 세션 ID
     * @return 확정 중인 좌석 번호
     */
    @Transactional(readOnly = true)
    public Optional<String> activeManualSeat(long sessionId) {
        return jdbc.sql("""
                SELECT analysis_json->'seatCandidates'->0->>'seatLabel' FROM detection_event
                WHERE session_id=:session AND """ + FIXED + """
                ORDER BY detection_event_id DESC LIMIT 1""").param("session", sessionId).query(String.class).optional();
    }

    /** 세션별 순서 잠금(트랜잭션 끝까지)을 잡고 세션을 읽습니다. 없으면 404, 진행 중이 아니면(시연 모드 제외) 409입니다. */
    private Session activeSession(long sessionId) {
        // 분석 콜백과 감독관 확정이 같은 세션에서 겹쳐도 "확정 뒤 분석 사건 억제"가 어긋나지 않게 한다
        jdbc.sql("SELECT 1 FROM pg_advisory_xact_lock(hashtextextended('detection-session:' || :session, 0))").param("session", sessionId)
                .query(Integer.class).single();
        Session session = jdbc.sql("""
                SELECT s.session_id, s.state, s.data_kind, s.exam_room_id, ep.period_id, ep.exam_id, r.name AS room_name,
                  COALESCE(s.config_snapshot->'layout'->'seats', r.layout_json->'seats')::text AS seats
                FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE s.session_id=:session""").param("session", sessionId)
                .query((r, n) -> new Session(r.getLong("session_id"), r.getString("state"), r.getString("data_kind"), r.getLong("exam_room_id"),
                        r.getLong("period_id"), r.getLong("exam_id"), r.getString("room_name"), r.getString("seats")))
                .optional().orElseThrow(() -> new ApiProblem(HttpStatus.NOT_FOUND, "RESOURCE_NOT_FOUND", "세션을 찾을 수 없습니다.", Map.of("sessionId", Long.toString(sessionId))));
        if (!demoOpen && !ACTIVE.contains(session.state()))
            throw new ApiProblem(HttpStatus.CONFLICT, "SESSION_STATE_CONFLICT", "진행 중인 세션에만 사건을 넣을 수 있습니다.",
                    Map.of("reason", "SESSION_NOT_ACTIVE", "state", session.state()));
        return session;
    }

    private Optional<Stored> insert(long sessionId, String sourceEventId, Input in) {
        return jdbc.sql("""
                INSERT INTO detection_event(session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at)
                VALUES (:session,:source,:revision,:key,:severity,'OPEN',CAST(:analysis AS jsonb),:first,:last)
                ON CONFLICT (session_id,source_event_id) DO NOTHING
                RETURNING detection_event_id,revision,version,status,severity,first_observed_at,last_observed_at,analysis_json::text AS analysis
                """).param("session", sessionId).param("source", sourceEventId).param("revision", in.revision()).param("key", in.signalKey())
                .param("severity", in.severity()).param("analysis", in.analysisJson().toString()).param("first", Timestamp.from(in.first()))
                .param("last", Timestamp.from(in.last())).query((r, n) -> stored(r, false)).optional();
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
    private record Fixed(long id, boolean own, String seatId, String seatLabel) { }
    private record Input(int revision, long roomId, String severity, String signalKey, Instant first, Instant last, ObjectNode analysisJson) { }
    private record Session(long id, String state, String dataKind, long roomId, long periodId, long examId, String roomName, String seats) { }
    private record Stored(long id, int revision, long version, String status, String severity, Instant first, Instant last, String analysis, boolean same) { }
}
