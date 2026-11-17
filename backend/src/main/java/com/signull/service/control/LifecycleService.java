package com.signull.service.control;

import static com.signull.service.access.Permission.PERIOD_CONTROL;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.ApiProblem;
import java.nio.charset.StandardCharsets;
import java.time.*;
import java.util.*;

import org.slf4j.LoggerFactory;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 영속 접수·세션별 명령과 실제 적용 결과를 분리합니다. 네트워크 I/O는 전송 작업자가 트랜잭션 밖에서 수행합니다. */
@Service
public class LifecycleService {
    private final JdbcClient jdbc;private final ControlJson json;private final LifecycleStore store;private final PreparationEvidenceService preparation;
    private final AccessPolicy access;private final AuthStore auth;private final Clock clock;private final ControlProperties policy;private final ApplicationEventPublisher events;
    LifecycleService(JdbcClient jdbc,ControlJson json,LifecycleStore store,PreparationEvidenceService preparation,AccessPolicy access,AuthStore auth,Clock clock,ControlProperties policy,ApplicationEventPublisher events){this.events=events;this.jdbc=jdbc;this.json=json;this.store=store;this.preparation=preparation;this.access=access;this.auth=auth;this.clock=clock;this.policy=policy;
        // 분석 서버 주소가 비어 즉시 종료 모드로 뜬 것을 기동 로그에 남긴다. 운영에서 주소가 빠진 실수를 알아챌 수 있게 한다
        if(policy.appliesLocally())LoggerFactory.getLogger(LifecycleService.class).warn("control.analysis-base-url 이 비어 교시 시작·종료를 분석 서버 확인 없이 바로 적용합니다(control.apply-without-analysis=true).");}

    /** 현재 본부 권한을 재검사하고 동일 요청의 최초 영수증을 재사용합니다.
     * @param subject 인증 주체
     * @param period 대상 교시
     * @param operation START 또는 STOP
     * @param commandValue 교시 범위 UUID
     * @param reason 선택 종료 사유
     * @return 영속 접수 영수증. 실제 완료 응답이 아닙니다.
     */
    @Transactional
    public JsonNode request(SignullPrincipal subject,long period,String operation,JsonNode commandValue,JsonNode reason){
        require(subject,period);String command=json.uuid(commandValue);var fingerprint=json.object().put("periodId",Long.toString(period)).put("operation",operation);
        if(reason!=null&&!reason.isNull())fingerprint.put("reason",json.text(json.object().set("value",reason),"value",4000));
        String payloadHash=json.hash(fingerprint);var locked=store.lock(period);var principal=requireAll(subject,locked);
        var existing=jdbc.sql("SELECT request_record_id,payload_hash,receipt_json::text FROM period_control_request WHERE period_id=:period AND command_id=CAST(:id AS uuid)").param("period",period).param("id",command).query((r,n)->new Receipt(r.getLong(1),r.getString(2),json.read(r.getString(3)))).optional();
        if(existing.isPresent()){
            if(!existing.get().hash().equals(payloadHash))throw payloadConflict();
            for(long id:jdbc.sql("SELECT session_id FROM session_control_command WHERE request_record_id=:id").param("id",existing.get().id()).query(Long.class).list()){
                access.requireSession(subject,id,PERIOD_CONTROL);if(store.periodFor(id)!=period)throw ControlJson.conflict("CONTEXT_CHANGED");
            }return existing.get().data();
        }
        if(locked.sessions().isEmpty())throw ControlJson.conflict("NO_SESSIONS");if(locked.examState().equals("ENDED"))throw ControlJson.conflict("EXAM_ENDED");
        boolean start=operation.equals("START");
        // 분석 서버가 설정되지 않은 환경(개발 서버 등)에서는 시작·종료를 접수와 동시에 적용합니다(종료 S15P31B104-217, 시작 S15P31B104-222).
        boolean local=policy.appliesLocally();
        // 세션·영수증에 남길 상태. 바로 적용하면 시작은 RUNNING, 종료는 ENDED 입니다
        String next=start?(local?"RUNNING":"STARTING"):(local?"ENDED":"STOPPING");
        if(start){
            if(!Set.of("PREPARING","READY").contains(locked.periodState()))throw ControlJson.conflict("START_NOT_ALLOWED");
            if(locked.sessions().stream().anyMatch(s->!Set.of("PREPARING","READY").contains(s.state())||s.started()!=null||s.ended()!=null))throw ControlJson.conflict("SESSION_STATE_MISMATCH");
            var failures=json.object().putArray("sessions");
            // 바로 시작할 때는 준비 증거를 낼 분석 서버가 없으므로 준비 검사를 하지 않습니다. 본부가 시작을 누른 시점의 배치·센서를 구성으로 고정합니다
            if(!local)for(var s:locked.sessions()){
                var blockers=preparation.startBlockers(s,locked.rooms().get(s.roomId()));if(!s.state().equals("READY"))blockers.add("SESSION_NOT_READY");
                if(!blockers.isEmpty()){var entry=failures.addObject().put("sessionId",Long.toString(s.id()));var list=entry.putArray("blockers");new LinkedHashSet<>(blockers).forEach(list::add);}
            }
            if(!failures.isEmpty())throw new ApiProblem(HttpStatus.CONFLICT,"PREPARATION_INCOMPLETE","모든 고사실의 현재 준비 증거가 필요합니다.",Map.of("sessions",failures,"policyResolved",true,"periodId",Long.toString(period),"operation",operation));
            for(var room:locked.rooms().keySet())if(jdbc.sql("SELECT EXISTS(SELECT 1 FROM exam_room_session WHERE exam_room_id=:room AND period_id<>:period AND state IN ('STARTING','RUNNING','STOPPING'))").param("room",room).param("period",period).query(Boolean.class).single())throw ControlJson.conflict("ROOM_IN_USE");
        }else if(local){
            // 분석 서버가 없으므로 준비 중·준비 완료 교시도 종료합니다. 이미 끝난 세션은 그대로 둡니다.
            if(!Set.of("PREPARING","READY","STARTING","RUNNING","STOPPING").contains(locked.periodState()))throw ControlJson.conflict("STOP_NOT_ALLOWED");
            // 다만 시작하지 않은(준비 중·준비 완료) 교시가 예정 시작 전이면 끝내지 않습니다. 앞 교시를 끝낸 직후 다음 교시를 잘못 눌러도
            // 탐지 전에 잠기지 않게 합니다. 이미 시작 명령을 받은 교시는 예정 시각과 상관없이 끝낼 수 있어야 하므로 막지 않습니다
            Instant scheduledStart=jdbc.sql("SELECT scheduled_start FROM exam_period WHERE period_id=:id").param("id",period)
                .query((r,n)->r.getObject(1,OffsetDateTime.class).toInstant()).single();
            if(Set.of("PREPARING","READY").contains(locked.periodState())&&clock.instant().isBefore(scheduledStart))throw ControlJson.conflict("PERIOD_NOT_STARTED");
        }else{
            if(!Set.of("STARTING","RUNNING","STOPPING").contains(locked.periodState()))throw ControlJson.conflict("STOP_NOT_ALLOWED");
            if(locked.periodState().equals("STOPPING"))throw ControlJson.conflict("STOP_ALREADY_REQUESTED");
            if(locked.sessions().stream().anyMatch(s->s.snapshot()==null||s.snapshot().path("schemaVersion").asInt()!=2||!Set.of("STARTING","RUNNING").contains(s.state())))
                throw new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","새 제어 계약으로 시작하지 않은 세션은 별도 이관이 필요합니다.",Map.of("policy","LEGACY_CONTROL_MIGRATION"));
        }
        if(locked.sessions().stream().anyMatch(s->s.version()==Integer.MAX_VALUE))throw ControlJson.conflict("VERSION_EXHAUSTED");
        long last=jdbc.sql("SELECT COALESCE(MAX(generation),0) FROM period_control_request WHERE period_id=:id").param("id",period).query(Long.class).single();if(last==Long.MAX_VALUE)throw ControlJson.conflict("GENERATION_EXHAUSTED");long generation=last+1;
        Instant now=clock.instant();var receipt=json.object().put("periodId",Long.toString(period)).put("commandId",command).put("state",next).put("acceptedAt",now.toString()).put("generation",generation);
        if(!start)receipt.put("effectiveAt",now.toString());var children=receipt.putArray("sessions");receipt.putArray("failures");
        var payloads=new LinkedHashMap<String,ObjectNode>();
        var targets=locked.sessions().stream().filter(s->!local||!s.state().equals("ENDED")).toList();
        var frozen=new HashMap<Long,JsonNode>();
        for(var s:targets){
            JsonNode snapshot=s.snapshot()!=null?s.snapshot():start&&local?preparation.localSnapshot(s,locked.rooms().get(s.roomId())):json.object();frozen.put(s.id(),snapshot);
            String child=UUID.nameUUIDFromBytes((period+":"+command+":"+s.id()+":"+operation).getBytes(StandardCharsets.UTF_8)).toString(),hash=snapshot.path("configHash").asText();
            children.addObject().put("sessionId",Long.toString(s.id())).put("commandId",child).put("generation",generation).put("configHash",hash).put("state",next);
            var payload=json.object().put("schemaVersion",1).put("sessionId",Long.toString(s.id())).put("commandId",child).put("generation",generation).put("type",operation).put("configHash",hash).put("dataKind",s.dataKind());
            payload.set("configSnapshot",snapshot);payload.set("allowedSignals",snapshot.path("allowedSignals"));if(!start)payload.put("effectiveAt",now.toString());payloads.put(child,payload);
        }
        var actor=json.object().put("type",principal.type().name()).put("id",Long.toString(principal.subjectId())).put("role",principal.role().name());
        long record=jdbc.sql("""
            INSERT INTO period_control_request(period_id,command_id,operation,generation,payload_hash,receipt_json,actor_json,accepted_at,effective_at)
            VALUES(:period,CAST(:command AS uuid),:op,:generation,:hash,CAST(:receipt AS jsonb),CAST(:actor AS jsonb),:now,:effective) RETURNING request_record_id
            """).param("period",period).param("command",command).param("op",operation).param("generation",generation).param("hash",payloadHash).param("receipt",receipt.toString()).param("actor",actor.toString()).param("now",now.atOffset(ZoneOffset.UTC)).param("effective",start?null:now.atOffset(ZoneOffset.UTC)).query(Long.class).single();
        if (!start) {
            jdbc.sql("""
                UPDATE session_control_command
                SET state='SUPERSEDED', lease_id=NULL, lease_until=NULL
                WHERE operation='START'
                  AND session_id IN (SELECT session_id FROM exam_room_session WHERE period_id=:period)
                  AND state IN ('QUEUED','WAITING_ACK','FAILED')
                  AND result_hash IS NULL
                """).param("period", period).update();
        }
        for(var entry:payloads.entrySet()){
            var payload=entry.getValue();long session=Long.parseLong(payload.path("sessionId").asText());var s=locked.session(session);
            // 로컬 적용은 분석 결과 대신 서비스가 적용했다는 결과를 함께 남겨 재전송·재시도 대상에서 뺍니다.
            var applied=local?json.object().put("state","APPLIED").put("generation",generation).put("configHash",payload.path("configHash").asText()).put("acknowledgedAt",now.toString()).put("appliedBy","SERVICE_WITHOUT_ANALYSIS"):null;
            jdbc.sql("""
                INSERT INTO session_control_command(command_id,request_record_id,session_id,generation,config_hash,operation,state,payload_json,next_attempt_at,created_at,result_hash,result_json)
                VALUES(CAST(:id AS uuid),:request,:session,:generation,:hash,:op,:state,CAST(:payload AS jsonb),:now,:now,:resultHash,CAST(:result AS jsonb))
                """).param("id",entry.getKey()).param("request",record).param("session",session).param("generation",generation).param("hash",payload.path("configHash").asText()).param("op",operation)
                .param("state",local?"APPLIED":"QUEUED").param("payload",payload.toString()).param("now",now.atOffset(ZoneOffset.UTC))
                .param("resultHash",applied==null?null:json.hash(applied),java.sql.Types.VARCHAR).param("result",applied==null?null:applied.toString(),java.sql.Types.VARCHAR).update();
            var control=(ObjectNode)s.control().deepCopy();var life=json.lifecycle(control);life.put("activeCommandId",entry.getKey()).put("generation",generation).put("analysisState",next);
            if(local)life.put("appliedBy","SERVICE_WITHOUT_ANALYSIS");control.set("lifecycle",life);
            // 앞서 접수만 된 종료(STOPPING)를 이어서 끝낼 때는 처음 종료 시각을 유지합니다.
            Instant ended=start?null:s.ended()!=null&&local?s.ended():now;
            // 준비(READY) 전에 끝나는 세션은 설정 스냅샷이 없다. PREPARING 밖의 상태는 스냅샷이 필요하므로(ck_exam_room_session_2) 준비 없이 끝났다는 표시만 남긴다
            // 분석 서버 없이 바로 끝내는 세션은 시작 명령을 적용할 곳이 없어 시작 시각이 비어 있다. 보고서 시간 범위를 위해 교시 예정 시작 시각(종료보다 늦으면 종료 시각)을 남긴다
            // 바로 시작하는 세션은 시작 시각을 접수 시각으로, 준비 없이 시작하면 위에서 고정한 구성을 스냅샷으로 남긴다
            JsonNode fallback=start?frozen.get(session):json.object().put("endedWithoutPreparation",true);
            jdbc.sql("UPDATE exam_room_session SET state=:state,control_json=CAST(:control AS jsonb),ended_at=:ended,config_snapshot=COALESCE(config_snapshot,CAST(:fallback AS jsonb)),"
                +"started_at=CASE WHEN :localStart THEN :now WHEN :localStop THEN COALESCE(started_at,LEAST((SELECT p.scheduled_start FROM exam_period p WHERE p.period_id=exam_room_session.period_id),:ended)) ELSE started_at END,version=version+1 WHERE session_id=:id")
                .param("state",next).param("control",control.toString()).param("ended",ended==null?null:ended.atOffset(ZoneOffset.UTC))
                .param("fallback",fallback.toString()).param("localStart",local&&start).param("localStop",local&&!start).param("now",now.atOffset(ZoneOffset.UTC)).param("id",session).update();
        }store.aggregate(period,locked.examId());
        // 종료가 커밋되면 세션마다 종료 보고서를 만든다(ReportService.onSessionEnded)
        if(local&&!start)for(var s:targets)events.publishEvent(new SessionEndedEvent(s.id()));
        return receipt;
    }

    @Transactional
    JsonNode result(long id,String commandValue,JsonNode input){
        String command=json.uuid(json.object().put("value",commandValue).get("value"));var locked=store.lock(store.periodFor(id));var s=locked.session(id);
        var row=jdbc.sql("SELECT * FROM session_control_command WHERE command_id=CAST(:id AS uuid) AND session_id=:session FOR UPDATE").param("id",command).param("session",id)
            .query((r,n)->new Command(r.getLong("generation"),r.getString("config_hash"),r.getString("operation"),r.getString("state"),r.getString("result_hash"),r.getObject("created_at",OffsetDateTime.class).toInstant())).optional().orElseThrow(()->ControlJson.conflict("COMMAND_NOT_FOUND"));
        String state=json.text(input,"state",20);if(!Set.of("APPLIED","FAILED").contains(state))throw ApiProblem.invalid();long generation=json.integer(input,"generation");String hash=json.text(input,"configHash",64);Instant acknowledged=json.instant(input,"acknowledgedAt");
        if(generation!=row.generation()||!hash.equals(row.hash()))throw ControlJson.conflict("COMMAND_CONTEXT_MISMATCH");
        if(acknowledged.isAfter(clock.instant().plus(policy.clockSkew()))||acknowledged.isBefore(row.created().minus(policy.clockSkew())))throw ApiProblem.invalid();
        var normalized=json.object().put("state",state).put("generation",generation).put("configHash",hash).put("acknowledgedAt",acknowledged.toString());
        if(state.equals("FAILED")){String error=json.text(input,"errorCode",64);if(!error.matches("[A-Z0-9_]+"))throw ApiProblem.invalid();normalized.put("errorCode",error);}
        String resultHash=json.hash(normalized);if(row.resultHash()!=null){if(!row.resultHash().equals(resultHash))throw payloadConflict();return resultView(command,row.state(),s.state(),false);}
        var life=json.lifecycle(s.control());long current=jdbc.sql("SELECT COALESCE(MAX(generation),0) FROM period_control_request WHERE period_id=:id").param("id",locked.periodId()).query(Long.class).single();
        if(row.state().equals("SUPERSEDED")||current!=generation||!life.path("activeCommandId").asText().equals(command))return resultView(command,"SUPERSEDED",s.state(),true);
        if(!Set.of("STARTING","STOPPING").contains(s.state())||(row.operation().equals("START")&&!s.state().equals("STARTING"))||(row.operation().equals("STOP")&&!s.state().equals("STOPPING")))throw ControlJson.conflict("ACK_STATE_MISMATCH");
        if(s.version()==Integer.MAX_VALUE)throw ControlJson.conflict("VERSION_EXHAUSTED");
        jdbc.sql("UPDATE session_control_command SET state=:state,result_hash=:hash,result_json=CAST(:result AS jsonb),last_error=:error,lease_id=NULL,lease_until=NULL WHERE command_id=CAST(:id AS uuid)")
            .param("state",state).param("hash",resultHash).param("result",normalized.toString()).param("error",state.equals("FAILED")?normalized.path("errorCode").asText():null).param("id",command).update();
        String next=state.equals("FAILED")?s.state():row.operation().equals("START")?"RUNNING":"ENDED";
        var control=(ObjectNode)s.control().deepCopy();life.put("analysisState",state.equals("FAILED")?"FAILED":next);control.set("lifecycle",life);
        jdbc.sql("UPDATE exam_room_session SET state=:state,control_json=CAST(:control AS jsonb),started_at=CASE WHEN :start THEN :now ELSE started_at END,version=version+1 WHERE session_id=:id")
            .param("state",next).param("control",control.toString()).param("start",state.equals("APPLIED")&&row.operation().equals("START")).param("now",clock.instant().atOffset(ZoneOffset.UTC)).param("id",id).update();store.aggregate(locked.periodId(),locked.examId());
        // 종료 확인이 커밋된 뒤 보고서를 만든다(REPORT-03 자동 생성). 실패해도 종료 기록은 그대로 둔다
        if(next.equals("ENDED")&&!s.state().equals("ENDED"))events.publishEvent(new SessionEndedEvent(id));
        return resultView(command,state,next,false);
    }

    /** 본부가 저장된 명령 상태를 조회하며 내부 payload·자격은 반환하지 않습니다.
     * @param subject 인증 주체
     * @param period 대상 교시
     * @param command 교시 요청 UUID
     * @return 최초 접수와 현재 세션별 전송·적용 상태
     */
    @Transactional(readOnly=true)
    public JsonNode status(SignullPrincipal subject,long period,String command){require(subject,period);String id=json.uuid(json.object().put("id",command).get("id"));return statusRows(subject,period,id);}
    private JsonNode statusRows(SignullPrincipal subject,long period,String command){
        var request=jdbc.sql("SELECT request_record_id,receipt_json::text FROM period_control_request WHERE period_id=:period AND command_id=CAST(:id AS uuid)").param("period",period).param("id",command).query((r,n)->new Receipt(r.getLong(1),"",json.read(r.getString(2)))).optional().orElseThrow(()->ControlJson.conflict("COMMAND_NOT_FOUND"));
        var result=json.object();result.set("receipt",request.data());var list=result.putArray("sessions");
        jdbc.sql("SELECT * FROM session_control_command WHERE request_record_id=:id ORDER BY session_id").param("id",request.id()).query((r,n)->{
            long session=r.getLong("session_id");access.requireSession(subject,session,PERIOD_CONTROL);if(store.periodFor(session)!=period)throw ControlJson.conflict("CONTEXT_CHANGED");
            var node=list.addObject().put("sessionId",Long.toString(session)).put("commandId",r.getString("command_id")).put("generation",r.getLong("generation")).put("state",r.getString("state")).put("attempts",r.getInt("attempts"));if(r.getString("last_error")!=null)node.put("errorCode",r.getString("last_error"));return 0;
        }).list();require(subject,period);return result;
    }
    /** 전송 실패만 같은 ID로 재시도합니다. 분석이 확정한 FAILED나 이전 세대는 재실행하지 않습니다.
     * @param subject 인증 주체
     * @param period 대상 교시
     * @param command 최초 교시 요청 UUID
     * @return 현재 명령 상태
     */
    @Transactional
    public JsonNode retry(SignullPrincipal subject,long period,String command){
        require(subject,period);var locked=store.lock(period);requireAll(subject,locked);String id=json.uuid(json.object().put("id",command).get("id"));
        var record=jdbc.sql("SELECT request_record_id,generation,operation FROM period_control_request WHERE period_id=:period AND command_id=CAST(:id AS uuid)").param("period",period).param("id",id).query((r,n)->new Request(r.getLong(1),r.getLong(2),r.getString(3))).optional().orElseThrow(()->ControlJson.conflict("COMMAND_NOT_FOUND"));
        long current=jdbc.sql("SELECT COALESCE(MAX(generation),0) FROM period_control_request WHERE period_id=:id").param("id",period).query(Long.class).single();if(record.generation()!=current)throw ControlJson.conflict("COMMAND_SUPERSEDED");
        if(jdbc.sql("SELECT EXISTS(SELECT 1 FROM session_control_command WHERE request_record_id=:id AND state='FAILED' AND result_hash IS NOT NULL)").param("id",record.id()).query(Boolean.class).single())throw ControlJson.conflict("COMMAND_RESULT_FINAL");
        jdbc.sql("UPDATE session_control_command SET state='QUEUED',round_attempts=0,next_attempt_at=:now,lease_id=NULL,lease_until=NULL,last_error=NULL WHERE request_record_id=:id AND state='FAILED' AND result_hash IS NULL").param("now",clock.instant().atOffset(ZoneOffset.UTC)).param("id",record.id()).update();return statusRows(subject,period,id);
    }
    private JsonNode resultView(String command,String state,String sessionState,boolean ignored){return json.object().put("commandId",command).put("state",state).put("sessionState",sessionState).put("ignored",ignored);}
    private SignullPrincipal require(SignullPrincipal p,long period){var current=access.requireCapability(p,PERIOD_CONTROL);auth.scope(current);access.requirePeriod(current,period,PERIOD_CONTROL);return current;}
    private SignullPrincipal requireAll(SignullPrincipal p,LifecycleStore.Locked lock){var current=require(p,lock.periodId());for(var s:lock.sessions())access.requireSession(current,s.id(),PERIOD_CONTROL);return current;}
    private ApiProblem payloadConflict(){return new ApiProblem(HttpStatus.CONFLICT,"COMMAND_PAYLOAD_CONFLICT","동일 명령의 내용이 다릅니다.",Map.of());}
    private record Receipt(long id,String hash,JsonNode data){}
    private record Request(long id,long generation,String operation){}
    private record Command(long generation,String hash,String operation,String state,String resultHash,Instant created){}
}
