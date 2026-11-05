package com.signull.service.control;

import java.net.URI;
import java.net.http.*;
import java.time.*;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 영속 명령을 짧은 임대로 가져오고 네트워크 호출을 트랜잭션 밖에서 수행합니다.
 * <p>전송은 최소 한 번입니다. 수신자는 명령 UUID 멱등성과 세대 순서를 지켜야 하며 HTTP 성공만으로 적용을 확정하지 않습니다.
 */
@Component
class CommandDispatcher {
    private final JdbcClient jdbc;private final TransactionTemplate transaction;private final ControlProperties policy;private final Clock clock;private final HttpClient http;
    CommandDispatcher(JdbcClient jdbc,PlatformTransactionManager tx,ControlProperties policy,Clock clock,HttpClient http){this.jdbc=jdbc;this.transaction=new TransactionTemplate(tx);this.policy=policy;this.clock=clock;this.http=http;}
    @Scheduled(fixedDelayString="${control.poll-delay-ms:1000}")
    void poll(){if(!policy.dispatchEnabled())return;for(int i=0;i<16&&dispatchOnce();i++){/* 한 주기 최대 16건: 누적 요청이 스케줄러를 독점하지 않습니다. */}}
    boolean dispatchOnce(){
        // 설정이 없으면 명령은 보존합니다. 개발 환경에서 외부 서비스로 추정 전송하지 않습니다.
        if(policy.analysisBaseUrl().isBlank()||policy.outboundToken().isBlank())return false;
        var claimed=transaction.execute(status->claim());if(claimed==null)return false;
        if(claimed.payload()==null)return true;
        int code=0;String error=null;
        try{
            String base=policy.analysisBaseUrl().replaceAll("/+$","");
            var request=HttpRequest.newBuilder(URI.create(base+"/internal/v1/sessions/"+claimed.session()+"/commands/"+claimed.id()))
                .timeout(policy.httpTimeout()).header("Content-Type","application/json").header("Authorization","Bearer "+policy.outboundToken())
                .PUT(HttpRequest.BodyPublishers.ofString(claimed.payload())).build();
            var response=http.send(request,HttpResponse.BodyHandlers.ofInputStream());
            try(var body=response.body()){code=response.statusCode();}
        }catch(InterruptedException interrupted){Thread.currentThread().interrupt();error="TRANSPORT_INTERRUPTED";}
        catch(java.io.IOException | IllegalArgumentException failure){error="TRANSPORT_UNAVAILABLE";}
        final int response=code;final String failure=error;
        transaction.executeWithoutResult(status->finish(claimed,response,failure));return true;
    }
    private Claim claim(){
        var now=clock.instant().atOffset(ZoneOffset.UTC);
        var row=jdbc.sql("""
            SELECT command_id::text,session_id,payload_json::text,round_attempts,attempts
            FROM session_control_command WHERE state IN ('QUEUED','WAITING_ACK') AND next_attempt_at<=:now
            AND (lease_until IS NULL OR lease_until<=:now) ORDER BY next_attempt_at,session_id
            FOR UPDATE SKIP LOCKED LIMIT 1
            """).param("now",now).query((r,n)->new Pending(r.getString(1),r.getLong(2),r.getString(3),r.getInt(4),r.getInt(5))).optional();
        if(row.isEmpty())return null;var p=row.get();
        if(p.round()>=policy.maxAttempts()||p.attempts()==Integer.MAX_VALUE){
            jdbc.sql("UPDATE session_control_command SET state='FAILED',last_error='ACK_TIMEOUT',lease_id=NULL,lease_until=NULL WHERE command_id=CAST(:id AS uuid)").param("id",p.id()).update();return new Claim(p.id(),p.session(),null,null,p.round());
        }
        String lease=UUID.randomUUID().toString();
        jdbc.sql("UPDATE session_control_command SET lease_id=CAST(:lease AS uuid),lease_until=:until,attempts=attempts+1,round_attempts=round_attempts+1 WHERE command_id=CAST(:id AS uuid)")
            .param("lease",lease).param("until",now.plus(policy.leaseDuration())).param("id",p.id()).update();return new Claim(p.id(),p.session(),p.payload(),lease,p.round()+1);
    }
    private void finish(Claim command,int response,String transportError){
        boolean accepted=transportError==null&&(response==200||response==202);
        boolean retryable=transportError!=null||response==408||response==429||response>=500;
        String state=accepted?"WAITING_ACK":retryable&&command.round()<policy.maxAttempts()?"QUEUED":"FAILED";
        String error=accepted?null:transportError!=null?transportError:"HTTP_"+response;
        var next=clock.instant().plus(accepted?policy.ackTimeout():policy.retryDelay()).atOffset(ZoneOffset.UTC);
        // ACK 또는 STOP이 임대를 지웠다면 늦은 HTTP 완료가 확정 결과를 덮어쓰지 않습니다.
        jdbc.sql("""
            UPDATE session_control_command SET state=:state,last_error=:error,next_attempt_at=:next,lease_id=NULL,lease_until=NULL
            WHERE command_id=CAST(:id AS uuid) AND lease_id=CAST(:lease AS uuid) AND state IN ('QUEUED','WAITING_ACK')
            """).param("state",state).param("error",error).param("next",next).param("id",command.id()).param("lease",command.lease()).update();
    }
    private record Pending(String id,long session,String payload,int round,int attempts){}
    private record Claim(String id,long session,String payload,String lease,int round){}
}
