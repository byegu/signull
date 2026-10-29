package com.signull.service.session;

import static com.signull.service.access.Permission.PREPARATION_WRITE;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.ApiProblem;
import com.signull.service.room.LayoutValidator;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 준비 완료 요청의 권한·버전·저장 사실을 검증합니다.
 * <p>센서·기준선·분석의 신뢰할 수 있는 통과 계약이 없어 현재는 차단 사유를 반환하며 READY를 쓰지 않습니다.
 * 시험/교시 NO KEY UPDATE → 방 UPDATE → 세션 UPDATE 순서로 잠그고 잠금 대기 후 권한을 재검사합니다.
 */
@Service
public class PreparationService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    private final LayoutValidator validator;
    PreparationService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json,LayoutValidator validator) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;this.validator=validator;
    }

    @Transactional
    void requestReady(SignullPrincipal subject,long sessionId,SessionModels.Ready input) {
        var expected=input.expectedVersion();
        if(expected==null || !expected.isIntegralNumber() || !expected.canConvertToInt() || expected.intValue()<0) throw ApiProblem.invalid();
        access.requireSession(subject,sessionId,PREPARATION_WRITE);
        auth.scope(access.requireCapability(subject,PREPARATION_WRITE));
        var ids=jdbc.sql("""
                SELECT ep.exam_id,s.period_id,s.exam_room_id FROM exam_room_session s
                JOIN exam_period ep ON ep.period_id=s.period_id WHERE s.session_id=:id
                """).param("id",sessionId).query((rs,n)->new Scope(rs.getLong(1),rs.getLong(2),rs.getLong(3))).optional().orElseThrow(PreparationService::denied);
        String exam=jdbc.sql("SELECT status FROM exam WHERE exam_id=:id FOR NO KEY UPDATE").param("id",ids.exam()).query(String.class).single();
        var period=jdbc.sql("SELECT exam_id,status FROM exam_period WHERE period_id=:id FOR NO KEY UPDATE").param("id",ids.period())
                .query((rs,n)->new Period(rs.getLong(1),rs.getString(2))).single();
        var room=jdbc.sql("SELECT layout_json::text,layout_confirmed FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",ids.room())
                .query((rs,n)->new Room(rs.getString(1),rs.getBoolean(2))).single();
        var session=jdbc.sql("SELECT period_id,exam_room_id,state,version,config_snapshot IS NOT NULL,baseline_json IS NOT NULL FROM exam_room_session WHERE session_id=:id FOR UPDATE")
                .param("id",sessionId).query((rs,n)->new Session(rs.getLong(1),rs.getLong(2),rs.getString(3),rs.getInt(4),rs.getBoolean(5),rs.getBoolean(6))).single();
        access.requireSession(subject,sessionId,PREPARATION_WRITE);
        auth.scope(access.requireCapability(subject,PREPARATION_WRITE));
        if(session.period()!=ids.period() || session.room()!=ids.room() || period.exam()!=ids.exam()) throw conflict(session.version(),"CONTEXT_CHANGED");
        if(session.version()!=expected.intValue()) throw conflict(session.version(),"VERSION_MISMATCH");
        if(!Set.of("PREPARING","READY").contains(exam) || !period.state().equals("PREPARING") || !session.state().equals("PREPARING")) throw conflict(session.version(),"NOT_PREPARING");
        if(session.snapshot()) throw conflict(session.version(),"SNAPSHOT_ALREADY_EXISTS");
        var blockers=new ArrayList<String>();
        if(!room.confirmed()) blockers.add("LAYOUT_NOT_CONFIRMED");
        try {validator.validate(read(room.layout()));} catch(ApiProblem error) {blockers.add("LAYOUT_INVALID");}
        if(!session.baseline()) blockers.add("BASELINE_REQUIRED");
        // FE mock이나 임의 baseline.valid/센서 수를 실제 통과 기준으로 해석하지 않습니다.
        blockers.addAll(List.of("MINIMUM_SENSOR_COUNT_UNRESOLVED","SENSOR_READINESS_POLICY_UNRESOLVED",
                "BASELINE_PASS_CRITERIA_UNRESOLVED","ANALYSIS_READINESS_UNVERIFIED"));
        throw new ApiProblem(HttpStatus.CONFLICT,"PREPARATION_INCOMPLETE","준비 기준 또는 검증 자료가 아직 확정되지 않았습니다.",
                Map.of("currentVersion",session.version(),"policyResolved",false,"blockers",List.copyOf(blockers)));
    }
    private JsonNode read(String value) {try{return json.readTree(value);}catch(JsonProcessingException error){throw new IllegalStateException("Invalid stored layout JSON",error);}}
    private ApiProblem conflict(int version,String reason) {return new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","세션의 최신 상태와 버전을 확인해 주세요.",Map.of("currentVersion",version,"reason",reason));}
    private static AccessDeniedException denied() {return new AccessDeniedException("Preparation access denied");}
    private record Scope(long exam,long period,long room) { }
    private record Period(long exam,String state) { }
    private record Room(String layout,boolean confirmed) { }
    private record Session(long period,long room,String state,int version,boolean snapshot,boolean baseline) { }
}
