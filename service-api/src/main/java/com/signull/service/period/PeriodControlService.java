package com.signull.service.period;

import static com.signull.service.access.Permission.PERIOD_CONTROL;
import static com.signull.service.period.PeriodControlModels.Operation;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.ApiProblem;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 본부의 시작·종료 요청에 대해 현재 권한·교시·세션·준비 자료를 검증합니다.
 * <p>시험/교시 NO KEY UPDATE → 고사실 ID UPDATE → 세션 ID UPDATE 순서로 잠그고 권한을 다시 확인합니다.
 * 준비 완료 출처와 명령 저장·ACK·재전송 계약이 미정이므로 접수 영수증·진행 상태·종료 시각을 기록하지 않습니다.
 */
@Service
public class PeriodControlService {
    private static final List<String> COMMAND_BLOCKERS=List.of("COMMAND_PERSISTENCE_CONTRACT_UNRESOLVED",
            "COMMAND_ACK_POLICY_UNRESOLVED","COMMAND_RETRY_POLICY_UNRESOLVED");
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    PeriodControlService(JdbcClient jdbc,AccessPolicy access,AuthStore auth) {this.jdbc=jdbc;this.access=access;this.auth=auth;}

    /** 알려진 상태 오류를 먼저 확인하고 미정 제어 계약을409로 차단합니다. 어떤 업무 테이블에도 쓰지 않습니다. */
    @Transactional
    void request(SignullPrincipal subject,long periodId,Operation operation,JsonNode commandId,JsonNode reason) {
        require(subject,periodId);
        uuid(commandId);
        if(reason!=null && !reason.isNull() && (!reason.isTextual() || reason.textValue().isBlank()
                || reason.textValue().length()>4000 || reason.textValue().indexOf(0)>=0)) throw ApiProblem.invalid();
        long examId=jdbc.sql("SELECT exam_id FROM exam_period WHERE period_id=:id").param("id",periodId)
                .query(Long.class).optional().orElseThrow(PeriodControlService::denied);
        String examState=jdbc.sql("SELECT status FROM exam WHERE exam_id=:id FOR NO KEY UPDATE").param("id",examId)
                .query(String.class).optional().orElseThrow(PeriodControlService::denied);
        var period=jdbc.sql("SELECT exam_id,status FROM exam_period WHERE period_id=:id FOR NO KEY UPDATE").param("id",periodId)
                .query((r,n)->new Period(r.getLong("exam_id"),r.getString("status"))).optional().orElseThrow(PeriodControlService::denied);
        require(subject,periodId);
        if(period.examId()!=examId) throw denied();

        var references=jdbc.sql("SELECT session_id,exam_room_id FROM exam_room_session WHERE period_id=:period ORDER BY session_id")
                .param("period",periodId).query((r,n)->new Reference(r.getLong(1),r.getLong(2))).list();
        for(long roomId:new TreeSet<>(references.stream().map(Reference::roomId).toList())) {
            access.requireRoom(subject,roomId,PERIOD_CONTROL);
            jdbc.sql("SELECT exam_room_id FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",roomId)
                    .query(Long.class).optional().orElseThrow(PeriodControlService::denied);
        }
        var sessions=jdbc.sql("""
                SELECT session_id,exam_room_id,state,config_snapshot IS NOT NULL AS snapshot,
                baseline_json IS NOT NULL AS baseline,started_at IS NOT NULL AS started,ended_at IS NOT NULL AS ended
                FROM exam_room_session WHERE period_id=:period ORDER BY session_id FOR UPDATE
                """).param("period",periodId).query((r,n)->new Session(r.getLong("session_id"),r.getLong("exam_room_id"),r.getString("state"),
                        r.getBoolean("snapshot"),r.getBoolean("baseline"),r.getBoolean("started"),r.getBoolean("ended"))).list();
        require(subject,periodId);
        for(var session:sessions) access.requireSession(subject,session.id(),PERIOD_CONTROL);
        if(!references.equals(sessions.stream().map(s->new Reference(s.id(),s.roomId())).toList()))
            throw conflict(periodId,period.state(),"CONTEXT_CHANGED");
        if(sessions.isEmpty()) throw conflict(periodId,period.state(),"NO_SESSIONS");
        if(examState.equals("ENDED")) throw conflict(periodId,period.state(),"EXAM_ENDED");

        if(operation==Operation.START) {
            if(!Set.of("PREPARING","READY").contains(period.state())) throw conflict(periodId,period.state(),"START_NOT_ALLOWED");
            if(sessions.stream().anyMatch(s->!Set.of("PREPARING","READY").contains(s.state()) || s.started() || s.ended()))
                throw conflict(periodId,period.state(),"SESSION_STATE_MISMATCH");
        } else if(!Set.of("STARTING","RUNNING","STOPPING").contains(period.state()))
            throw conflict(periodId,period.state(),"STOP_NOT_ALLOWED");

        var blockers=new ArrayList<>(COMMAND_BLOCKERS);
        var sessionIssues=new ArrayList<SessionIssue>();
        if(operation==Operation.START) {
            blockers.addAll(List.of("READINESS_POLICY_UNRESOLVED","PARTIAL_START_POLICY_UNRESOLVED"));
            for(var session:sessions) {
                var issues=new ArrayList<String>();
                if(!session.state().equals("READY")) issues.add("SESSION_NOT_READY");
                if(!session.snapshot()) issues.add("CONFIG_SNAPSHOT_REQUIRED");
                if(!session.baseline()) issues.add("BASELINE_REQUIRED");
                if(!issues.isEmpty()) sessionIssues.add(new SessionIssue(Long.toString(session.id()),session.state(),List.copyOf(issues)));
            }
        } else blockers.add("IN_FLIGHT_COMMAND_ORDER_UNRESOLVED");
        String code=sessionIssues.isEmpty()?"POLICY_UNRESOLVED":"PREPARATION_INCOMPLETE";
        throw new ApiProblem(HttpStatus.CONFLICT,code,"교시 제어에 필요한 준비·명령 처리 계약을 확인해야 합니다.",
                Map.of("periodId",Long.toString(periodId),"periodState",period.state(),"operation",operation.name(),"policyResolved",false,
                        "blockers",List.copyOf(blockers),"sessions",List.copyOf(sessionIssues)));
    }

    private void require(SignullPrincipal subject,long periodId) {
        var principal=access.requireCapability(subject,PERIOD_CONTROL);
        auth.scope(principal);
        access.requirePeriod(principal,periodId,PERIOD_CONTROL);
    }
    private void uuid(JsonNode value) {
        if(value==null || !value.isTextual()) throw ApiProblem.invalid();
        try {if(!UUID.fromString(value.textValue()).toString().equalsIgnoreCase(value.textValue())) throw ApiProblem.invalid();}
        catch(IllegalArgumentException error) {throw ApiProblem.invalid();}
    }
    private ApiProblem conflict(long period,String state,String reason) {
        return new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","교시와 고사실 세션의 현재 상태를 확인해 주세요.",
                Map.of("periodId",Long.toString(period),"periodState",state,"reason",reason));
    }
    private static AccessDeniedException denied() {return new AccessDeniedException("Period control access denied");}
    private record Period(long examId,String state) { }
    private record Reference(long id,long roomId) { }
    private record Session(long id,long roomId,String state,boolean snapshot,boolean baseline,boolean started,boolean ended) { }
    private record SessionIssue(String sessionId,String state,List<String> blockers) { }
}
