package com.signull.service.baseline;

import static com.signull.service.access.Permission.*;
import static com.signull.service.baseline.BaselineModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.ApiProblem;
import com.signull.service.common.PreparationResetHistory;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 기준선 측정 요청을 영속 접수하고 저장 결과와 구분해 조회합니다.
 * <p>control_json의 전용 기록에만 쓰며 baseline_json·스냅샷은 보존합니다. 분석 명령 발송이나 통과 판정은 하지 않습니다.
 * 쓰기 잠금은 시험/교시 NO KEY UPDATE → 고사실 UPDATE → 세션 UPDATE 순서를 따릅니다.
 */
@Service
public class BaselineService {
    private static final String NAMESPACE="baselineMeasurementRequests";
    private static final List<String> PHASES=List.of("EMPTY_ROOM","AFTER_COLLECTION");
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    private final Clock clock;
    BaselineService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json,Clock clock) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;this.clock=clock;
    }

    /** 요청 접수 결과를 재사용하며 실제 측정·비교·준비 완료로 승격하지 않습니다. */
    @Transactional
    Accepted request(SignullPrincipal subject,long sessionId,Measure input) {
        String phase=phase(input.phase()),command=uuid(input.commandId());int expected=version(input.expectedVersion());
        require(subject,sessionId,true);
        var scope=jdbc.sql("SELECT ep.exam_id,s.period_id,s.exam_room_id FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id WHERE s.session_id=:id")
                .param("id",sessionId).query((r,n)->new Scope(r.getLong(1),r.getLong(2),r.getLong(3))).optional().orElseThrow(BaselineService::denied);
        String examState=jdbc.sql("SELECT status FROM exam WHERE exam_id=:id FOR NO KEY UPDATE").param("id",scope.exam()).query(String.class).single();
        var period=jdbc.sql("SELECT exam_id,status FROM exam_period WHERE period_id=:id FOR NO KEY UPDATE").param("id",scope.period())
                .query((r,n)->new Period(r.getLong(1),r.getString(2))).single();
        int layoutVersion=jdbc.sql("SELECT layout_version FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",scope.room()).query(Integer.class).single();
        var session=jdbc.sql("SELECT period_id,exam_room_id,state,version,config_snapshot IS NOT NULL,control_json::text FROM exam_room_session WHERE session_id=:id FOR UPDATE")
                .param("id",sessionId).query((r,n)->new Session(r.getLong(1),r.getLong(2),r.getString(3),r.getInt(4),r.getBoolean(5),r.getString(6))).single();
        var principal=require(subject,sessionId,true);
        if(session.period()!=scope.period() || session.room()!=scope.room() || period.exam()!=scope.exam()) throw conflict(session.version(),"CONTEXT_CHANGED");
        var control=object(read(session.control()));var requests=requests(control);
        // 현재 권한을 다시 확인한 뒤 기존 접수를 재사용합니다. 상태가 바뀌어도 새 측정을 만들지 않습니다.
        if(requests.has(command)) {
            var stored=stored(command,requests.get(command));
            if(stored.expectedVersion()!=expected || !stored.receipt().phase().equals(phase))
                throw new ApiProblem(HttpStatus.CONFLICT,"COMMAND_PAYLOAD_CONFLICT","같은 명령 ID에 다른 내용을 사용할 수 없습니다.",Map.of());
            return stored.receipt();
        }
        if(session.version()!=expected) throw conflict(session.version(),"VERSION_MISMATCH");
        if(!Set.of("PREPARING","READY").contains(examState) || !period.state().equals("PREPARING") || !session.state().equals("PREPARING"))
            throw conflict(session.version(),"NOT_PREPARING");
        if(session.snapshot()) throw conflict(session.version(),"SNAPSHOT_ALREADY_EXISTS");
        if(session.version()==Integer.MAX_VALUE) throw conflict(session.version(),"VERSION_EXHAUSTED");
        var receipt=new Accepted(UUID.randomUUID().toString(),command,phase,"QUEUED","NOT_DISPATCHED",clock.instant(),session.version()+1,layoutVersion,false,null);
        var entry=json.createObjectNode().put("expectedVersion",expected);
        entry.set("receipt",json.valueToTree(receipt));
        entry.putObject("requestedBy").put("type",principal.type().name()).put("id",Long.toString(principal.subjectId()));
        requests.set(command,entry);
        var namespace=json.createObjectNode().put("schemaVersion",1);namespace.set("requests",requests);control.set(NAMESPACE,namespace);
        jdbc.sql("UPDATE exam_room_session SET control_json=CAST(:control AS jsonb),version=version+1 WHERE session_id=:id")
                .param("control",control.toString()).param("id",sessionId).update();
        return receipt;
    }

    /** 최신 단계별 접수와 결과 원문을 조회합니다. 별도 인증 증거와 일치할 때만 접수 당시 VERIFIED를 표시하며 현재 신선도를 보장하지 않습니다. */
    @Transactional(readOnly=true)
    View detail(SignullPrincipal subject,long sessionId) {
        require(subject,sessionId,false);
        var row=jdbc.sql("SELECT version,baseline_json::text,control_json::text FROM exam_room_session WHERE session_id=:id")
                .param("id",sessionId).query((r,n)->new ReadRow(r.getInt(1),r.getString(2),r.getString(3))).single();
        var latest=new HashMap<String,Accepted>();
        var control = object(read(row.control()));
        int resetVersion = PreparationResetHistory.lastVersion(control);
        var entries=requests(control);
        entries.properties().forEach(entry->{
            var receipt=stored(entry.getKey(),entry.getValue()).receipt();
            if (receipt.version() <= resetVersion) return;
            var old=latest.get(receipt.phase());if(old==null || old.version()<receipt.version()) latest.put(receipt.phase(),receipt);
        });
        var phases=PHASES.stream().map(phase->new Phase(phase,latest.get(phase))).toList();
        require(subject,sessionId,false);
        var baseline=read(row.baseline());boolean verified=false;
        if(baseline!=null&&baseline.isObject()&&baseline.path("schemaVersion").isIntegralNumber()&&baseline.path("schemaVersion").asInt()==2&&baseline.path("source").asText().equals("AUTHENTICATED_ANALYSIS")){
            var candidate=(ObjectNode)baseline.deepCopy();candidate.remove(List.of("schemaVersion","source"));
            var saved=jdbc.sql("SELECT report_json::text FROM session_preparation_evidence WHERE session_id=:session AND report_id::text=:report")
                .param("session",sessionId).param("report",baseline.path("reportId").asText()).query(String.class).optional();
            verified=saved.isPresent()&&read(saved.get()).equals(candidate);
        }
        require(subject,sessionId,false);
        return new View(Long.toString(sessionId),row.version(),phases,baseline,row.baseline()==null?"NOT_AVAILABLE":verified?"VERIFIED":"UNVERIFIED",null,verified?0:null,null,verified?true:null);
    }

    private SignullPrincipal require(SignullPrincipal subject,long sessionId,boolean write) {
        var permission=write?PREPARATION_WRITE:SESSION_READ;
        access.requireSession(subject,sessionId,permission);var current=access.requireCapability(subject,permission);auth.scope(current);return current;
    }
    private ObjectNode requests(ObjectNode control) {
        if(!control.has(NAMESPACE)) return json.createObjectNode();
        var namespace=control.get(NAMESPACE);
        if(!namespace.isObject() || !namespace.path("schemaVersion").isIntegralNumber() || !namespace.path("schemaVersion").canConvertToInt()
                || namespace.path("schemaVersion").asInt()!=1 || !namespace.path("requests").isObject()) throw storageUnresolved();
        // 접수 기록이 일부라도 알 수 없는 형식이면 조용히 버리고 덮어쓰지 않습니다.
        var values=(ObjectNode)namespace.get("requests");values.properties().forEach(entry->stored(entry.getKey(),entry.getValue()));
        return values;
    }
    private Stored stored(String command,JsonNode entry) {
        try {
            int expected=version(entry.get("expectedVersion"));var r=entry.get("receipt");
            if(!entry.isObject() || r==null || !r.isObject() || expected==Integer.MAX_VALUE) throw storageUnresolved();
            if(!uuid(r.get("commandId")).equals(command) || !uuid(r.get("measurementId")).equals(text(r,"measurementId"))) throw storageUnresolved();
            String phase=phase(r.get("phase"));int accepted=version(r.get("version"));int layout=version(r.get("requestedLayoutVersion"));
            if(accepted!=expected+1 || !text(r,"status").equals("QUEUED") || !text(r,"dispatchStatus").equals("NOT_DISPATCHED")
                    || !r.path("comparisonPerformed").isBoolean() || r.path("comparisonPerformed").asBoolean()
                    || !r.has("comparisonMeasurementId") || !r.get("comparisonMeasurementId").isNull()) throw storageUnresolved();
            return new Stored(expected,new Accepted(text(r,"measurementId"),command,phase,"QUEUED","NOT_DISPATCHED",Instant.parse(text(r,"requestedAt")),accepted,layout,false,null));
        } catch(ApiProblem | DateTimeException error) {throw storageUnresolved();}
    }
    private String text(JsonNode node,String field) {var value=node.get(field);if(value==null || !value.isTextual()) throw storageUnresolved();return value.textValue();}
    private int version(JsonNode value) {if(value==null || !value.isIntegralNumber() || !value.canConvertToInt() || value.intValue()<0) throw ApiProblem.invalid();return value.intValue();}
    private String phase(JsonNode value) {if(value==null || !value.isTextual() || !PHASES.contains(value.textValue())) throw ApiProblem.invalid();return value.textValue();}
    private String uuid(JsonNode value) {
        if(value==null || !value.isTextual()) throw ApiProblem.invalid();
        try {String input=value.textValue(),canonical=UUID.fromString(input).toString();if(!canonical.equalsIgnoreCase(input)) throw ApiProblem.invalid();return canonical;}
        catch(IllegalArgumentException error) {throw ApiProblem.invalid();}
    }
    private ObjectNode object(JsonNode node) {if(node==null || !node.isObject()) throw storageUnresolved();return (ObjectNode)node;}
    private JsonNode read(String value) {try{return value==null?null:json.readTree(value);}catch(JsonProcessingException error){throw new IllegalStateException("Invalid stored session JSON",error);}}
    private ApiProblem conflict(int version,String reason) {return new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","세션의 최신 상태와 버전을 확인해 주세요.",Map.of("currentVersion",version,"reason",reason));}
    private ApiProblem storageUnresolved() {return new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","기존 기준선 요청 기록의 형식을 확인해야 합니다.",Map.of("policy","BASELINE_REQUEST_STORAGE"));}
    private static AccessDeniedException denied() {return new AccessDeniedException("Baseline access denied");}
    private record Scope(long exam,long period,long room) { }
    private record Period(long exam,String state) { }
    private record Session(long period,long room,String state,int version,boolean snapshot,String control) { }
    private record Stored(int expectedVersion,Accepted receipt) { }
    private record ReadRow(int version,String baseline,String control) { }
}
