package com.signull.service.event;

import static com.signull.service.access.Permission.*;
import static com.signull.service.event.EventActionModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.*;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import com.signull.service.control.SessionEndedEvent;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.*;
import java.util.*;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

/**
 * 기관 본부·기존 본부, 복도 담당자, 배정 고사실 감독관의 확인과 선택 메모를 변경 불가능한 이력으로 저장합니다.
 * <p>확인 종류는 기록자 역할마다 하나입니다: 본부 HQ_ACK, 복도 HALLWAY_ACK, 감독관 PROCTOR_ACK.
 * <p>현장 확인 결과(FIELD_RESULT)는 사건에 조치를 기록할 수 있는 역할 누구나 남기며, 마지막 기록이 사건의 field_result가 됩니다.
 * 앞선 결과는 이력으로 남고, 결과는 종료 보고서 집계에 들어갑니다. 사건 상태(status)는 바꾸지 않습니다.
 * <p>사건 행 잠금 후 권한을 다시 검사하고 동일 requestId의 원 응답을 DB에 함께 보관합니다.
 * 확인을 분석 판정·전달·종결로 해석하지 않으며 분석 revision과 원본 JSON을 변경하지 않습니다.
 */
@Service
public class EventActionService {
    /** 지금 저장하는 확인 종류. FIELD_RESULT 외 나머지(RELAY·CORRECTION)는 정책 미정으로 409입니다. */
    private static final Set<String> ACKS=Set.of("HQ_ACK","HALLWAY_ACK","PROCTOR_ACK");
    /** 현장 확인 결과 값. 종료 보고서(ReportService) 집계와 같은 값입니다. */
    private static final Set<String> FIELD_RESULTS=Set.of("DEVICE_FOUND","NO_DEVICE","INCONCLUSIVE");
    private static final String FIELD_RESULT="FIELD_RESULT";
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    private final Clock clock;
    private final EventStore store;
    private final EventStreamHub hub;
    private final ApplicationEventPublisher events;
    EventActionService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json,Clock clock,EventStore store,EventStreamHub hub,ApplicationEventPublisher events) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;this.clock=clock;this.store=store;this.hub=hub;this.events=events;
    }

    /** 같은 사건의 요청을 직렬화하며 기록자·내용이 같은 재시도에만 원 영수증을 반환합니다. */
    @Transactional
    Receipt create(SignullPrincipal subject,long eventId,Create input) {
        require(subject,eventId,true);
        var event=jdbc.sql("SELECT status,version FROM detection_event WHERE detection_event_id=:id FOR UPDATE")
                .param("id",eventId).query((r,n)->new EventState(r.getString("status"),r.getLong("version")))
                .optional().orElseThrow(EventActionService::denied);
        var principal=require(subject,eventId,true);
        var request=validate(input);
        if(request.type().equals("HQ_ACK") && principal.role()!=SignullPrincipal.Role.HQ && principal.role()!=SignullPrincipal.Role.ORG
                || request.type().equals("HALLWAY_ACK") && principal.role()!=SignullPrincipal.Role.HALLWAY
                || request.type().equals("PROCTOR_ACK") && principal.role()!=SignullPrincipal.Role.PROCTOR
                // 감독관은 자기 확인과 현장 결과만 기록합니다.
                || principal.role()==SignullPrincipal.Role.PROCTOR && !Set.of("PROCTOR_ACK",FIELD_RESULT).contains(request.type())) throw denied();
        if(request.actorType()!=principal.type() || request.actorId()!=principal.subjectId()) throw denied();

        var existing=jdbc.sql("SELECT recorder_operator_id,recorder_organization_id,actor_json::text AS metadata FROM event_action WHERE detection_event_id=:event AND request_id=:request")
                .param("event",eventId).param("request",request.id())
                .query((r,n)->new Existing(r.getObject("recorder_operator_id",Long.class),r.getObject("recorder_organization_id",Long.class),r.getString("metadata"))).optional();
        if(existing.isPresent()) return replay(existing.get(),request,principal);

        if(!ACKS.contains(request.type()) && !request.type().equals(FIELD_RESULT)) throw unresolved("EVENT_ACTION_POLICY");
        if(request.actorName()!=null && !request.actorName().equals(principal.displayName())
                || request.actorRole()!=null && !request.actorRole().equals(principal.role().name())) throw ApiProblem.invalid();
        if(event.version()==Long.MAX_VALUE) throw new ApiProblem(HttpStatus.CONFLICT,"EVENT_STATE_CONFLICT","사건 버전을 갱신할 수 없습니다.",Map.of("reason","VERSION_EXHAUSTED"));

        boolean organization=principal.type()==SignullPrincipal.Type.ORG;
        var metadata=json.createObjectNode().put("schemaVersion",organization?2:1);
        metadata.putObject("actor").put(organization?"organizationId":"operatorId",Long.toString(principal.subjectId()))
                .put("name",principal.displayName()).put("role",principal.role().name());
        metadata.set("canonicalRequest",request.canonical());
        var receipt=jdbc.sql("""
                INSERT INTO event_action(detection_event_id,request_id,action_type,recorder_operator_id,recorder_organization_id,actor_json,result_value,note,acted_at,recorded_at)
                VALUES (:event,:request,:type,:operator,:organization,CAST(:metadata AS jsonb),:result,:note,:acted,:recorded)
                RETURNING event_action_id,recorded_at
                """).param("event",eventId).param("request",request.id()).param("type",request.type())
                .param("operator",organization?null:principal.subjectId(),java.sql.Types.BIGINT)
                .param("organization",organization?principal.subjectId():null,java.sql.Types.BIGINT)
                .param("metadata",metadata.toString()).param("result",request.result(),java.sql.Types.VARCHAR).param("note",request.note(),java.sql.Types.VARCHAR)
                .param("acted",java.sql.Timestamp.from(request.actedAt())).param("recorded",java.sql.Timestamp.from(clock.instant()))
                .query((r,n)->new Receipt(r.getString("event_action_id"),r.getTimestamp("recorded_at").toInstant(),event.status())).single();
        metadata.set("receipt",json.valueToTree(receipt));
        jdbc.sql("UPDATE event_action SET actor_json=CAST(:metadata AS jsonb) WHERE event_action_id=:id")
                .param("metadata",metadata.toString()).param("id",Long.parseLong(receipt.actionId())).update();
        // 현장 결과만 사건의 field_result를 바꿉니다(확인은 이력만). 결과가 null이면 기존 값을 유지합니다.
        jdbc.sql("UPDATE detection_event SET version=version+1,field_result=COALESCE(:result,field_result),updated_at=:at WHERE detection_event_id=:id")
                .param("result",request.result(),java.sql.Types.VARCHAR)
                .param("at",java.sql.Timestamp.from(clock.instant())).param("id",eventId).update();
        // 교시가 끝난 뒤 들어온 현장 결과는 종료 보고서 새 개정판에 반영합니다(미처리 사건 처리, S15P31B104-217).
        if(request.type().equals(FIELD_RESULT)) {
            var session=jdbc.sql("SELECT s.session_id,s.state FROM detection_event d JOIN exam_room_session s ON s.session_id=d.session_id WHERE d.detection_event_id=:id")
                    .param("id",eventId).query((r,n)->Map.entry(r.getLong(1),r.getString(2))).single();
            // 종료 보고서 생성과 같은 경로(ReportService.onSessionEnded, 커밋 뒤). 원천이 바뀌었으면 새 개정판이 된다
            if("ENDED".equals(session.getValue())) events.publishEvent(new SessionEndedEvent(session.getKey()));
        }
        publishAfterCommit(eventId,receipt,request,principal);
        return receipt;
    }

    /** 본부 전달·감독관 응답을 화면이 바로 알도록 커밋 뒤 ACTION_RECORDED를 보냅니다. 보내기 실패는 저장 결과를 바꾸지 않습니다. */
    private void publishAfterCommit(long eventId,Receipt receipt,Validated request,SignullPrincipal principal) {
        var action=json.createObjectNode().put("actionId",receipt.actionId()).put("actionType",request.type())
                .put("result",request.result()).put("note",request.note()).put("actedAt",request.actedAt().toString());
        action.putObject("actor").put("role",principal.role().name()).put("name",principal.displayName());
        var message=store.actionMessage(eventId,action);
        if(!TransactionSynchronizationManager.isSynchronizationActive()) {hub.publish(message);return;}
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override public void afterCommit() {hub.publish(message);}
        });
    }

    /** 현재 권한을 재검사하여 이력을 조회합니다. 알 수 없는 과거 수행자는 보완하지 않고 null로 반환합니다. */
    @Transactional(readOnly=true)
    CursorPage<Action> list(SignullPrincipal subject,long eventId,ListQuery query) {
        require(subject,eventId,false);
        var rows=jdbc.sql("SELECT * FROM event_action WHERE detection_event_id=:event AND event_action_id>:after ORDER BY event_action_id LIMIT :limit")
                .param("event",eventId).param("after",query.afterId()).param("limit",query.limit()+1).query((r,n)->action(r)).list();
        require(subject,eventId,false);
        return CursorPage.of(rows,query,resource(eventId),Action::actionId);
    }

    static String resource(long eventId) {return "event-"+eventId+"-actions";}

    private SignullPrincipal require(SignullPrincipal subject,long event,boolean write) {
        Permission permission=write?ACTION_WRITE:EVENT_READ;
        var principal=access.requireCapability(subject,permission);
        auth.scope(principal);
        access.requireEvent(principal,event,permission);
        return principal;
    }
    private Receipt replay(Existing stored,Validated request,SignullPrincipal principal) {
        Long recorder=principal.type()==SignullPrincipal.Type.ORG?stored.organizationId():stored.operatorId();
        if(!Objects.equals(recorder,principal.subjectId())) throw payloadConflict();
        var metadata=object(stored.metadata());
        if(!knownSchema(metadata)
                || !metadata.path("canonicalRequest").isObject() || !metadata.path("receipt").isObject()) throw unresolved("EVENT_ACTION_RECEIPT_STORAGE");
        if(!metadata.path("canonicalRequest").equals(request.canonical())) throw payloadConflict();
        try {
            var saved=metadata.path("receipt");
            if(!saved.path("actionId").isTextual() || !saved.path("recordedAt").isTextual() || !saved.path("eventStatus").isTextual()) throw unresolved("EVENT_ACTION_RECEIPT_STORAGE");
            var receipt=json.treeToValue(saved,Receipt.class);
            ListQuery.id(receipt.actionId());
            if(receipt.recordedAt()==null || !Set.of("OPEN","REVIEWING","RELAYED","CLOSED").contains(receipt.eventStatus())) throw unresolved("EVENT_ACTION_RECEIPT_STORAGE");
            return receipt;
        } catch(JsonProcessingException | IllegalArgumentException error) {throw unresolved("EVENT_ACTION_RECEIPT_STORAGE");}
        catch(ApiProblem error) {throw unresolved("EVENT_ACTION_RECEIPT_STORAGE");}
    }
    private Validated validate(Create input) {
        String id=text(input.requestId(),36),type=text(input.actionType(),30),time=text(input.actedAt(),40);
        UUID request;
        Instant actedAt;
        try {
            request=UUID.fromString(id);
            if(!request.toString().equalsIgnoreCase(id) || !time.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]{1,9})?Z") || time.startsWith("0000")) throw ApiProblem.invalid();
            actedAt=Instant.parse(time);
        } catch(IllegalArgumentException | DateTimeException error) {throw ApiProblem.invalid();}
        if(!ACKS.contains(type) && !Set.of("RELAY","FIELD_RESULT","CORRECTION").contains(type)) throw ApiProblem.invalid();
        if(input.actor()==null || !input.actor().isObject()) throw ApiProblem.invalid();
        boolean organization=present(input.actor().get("organizationId"));
        if(organization==present(input.actor().get("operatorId"))) throw ApiProblem.invalid();
        String actorIdField=organization?"organizationId":"operatorId";
        long actor=ListQuery.id(text(input.actor().get(actorIdField),19));
        String actorName=optionalText(input.actor().get("name"),100),actorRole=optionalText(input.actor().get("role"),30),note=optionalText(input.note(),4000);
        if(ACKS.contains(type)) {
            for(var field:Arrays.asList(input.recipient(),input.channel(),input.result(),input.correctsActionId())) if(present(field)) throw ApiProblem.invalid();
        }
        String result=null;
        if(type.equals(FIELD_RESULT)) {
            result=text(input.result(),30);
            if(!FIELD_RESULTS.contains(result)) throw ApiProblem.invalid();
            for(var field:Arrays.asList(input.recipient(),input.channel(),input.correctsActionId())) if(present(field)) throw ApiProblem.invalid();
        }
        var canonical=json.createObjectNode().put("actionType",type).put("actedAt",actedAt.toString()).put("note",note);
        canonical.putObject("actor").put(actorIdField,Long.toString(actor)).put("name",actorName).put("role",actorRole);
        // 미정 조치는 저장하지 않으며 기존 requestId의 다른 내용은 충돌로 구분합니다.
        canonical.set("recipient",input.recipient()==null?json.nullNode():input.recipient());
        canonical.set("channel",input.channel()==null?json.nullNode():input.channel());
        canonical.set("result",input.result()==null?json.nullNode():input.result());
        canonical.set("correctsActionId",input.correctsActionId()==null?json.nullNode():input.correctsActionId());
        return new Validated(request,type,actedAt,organization?SignullPrincipal.Type.ORG:SignullPrincipal.Type.OPERATOR,actor,actorName,actorRole,result,note,canonical);
    }
    private Action action(ResultSet r) throws SQLException {
        var metadata=object(r.getString("actor_json"));Actor actor=null;
        var snapshot=metadata.path("actor");
        boolean organization=metadata.path("schemaVersion").asInt()==2;
        String idField=organization?"organizationId":"operatorId";
        if(knownSchema(metadata) && snapshot.isObject()
                && snapshot.path(idField).isTextual() && snapshot.path("name").isTextual() && snapshot.path("role").isTextual()) {
            String id=snapshot.get(idField).asText();
            actor=new Actor(organization?null:id,organization?id:null,snapshot.get("name").asText(),snapshot.get("role").asText());
        }
        return new Action(r.getString("event_action_id"),r.getString("detection_event_id"),r.getString("request_id"),r.getString("action_type"),
                r.getString("recorder_operator_id"),r.getString("recorder_organization_id"),actor,r.getString("result_value"),r.getString("note"),r.getString("corrects_action_id"),
                r.getTimestamp("acted_at").toInstant(),r.getTimestamp("recorded_at").toInstant());
    }
    private ObjectNode object(String value) {
        try {var node=json.readTree(value);if(node instanceof ObjectNode obj) return obj;throw unresolved("EVENT_ACTION_STORAGE");}
        catch(JsonProcessingException error) {throw unresolved("EVENT_ACTION_STORAGE");}
    }
    private static boolean knownSchema(ObjectNode metadata) {
        var version=metadata.path("schemaVersion");
        return version.isIntegralNumber() && version.canConvertToInt() && (version.intValue()==1 || version.intValue()==2);
    }
    private static boolean present(JsonNode value) {return value!=null && !value.isNull();}
    private static String optionalText(JsonNode value,int max) {return present(value)?text(value,max):null;}
    private static String text(JsonNode value,int max) {
        if(value==null || !value.isTextual() || value.textValue().isBlank() || value.textValue().length()>max || value.textValue().indexOf(0)>=0) throw ApiProblem.invalid();
        return value.textValue();
    }
    private static ApiProblem unresolved(String policy) {return new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","조치 처리 계약이 확정되지 않았습니다.",Map.of("policy",policy));}
    private static ApiProblem payloadConflict() {return new ApiProblem(HttpStatus.CONFLICT,"COMMAND_PAYLOAD_CONFLICT","같은 requestId의 기록자 또는 요청 내용이 다릅니다.",Map.of());}
    private static AccessDeniedException denied() {return new AccessDeniedException("Event action access denied");}
    private record EventState(String status,long version) { }
    private record Existing(Long operatorId,Long organizationId,String metadata) { }
    private record Validated(UUID id,String type,Instant actedAt,SignullPrincipal.Type actorType,long actorId,String actorName,String actorRole,String result,String note,ObjectNode canonical) { }
}
