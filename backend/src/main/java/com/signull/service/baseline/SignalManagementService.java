package com.signull.service.baseline;

import static com.signull.service.access.Permission.*;
import static com.signull.service.baseline.SignalManagementModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Types;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 시험 준비 중인 세션의 허용 신호와 해제 이력을 관리합니다.
 * <p>허용은 담당자의 수동 확인 기록이며 측정 성공이나 기준선 통과를 뜻하지 않습니다.
 * 시험/교시 NO KEY UPDATE → 방 UPDATE → 세션 UPDATE 순서로 잠그고 현재 권한을 재검사합니다.
 * 결과 스키마와 decision 계약이 미정인 신호 검토는 성공 상태를 저장하지 않습니다.
 */
@Service
public class SignalManagementService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    private final Clock clock;
    SignalManagementService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json,Clock clock) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;this.clock=clock;
    }

    /** 수동 확인한 세션 키를 등록합니다. 활성 중복을 덮어쓰거나 실제 관측 여부를 추정하지 않습니다. */
    @Transactional
    Changed register(SignullPrincipal subject,long sessionId,Register input) {
        String key=signalKey(input.signalKey()),type=token(input.signalType(),20),label=text(input.label(),100),reason=text(input.reason(),Integer.MAX_VALUE);
        var locked=lock(subject,sessionId);var principal=locked.principal();
        boolean duplicate=jdbc.sql("SELECT EXISTS(SELECT 1 FROM allowed_device WHERE session_id=:session AND signal_type=:type AND signal_key=:key AND revoked_at IS NULL)")
                .param("session",sessionId).param("type",type).param("key",key).query(Boolean.class).single();
        if(duplicate) throw new ApiProblem(HttpStatus.CONFLICT,"ALLOWED_DEVICE_CONFLICT","같은 세션에 이미 허용된 신호입니다.",Map.of());
        requireVersionCapacity(locked.version());
        var actor=actor(principal);
        var device=jdbc.sql("""
                INSERT INTO allowed_device(session_id,signal_key,signal_type,label,reason,registered_by,actor_json,registered_at)
                VALUES (:session,:key,:type,:label,:reason,:operator,CAST(:actor AS jsonb),:at) RETURNING *
                """).param("session",sessionId).param("key",key).param("type",type).param("label",label).param("reason",reason)
                .param("operator",principal.type()==SignullPrincipal.Type.OPERATOR?principal.subjectId():null,Types.BIGINT)
                .param("actor",actor.toString()).param("at",java.sql.Timestamp.from(clock.instant())).query((r,n)->device(r)).single();
        increment(sessionId);
        return Changed.of(device,locked.version()+1);
    }

    /** 원본 등록 정보를 보존하고 해제 시각·기록자를 남깁니다. 같은 행의 재해제는 버전을 올리지 않습니다. */
    @Transactional
    Revoked revoke(SignullPrincipal subject,long sessionId,long allowedId) {
        var locked=lock(subject,sessionId);
        var stored=jdbc.sql("SELECT * FROM allowed_device WHERE session_id=:session AND allowed_device_id=:id FOR UPDATE")
                .param("session",sessionId).param("id",allowedId).query((r,n)->new Stored(device(r),r.getString("actor_json"))).optional().orElseThrow(SignalManagementService::denied);
        if(stored.device().revokedAt()!=null) return Revoked.of(stored.device(),locked.version());
        requireVersionCapacity(locked.version());var at=clock.instant();
        if(at.isBefore(stored.device().registeredAt())) throw new ApiProblem(HttpStatus.CONFLICT,"ALLOWED_DEVICE_STATE_CONFLICT","등록 시각을 확인해야 합니다.",Map.of("reason","REGISTRATION_TIME_IN_FUTURE"));
        var metadata=object(stored.actor());
        if(metadata.has("revocation")) throw new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","기존 해제 기록 형식을 확인해야 합니다.",Map.of("policy","ALLOWED_DEVICE_REVOCATION_STORAGE"));
        metadata.putObject("revocation").put("schemaVersion",1).put("at",at.toString()).set("actor",actor(locked.principal()));
        var device=jdbc.sql("UPDATE allowed_device SET revoked_at=:at,actor_json=CAST(:actor AS jsonb) WHERE allowed_device_id=:id AND session_id=:session RETURNING *")
                .param("at",java.sql.Timestamp.from(at)).param("actor",metadata.toString()).param("id",allowedId).param("session",sessionId).query((r,n)->device(r)).single();
        increment(sessionId);
        return Revoked.of(device,locked.version()+1);
    }

    /** 활성·해제 이력을 세션 범위로 조회합니다. 등록자 내부 metadata나 원시 MAC은 응답하지 않습니다. */
    @Transactional(readOnly=true)
    CursorPage<Device> list(SignullPrincipal subject,long sessionId,ListQuery query) {
        require(subject,sessionId,false);
        var rows=jdbc.sql("SELECT * FROM allowed_device WHERE session_id=:session AND allowed_device_id>:after ORDER BY allowed_device_id LIMIT :limit")
                .param("session",sessionId).param("after",query.afterId()).param("limit",query.limit()+1).query((r,n)->device(r)).list();
        // 보존된 레거시 데이터에도 동일한 공개 경계를 적용하되 원본을 수정하거나 지우지 않습니다.
        for(var row:rows) {
            try {signalKey(json.getNodeFactory().textNode(row.signalKey()));token(json.getNodeFactory().textNode(row.signalType()),20);}
            catch(ApiProblem error) {throw new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","기존 허용 신호의 식별자 형식을 확인해야 합니다.",Map.of("policy","ALLOWED_DEVICE_SIGNAL_STORAGE"));}
        }
        require(subject,sessionId,false);
        return CursorPage.of(rows,query,resource(sessionId),Device::allowedDeviceId);
    }

    /** 미정인 decision·결과 스키마를 추정하지 않고 준비·버전을 검증한 뒤 정책 미확정을 응답합니다. */
    @Transactional
    void review(SignullPrincipal subject,long sessionId,Review input) {
        text(input.measurementId(),Integer.MAX_VALUE);signalKey(input.signalKey());text(input.decision(),Integer.MAX_VALUE);
        if(input.reason()!=null && !input.reason().isNull()) text(input.reason(),Integer.MAX_VALUE);
        int expected=version(input.expectedVersion());
        var locked=lock(subject,sessionId);
        if(locked.version()!=expected) throw conflict(locked.version(),"VERSION_MISMATCH");
        throw new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","신호 검토 결정과 측정 결과 계약을 먼저 확정해야 합니다.",Map.of("currentVersion",locked.version(),"policyResolved",false,
                "blockers",List.of("BASELINE_REVIEW_DECISIONS_UNRESOLVED","BASELINE_RESULT_SCHEMA_UNRESOLVED")));
    }

    static String resource(long sessionId) {return "allowed-devices-"+sessionId;}
    private Locked lock(SignullPrincipal subject,long sessionId) {
        require(subject,sessionId,true);
        var scope=jdbc.sql("SELECT ep.exam_id,s.period_id,s.exam_room_id FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id WHERE s.session_id=:id")
                .param("id",sessionId).query((r,n)->new Scope(r.getLong(1),r.getLong(2),r.getLong(3))).optional().orElseThrow(SignalManagementService::denied);
        String exam=jdbc.sql("SELECT status FROM exam WHERE exam_id=:id FOR NO KEY UPDATE").param("id",scope.exam()).query(String.class).single();
        var period=jdbc.sql("SELECT exam_id,status FROM exam_period WHERE period_id=:id FOR NO KEY UPDATE").param("id",scope.period()).query((r,n)->new Period(r.getLong(1),r.getString(2))).single();
        jdbc.sql("SELECT exam_room_id FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",scope.room()).query(Long.class).single();
        var session=jdbc.sql("SELECT period_id,exam_room_id,state,version,config_snapshot IS NOT NULL FROM exam_room_session WHERE session_id=:id FOR UPDATE")
                .param("id",sessionId).query((r,n)->new Session(r.getLong(1),r.getLong(2),r.getString(3),r.getInt(4),r.getBoolean(5))).single();
        var principal=require(subject,sessionId,true);
        if(scope.period()!=session.period() || scope.room()!=session.room() || scope.exam()!=period.exam()) throw conflict(session.version(),"CONTEXT_CHANGED");
        if(!Set.of("PREPARING","READY").contains(exam) || !period.state().equals("PREPARING") || !session.state().equals("PREPARING")) throw conflict(session.version(),"NOT_PREPARING");
        if(session.snapshot()) throw conflict(session.version(),"SNAPSHOT_ALREADY_EXISTS");
        return new Locked(principal,session.version());
    }
    private SignullPrincipal require(SignullPrincipal subject,long sessionId,boolean write) {
        var permission=write?PREPARATION_WRITE:SESSION_READ;
        access.requireSession(subject,sessionId,permission);var principal=access.requireCapability(subject,permission);auth.scope(principal);return principal;
    }
    private void increment(long sessionId) {jdbc.sql("UPDATE exam_room_session SET version=version+1 WHERE session_id=:id").param("id",sessionId).update();}
    private void requireVersionCapacity(int version) {if(version==Integer.MAX_VALUE) throw conflict(version,"VERSION_EXHAUSTED");}
    private ObjectNode actor(SignullPrincipal principal) {return json.createObjectNode().put("type",principal.type().name()).put("id",Long.toString(principal.subjectId())).put("organizationId",Long.toString(principal.organizationId()));}
    private Device device(ResultSet row) throws SQLException {
        return new Device(Long.toString(row.getLong("allowed_device_id")),Long.toString(row.getLong("session_id")),"SESSION",row.getString("signal_key"),row.getString("signal_type"),row.getString("label"),row.getString("reason"),row.getTimestamp("registered_at").toInstant(),row.getTimestamp("revoked_at")==null?null:row.getTimestamp("revoked_at").toInstant());
    }
    private ObjectNode object(String value) {
        try {var node=json.readTree(value);if(!node.isObject()) throw ApiProblem.invalid();return (ObjectNode)node;}
        catch(JsonProcessingException error) {throw new IllegalStateException("Invalid stored actor JSON",error);}
    }
    private String text(JsonNode value,int max) {
        if(value==null || !value.isTextual()) throw ApiProblem.invalid();var text=value.textValue();
        if(text.isBlank() || text.codePointCount(0,text.length())>max || text.indexOf('\0')>=0) throw ApiProblem.invalid();return text;
    }
    private String token(JsonNode value,int max) {var text=text(value,max);if(text.codePoints().anyMatch(c->Character.isWhitespace(c)||Character.isSpaceChar(c)||Character.isISOControl(c))) throw ApiProblem.invalid();return text;}
    private String signalKey(JsonNode value) {
        var key=token(value,128);
        if(key.matches("(?i)([0-9a-f]{2}[:-]){5}[0-9a-f]{2}|[0-9a-f]{12}|([0-9a-f]{4}\\.){2}[0-9a-f]{4}")) throw ApiProblem.invalid();return key;
    }
    private int version(JsonNode value) {if(value==null || !value.isIntegralNumber() || !value.canConvertToInt() || value.intValue()<0) throw ApiProblem.invalid();return value.intValue();}
    private ApiProblem conflict(int version,String reason) {return new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","세션의 최신 상태와 버전을 확인해 주세요.",Map.of("currentVersion",version,"reason",reason));}
    private static AccessDeniedException denied() {return new AccessDeniedException("Signal management access denied");}
    private record Scope(long exam,long period,long room) { }
    private record Period(long exam,String state) { }
    private record Session(long period,long room,String state,int version,boolean snapshot) { }
    private record Locked(SignullPrincipal principal,int version) { }
    private record Stored(Device device,String actor) { }
}
