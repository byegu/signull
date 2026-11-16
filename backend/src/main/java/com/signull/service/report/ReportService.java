package com.signull.service.report;

import static com.signull.service.access.Permission.REPORT_CREATE;
import static com.signull.service.access.Permission.REPORT_READ;
import static com.signull.service.report.ReportModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.AuthStore;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiProblem;
import com.signull.service.common.CursorPage;
import com.signull.service.common.ListQuery;
import com.signull.service.control.SessionEndedEvent;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Clock;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.temporal.ChronoUnit;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 고사실·교시 종료 보고서를 만들고 조회합니다(REPORT-01~03).
 * <p>생성은 종료(ENDED)된 세션의 사건·조치·센서 장애를 그 시점 그대로 {@code exam_report.summary_json}에 저장합니다.
 * 원천 기록이 그대로면 기존 개정판을 돌려주고, 바뀌었으면 개정 번호를 올린 새 행을 만듭니다. 기존 행은 고치지 않습니다.
 * <p>집계는 저장된 행만 셉니다. 관측 공백이나 미산출 값을 정상·0건으로 바꾸지 않습니다. 사건 분석 원문(analysis_json)은
 * 공개 계약(S15P31B104-26)이 정해질 때까지 넣지 않습니다. PDF(REPORT-04)와 비동기 생성(QUEUED/FAILED)은 범위 밖입니다.
 */
@Service
public class ReportService {
    static final String RESOURCE="reports";
    private static final int SCHEMA_VERSION=1;
    private static final List<String> LIMITATIONS=List.of(
            "무선 관측만으로 안경 모델·부정행위·정확한 좌석을 확정하지 않습니다.",
            "관측이 없다는 것은 기기가 없다는 뜻이 아닙니다.");
    private static final Set<String> FIELD_RESULTS=Set.of("DEVICE_FOUND","NO_DEVICE","INCONCLUSIVE");

    private final AccessPolicy access;
    private final AuthStore auth;
    private final JdbcClient jdbc;
    private final ObjectMapper json;
    private final Clock clock;
    private final TransactionTemplate separate;
    private static final Logger log=LoggerFactory.getLogger(ReportService.class);

    ReportService(AccessPolicy access,AuthStore auth,JdbcClient jdbc,ObjectMapper json,Clock clock,PlatformTransactionManager transactions) {
        this.access=access;this.auth=auth;this.jdbc=jdbc;this.json=json;this.clock=clock;
        this.separate=new TransactionTemplate(transactions);
        this.separate.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
    }

    /** 세션 종료 보고서를 만들거나 같은 원천 데이터의 기존 개정판을 돌려줍니다. 세션 행을 잠가 동시 생성을 한 번으로 줄입니다. */
    @Transactional
    Generated generate(SignullPrincipal subject,long sessionId) {
        auth.scope(access.requireCapability(subject,REPORT_CREATE));
        access.requireSession(subject,sessionId,REPORT_CREATE);
        return create(sessionId);
    }

    /**
     * 교시 종료 확인이 커밋되면 그 세션의 보고서를 자동으로 만듭니다. 별도 트랜잭션이라 실패해도 종료 기록은 되돌리지 않고,
     * 본부가 REPORT-03으로 다시 만들 수 있습니다. 같은 원천이면 기존 개정판을 그대로 둡니다.
     */
    @TransactionalEventListener(phase=TransactionPhase.AFTER_COMMIT)
    public void onSessionEnded(SessionEndedEvent event) {
        try { separate.executeWithoutResult(status->create(event.sessionId())); }
        catch(RuntimeException error) { log.warn("세션 {} 종료 보고서 자동 생성 실패: {}",event.sessionId(),error.getClass().getSimpleName()); }
    }

    private Generated create(long sessionId) {
        var session=jdbc.sql("""
                SELECT state,data_kind,config_snapshot::text AS snapshot,started_at,ended_at
                FROM exam_room_session WHERE session_id=:id FOR UPDATE
                """).param("id",sessionId).query((r,n)->session(r)).single();
        if(!"ENDED".equals(session.state()) || session.endedAt()==null)
            throw new ApiProblem(HttpStatus.CONFLICT,"REPORT_NOT_READY","교시가 끝난 뒤 보고서를 만들 수 있습니다.",Map.of("state",session.state()));
        var content=snapshot(sessionId,session);
        String fingerprint=content.path("sourceFingerprint").asText();
        var latest=jdbc.sql("""
                SELECT exam_report_id,revision_no,status,generated_at,summary_json->>'sourceFingerprint' AS fingerprint
                FROM exam_report WHERE session_id=:id ORDER BY revision_no DESC LIMIT 1
                """).param("id",sessionId).query((r,n)->new Latest(r.getLong("exam_report_id"),r.getInt("revision_no"),
                        r.getString("status"),instant(r,"generated_at"),r.getString("fingerprint"))).optional();
        if(latest.isPresent() && fingerprint.equals(latest.get().fingerprint())) {
            var row=latest.get();
            return new Generated(Long.toString(row.id()),Long.toString(sessionId),row.revision(),row.status(),row.generatedAt(),false);
        }
        int revision=latest.map(row->row.revision()+1).orElse(1);
        Instant now=clock.instant().truncatedTo(ChronoUnit.MICROS);
        long id=jdbc.sql("""
                INSERT INTO exam_report(session_id,revision_no,status,summary_json,closed_at,generated_at)
                VALUES (:session,:revision,'COMPLETED',CAST(:content AS jsonb),:closed,:now) RETURNING exam_report_id
                """).param("session",sessionId).param("revision",revision).param("content",content.toString())
                .param("closed",java.sql.Timestamp.from(session.endedAt())).param("now",java.sql.Timestamp.from(now)).query(Long.class).single();
        return new Generated(Long.toString(id),Long.toString(sessionId),revision,"COMPLETED",now,true);
    }

    /** 접근 범위 안의 세션별 최신 개정판을 최근 생성 순으로 돌려줍니다. 조건으로 준 시험·교시·고사실은 각각 권한을 검사합니다. */
    @Transactional(readOnly=true)
    CursorPage<Row> list(SignullPrincipal subject,Long examId,Long periodId,Long roomId,ListQuery query) {
        var principal=access.requireCapability(subject,REPORT_READ);
        var scope=auth.scope(principal);
        if(examId!=null) access.requireExam(subject,examId,REPORT_READ);
        if(periodId!=null) access.requirePeriod(subject,periodId,REPORT_READ);
        if(roomId!=null) access.requireRoom(subject,roomId,REPORT_READ);
        boolean organization=principal.type()==SignullPrincipal.Type.ORG;
        List<Long> rooms=scope.roomIds().stream().map(Long::valueOf).toList();
        if(!organization && rooms.isEmpty()) return new CursorPage<>(List.of(),null);
        var sql=new StringBuilder("""
                SELECT r.exam_report_id,r.session_id,r.revision_no,r.status,r.generated_at,r.closed_at,r.summary_json->'summary' AS summary,
                e.exam_id,e.name AS exam_name,e.exam_date,ep.period_id,ep.period_no,ep.name AS period_name,er.exam_room_id,er.name AS room_name
                FROM exam_report r JOIN exam_room_session s ON s.session_id=r.session_id
                JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam e ON e.exam_id=ep.exam_id
                JOIN exam_room er ON er.exam_room_id=s.exam_room_id
                WHERE NOT EXISTS(SELECT 1 FROM exam_report x WHERE x.session_id=r.session_id AND x.revision_no>r.revision_no)
                AND e.organization_id=:org AND er.organization_id=:org
                AND (CAST(:exam AS BIGINT) IS NULL OR e.exam_id=:exam)
                AND (CAST(:period AS BIGINT) IS NULL OR ep.period_id=:period)
                AND (CAST(:room AS BIGINT) IS NULL OR er.exam_room_id=:room)
                AND (:after=0 OR r.exam_report_id<:after)
                """);
        if(!organization) sql.append(" AND e.exam_id=:principalExam AND s.exam_room_id IN (:rooms)");
        sql.append(" ORDER BY r.exam_report_id DESC LIMIT :limit");
        var statement=jdbc.sql(sql.toString()).param("org",principal.organizationId()).param("exam",examId).param("period",periodId)
                .param("room",roomId).param("after",query.afterId()).param("limit",query.limit()+1);
        if(!organization) statement=statement.param("principalExam",principal.examId()).param("rooms",rooms);
        var rows=statement.query((r,n)->row(r)).list();
        return CursorPage.of(rows,query,RESOURCE,Row::reportId);
    }

    /** 저장된 개정판을 그대로 돌려줍니다. 생성 뒤 원천 기록이 바뀌었으면 laterRecordsExist=true로 알립니다. */
    @Transactional(readOnly=true)
    Detail detail(SignullPrincipal subject,long reportId) {
        auth.scope(access.requireCapability(subject,REPORT_READ));
        long sessionId=jdbc.sql("SELECT session_id FROM exam_report WHERE exam_report_id=:id").param("id",reportId)
                .query(Long.class).optional().orElseThrow(()->new org.springframework.security.access.AccessDeniedException("report"));
        access.requireSession(subject,sessionId,REPORT_READ);
        var stored=jdbc.sql("""
                SELECT revision_no,status,generated_at,closed_at,summary_json::text AS content FROM exam_report WHERE exam_report_id=:id
                """).param("id",reportId).query((r,n)->new Stored(r.getInt("revision_no"),r.getString("status"),instant(r,"generated_at"),
                        instant(r,"closed_at"),read(r.getString("content")))).single();
        var session=jdbc.sql("SELECT state,data_kind,config_snapshot::text AS snapshot,started_at,ended_at FROM exam_room_session WHERE session_id=:id")
                .param("id",sessionId).query((r,n)->session(r)).single();
        boolean later=!snapshot(sessionId,session).path("sourceFingerprint").asText()
                .equals(stored.content().path("sourceFingerprint").asText());
        var c=stored.content();
        var place=jdbc.sql("""
                SELECT e.exam_id,e.name AS exam_name,e.exam_date,ep.period_id,ep.period_no,ep.name AS period_name,er.exam_room_id,er.name AS room_name
                FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam e ON e.exam_id=ep.exam_id
                JOIN exam_room er ON er.exam_room_id=s.exam_room_id WHERE s.session_id=:id
                """).param("id",sessionId).query((r,n)->new Place(r.getString("exam_id"),r.getString("exam_name"),r.getObject("exam_date",java.time.LocalDate.class),
                        r.getString("period_id"),r.getInt("period_no"),r.getString("period_name"),r.getString("exam_room_id"),r.getString("room_name"))).single();
        return new Detail(Long.toString(reportId),Long.toString(sessionId),stored.revision(),stored.status(),stored.generatedAt(),stored.closedAt(),
                place.examId(),place.examName(),place.examDate(),place.periodId(),place.periodNo(),place.periodName(),place.roomId(),place.roomName(),
                later,c.path("summary"),c.path("conditions"),c.path("events"),c.path("actions"),c.path("sensorFaults"));
    }

    /** 현재 DB 기록으로 보고서 본문을 만듭니다. 배열 순서를 고정해 같은 기록이면 같은 지문이 나오게 합니다. */
    private ObjectNode snapshot(long sessionId,Session session) {
        var events=json.createArrayNode();
        jdbc.sql("""
                SELECT detection_event_id,source_event_id,revision,severity,status,field_result,first_observed_at,last_observed_at,version
                FROM detection_event WHERE session_id=:id ORDER BY first_observed_at,detection_event_id
                """).param("id",sessionId).query((r,n)->events.addObject()
                        .put("eventId",r.getString("detection_event_id")).put("sourceEventId",r.getString("source_event_id"))
                        .put("revision",r.getInt("revision")).put("eventVersion",r.getString("version"))
                        .put("severity",r.getString("severity")).put("status",r.getString("status")).put("fieldResult",r.getString("field_result"))
                        .put("firstObservedAt",text(r,"first_observed_at")).put("lastObservedAt",text(r,"last_observed_at"))).list();
        var actions=json.createArrayNode();
        jdbc.sql("""
                SELECT a.event_action_id,a.detection_event_id,a.action_type,a.result_value,a.note,a.corrects_action_id,a.acted_at,a.recorded_at,
                CASE WHEN a.recorder_organization_id IS NOT NULL THEN 'ORG' ELSE o.role END AS recorder_role
                FROM event_action a JOIN detection_event d ON d.detection_event_id=a.detection_event_id
                LEFT JOIN exam_operator o ON o.operator_id=a.recorder_operator_id
                WHERE d.session_id=:id ORDER BY a.recorded_at,a.event_action_id
                """).param("id",sessionId).query((r,n)->actions.addObject()
                        .put("actionId",r.getString("event_action_id")).put("eventId",r.getString("detection_event_id"))
                        .put("actionType",r.getString("action_type")).put("resultValue",r.getString("result_value"))
                        .put("note",r.getString("note")).put("correctsActionId",r.getString("corrects_action_id"))
                        .put("recorderRole",r.getString("recorder_role"))
                        .put("actedAt",text(r,"acted_at")).put("recordedAt",text(r,"recorded_at"))).list();
        var faults=json.createArrayNode();
        jdbc.sql("""
                SELECT sensor_fault_id,sensor_node_id,fault_type,started_at,recovered_at
                FROM sensor_fault WHERE session_id=:id ORDER BY started_at,sensor_fault_id
                """).param("id",sessionId).query((r,n)->faults.addObject()
                        .put("faultId",r.getString("sensor_fault_id")).put("nodeId",r.getString("sensor_node_id"))
                        .put("faultType",r.getString("fault_type")).put("startedAt",text(r,"started_at"))
                        .put("recoveredAt",text(r,"recovered_at"))).list();
        var conditions=conditions(session);
        var content=json.createObjectNode().put("schemaVersion",SCHEMA_VERSION);
        content.put("sourceFingerprint",fingerprint(session,events,actions,faults));
        content.set("summary",summary(events,faults));
        content.set("conditions",conditions);
        content.set("events",events);
        content.set("actions",actions);
        content.set("sensorFaults",faults);
        return content;
    }

    /**
     * 원천 기록만으로 지문을 계산합니다. 코드 상수(한계 문구)와 지금 시점에 다시 계산하는 값(담당자의 현재 역할)은 넣지 않아,
     * 문구를 고쳐 배포하거나 담당자 역할이 바뀌어도 기존 보고서가 "이후 추가 기록 있음"이 되지 않습니다.
     */
    private String fingerprint(Session session,ArrayNode events,ArrayNode actions,ArrayNode faults) {
        var source=json.createObjectNode().put("dataKind",session.dataKind())
                .put("startedAt",session.startedAt()==null ? null : session.startedAt().toString())
                .put("endedAt",session.endedAt()==null ? null : session.endedAt().toString());
        source.set("snapshot",session.snapshot()==null ? json.nullNode() : read(session.snapshot()));
        source.set("events",events);
        var sourceActions=actions.deepCopy();
        sourceActions.forEach(action->((ObjectNode)action).remove("recorderRole"));
        source.set("actions",sourceActions);
        source.set("sensorFaults",faults);
        return sha256(source.toString());
    }

    private ObjectNode summary(ArrayNode events,ArrayNode faults) {
        var summary=json.createObjectNode().put("incidentCount",events.size());
        var bySeverity=summary.putObject("bySeverity").put("INFO",0).put("SUSPICIOUS",0).put("HIGH",0);
        int found=0,none=0,inconclusive=0,pending=0,other=0;
        for(var event:events) {
            String severity=event.path("severity").asText();
            bySeverity.put(severity,bySeverity.path(severity).asInt()+1);
            var result=event.path("fieldResult");
            if(result.isNull()) pending++;
            else if(!FIELD_RESULTS.contains(result.asText())) other++;
            else switch(result.asText()) {
                case "DEVICE_FOUND" -> found++;
                case "NO_DEVICE" -> none++;
                default -> inconclusive++;
            }
        }
        int open=0;
        for(var fault:faults) if(fault.path("recoveredAt").isNull()) open++;
        return summary.put("deviceFoundCount",found).put("noDeviceCount",none).put("inconclusiveCount",inconclusive)
                .put("pendingCount",pending).put("otherResultCount",other)
                .put("sensorFaultCount",faults.size()).put("unrecoveredSensorFaultCount",open);
    }

    private ObjectNode conditions(Session session) {
        var snapshot=session.snapshot()==null ? json.nullNode() : read(session.snapshot());
        var conditions=json.createObjectNode().put("dataKind",session.dataKind())
                .put("startedAt",session.startedAt()==null ? null : session.startedAt().toString())
                .put("endedAt",session.endedAt()==null ? null : session.endedAt().toString());
        conditions.set("layoutVersion",snapshot.path("layoutVersion").isMissingNode() ? json.nullNode() : snapshot.path("layoutVersion"));
        conditions.set("configHash",snapshot.path("configHash").isMissingNode() ? json.nullNode() : snapshot.path("configHash"));
        conditions.set("policyVersion",snapshot.path("policyVersion").isMissingNode() ? json.nullNode() : snapshot.path("policyVersion"));
        var limitations=conditions.putArray("limitations");
        LIMITATIONS.forEach(limitations::add);
        return conditions;
    }

    private Row row(ResultSet r) throws SQLException {
        return new Row(r.getString("exam_report_id"),r.getString("session_id"),r.getInt("revision_no"),r.getString("status"),
                instant(r,"generated_at"),instant(r,"closed_at"),r.getString("exam_id"),r.getString("exam_name"),
                r.getObject("exam_date",java.time.LocalDate.class),r.getString("period_id"),r.getInt("period_no"),r.getString("period_name"),
                r.getString("exam_room_id"),r.getString("room_name"),read(r.getString("summary")));
    }
    private Session session(ResultSet r) throws SQLException {
        return new Session(r.getString("state"),r.getString("data_kind"),r.getString("snapshot"),instant(r,"started_at"),instant(r,"ended_at"));
    }
    private JsonNode read(String value) {
        if(value==null) return json.nullNode();
        try { return json.readTree(value); }
        catch(JsonProcessingException error) { throw new IllegalStateException("저장된 JSON을 읽을 수 없습니다.",error); }
    }
    private static Instant instant(ResultSet r,String column) throws SQLException {
        var value=r.getObject(column,OffsetDateTime.class);
        return value==null ? null : value.toInstant();
    }
    private static String text(ResultSet r,String column) throws SQLException {
        var value=instant(r,column);
        return value==null ? null : value.toString();
    }
    private static String sha256(String value) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))); }
        catch(NoSuchAlgorithmException error) { throw new IllegalStateException(error); }
    }

    private record Session(String state,String dataKind,String snapshot,Instant startedAt,Instant endedAt) { }
    private record Latest(long id,int revision,String status,Instant generatedAt,String fingerprint) { }
    private record Place(String examId,String examName,java.time.LocalDate examDate,String periodId,int periodNo,String periodName,String roomId,String roomName) { }
    private record Stored(int revision,String status,Instant generatedAt,Instant closedAt,JsonNode content) { }
}
