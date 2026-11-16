package com.signull.service.control;

import static org.assertj.core.api.Assertions.*;
import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.net.URI;
import java.time.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.*;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.context.annotation.*;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

@Tag("integration") @Testcontainers @DirtiesContext
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.service-token=test-only-analysis-service-key-32-bytes-minimum",
    "control.dispatch-enabled=false","control.apply-without-analysis=false"})
@Import(LifecycleApiIntegrationTest.TimeConfig.class)
class LifecycleApiIntegrationTest {
    static final String SERVICE="test-only-analysis-service-key-32-bytes-minimum";
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r) {r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @TestConfiguration static class TimeConfig {@Bean @Primary TestClock testClock(){return new TestClock();}}
    static class TestClock extends Clock {Instant now=Instant.parse("2026-11-04T01:00:00Z");public ZoneId getZone(){return ZoneOffset.UTC;}public Clock withZone(ZoneId zone){return this;}public Instant instant(){return now;}void advance(long seconds){now=now.plusSeconds(seconds);}}
    @Autowired TestClock clock; @Autowired TestRestTemplate http; @Autowired JdbcTemplate db; @Autowired JwtEncoder encoder; @Autowired ObjectMapper json;
    @Autowired org.springframework.transaction.PlatformTransactionManager transactions;
    @Autowired org.springframework.jdbc.core.simple.JdbcClient jdbc;
    String hq,org,hall;
    @Test void httpReceiptIsNotAppliedAndTimeoutRetryUsesFrozenPayload() throws Exception {
        prepare(1);prepare(2);var start=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),hq);code(start,202,null);
        var bodies=new java.util.concurrent.CopyOnWriteArrayList<String>();var keys=new java.util.concurrent.CopyOnWriteArrayList<String>();
        var server=com.sun.net.httpserver.HttpServer.create(new java.net.InetSocketAddress(java.net.InetAddress.getLoopbackAddress(),0),0);
        server.createContext("/internal/v1/sessions/",x->{bodies.add(new String(x.getRequestBody().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8));keys.add(x.getRequestHeaders().getFirst("Authorization"));x.sendResponseHeaders(202,-1);x.close();});server.start();
        try(var client=java.net.http.HttpClient.newHttpClient()) {
            var props=new ControlProperties(4,Duration.ofSeconds(30),Duration.ofMinutes(5),Duration.ofSeconds(10),Duration.ofSeconds(30),Duration.ofSeconds(5),Duration.ofSeconds(2),Duration.ofSeconds(5),Duration.ofSeconds(10),Duration.ofSeconds(30),3,false,"http://localhost:"+server.getAddress().getPort(),SERVICE,SERVICE,true);
            var worker=new CommandDispatcher(jdbc,transactions,props,clock,client);
            assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isFalse();
            state(1,"STARTING");assertThat(keys).containsOnly("Bearer "+SERVICE);assertThat(bodies).hasSize(2);
            clock.advance(11);assertThat(worker.dispatchOnce()).isTrue();assertThat(bodies.get(2)).isIn(bodies.get(0),bodies.get(1));
            assertThat(db.queryForObject("SELECT count(*) FROM session_control_command WHERE state='APPLIED'",Integer.class)).isZero();
            var child=start.getBody().path("data").path("sessions").get(0);ack(child,"APPLIED");
            assertThat(db.queryForObject("SELECT state FROM session_control_command WHERE command_id=CAST(? AS uuid)",String.class,child.path("commandId").asText())).isEqualTo("APPLIED");
        }finally{server.stop(0);}
    }

    @BeforeEach void fixtures() {
        clock.now=Instant.parse("2026-11-04T01:00:00Z");db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'기관','one','unused'),(2,'외부','two','unused')");
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(1,1,'시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING')");
        db.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES(1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부',now(),now()+interval '1 hour','PREPARING')");
        String layout="{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":10,\"depth\":8,\"height\":3,\"boundary\":[[0,0],[10,0],[10,8],[0,8]],\"objects\":[],\"seats\":[],\"zones\":[]}";
        for(int room=1;room<=3;room++) {
            db.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_confirmed) VALUES(?,?,?,CAST(? AS jsonb),true)",room,room==3?2:1,"방"+room,layout);
            db.update("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json) VALUES(?,?,?,'PREPARING','LIVE','{\"preserve\":true}')",room,room==3?2:1,room);
            for(int n=0;n<4;n++) db.update("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES(?,?,?, ?,CAST(? AS jsonb),CAST(? AS jsonb),'UNKNOWN')",room==3?2:1,room,"NODE-"+room+"-"+n,"센서"+n,"{\"x\":"+(n%2==0?1:9)+",\"y\":"+(n<2?1:7)+",\"z\":2,\"enabled\":true}","{\"hardware\":{\"ble\":true},\"validated\":{\"bleAdvertisementScan\":true},\"fixtureOnly\":false}");
        }
        db.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES(1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,2,'외부본부','HQ')");
        db.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES(2,1,1)");
        hq=token("OPERATOR",1);org=token("ORG",1);hall=token("OPERATOR",2);
    }
    @Test void trustedEvidenceCreatesReadyAndFrozenSnapshotThenActualAckControlsState() {
        var one=prepare(1);prepare(2);
        String request=UUID.randomUUID().toString();var start=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",request),hq);code(start,202,null);
        var receipt=start.getBody().path("data");assertThat(receipt.path("sessions").size()).isEqualTo(2);state(1,"STARTING");
        var duplicate=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",request),hq);code(duplicate,202,null);assertThat(duplicate.getBody().path("data")).isEqualTo(receipt);
        ack(receipt.path("sessions").get(0),"APPLIED");state(1,"STARTING");ack(receipt.path("sessions").get(1),"APPLIED");state(1,"RUNNING");
        var stop=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString(),"reason","교시 종료"),hq);code(stop,202,null);state(1,"STOPPING");
        var stopped=stop.getBody().path("data");assertThat(stopped.path("effectiveAt").asText()).isEqualTo(clock.instant().toString());
        stopped.path("sessions").forEach(s->ack(s,"APPLIED"));state(1,"ENDED");
        // 종료 확인이 커밋되면 세션마다 종료 보고서가 자동으로 하나 생긴다
        assertThat(db.queryForList("SELECT r.status FROM exam_report r JOIN exam_room_session s ON s.session_id=r.session_id WHERE s.period_id=1",String.class))
                .hasSize(stopped.path("sessions").size()).containsOnly("COMPLETED");
        assertThat(db.queryForObject("SELECT config_snapshot->>'configHash' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo(one.path("configHash").asText());
        assertThat(db.queryForObject("SELECT control_json->>'preserve' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
    }
    @Test void internalProtocolRejectsUserTokensAndMissingOrWrongServiceKeys() {
        String path="/internal/v1/sessions/1/preparation-context";
        for(String key:Arrays.asList(null,hq,org,"wrong")) code(call(HttpMethod.GET,path,null,key),401,"AUTH_REQUIRED");
        code(call(HttpMethod.GET,path,null,SERVICE),200,null);
    }
    @Test void unpreparedOrCrossScopeRequestsNeverCreateCommands() {
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),hq),409,"PREPARATION_INCOMPLETE");
        for(String bearer:List.of(token("ORG",2),hall,token("OPERATOR",3)))code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),bearer),403,"ACCESS_DENIED");
    }
    @Test void staleEvidenceBlocksStartUntilSameFrozenBaselineIsRefreshed() throws Exception {
        prepare(1);prepare(2);clock.advance(31);
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),hq),409,"PREPARATION_INCOMPLETE");
        for(long id:List.of(1L,2L)){
            var report=storedReport(id);report.put("reportId",UUID.randomUUID().toString()).put("checkedAt",clock.instant().toString());report.path("nodes").forEach(n->((ObjectNode)n).put("heartbeatAt",clock.instant().toString()));
            code(call(HttpMethod.PUT,"/internal/v1/sessions/"+id+"/preparation-evidence",report,SERVICE),200,null);
        }
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),hq),202,null);
    }
    @Test void readySnapshotCannotBeChangedByNewEvidenceAndDuplicateReportIsStable() throws Exception {
        prepare(1);var report=storedReport(1);var first=call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",report,SERVICE);code(first,200,null);
        var changed=report.deepCopy();changed.put("analysisReady",false);code(call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",changed,SERVICE),409,"COMMAND_PAYLOAD_CONFLICT");
        report.put("reportId",UUID.randomUUID().toString());((ObjectNode)report.path("phases").get(0)).put("completedAt",clock.instant().toString());
        code(call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",report,SERVICE),409,"SESSION_STATE_CONFLICT");
        var view=call(HttpMethod.GET,"/api/v1/sessions/1",null,org);code(view,200,null);assertThat(view.getBody().path("data").path("readiness").path("ready").asBoolean()).isTrue();
    }
    @Test void stopDuringStartingSupersedesLateStartAndRepeatedAcksNeverRewriteCutoff() {
        prepare(1);prepare(2);var start=start();var stop=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),hq);code(stop,202,null);var receipt=stop.getBody().path("data");
        start.path("sessions").forEach(c->ack(c,"APPLIED"));state(1,"STOPPING");
        receipt.path("sessions").forEach(c->{ack(c,"APPLIED");ack(c,"APPLIED");});state(1,"ENDED");
        assertThat(db.queryForObject("SELECT count(*) FROM exam_report r JOIN exam_room_session s ON s.session_id=r.session_id WHERE s.period_id=1",Integer.class)).isEqualTo(receipt.path("sessions").size());
        assertThat(db.queryForObject("SELECT count(DISTINCT ended_at) FROM exam_room_session WHERE period_id=1",Integer.class)).isEqualTo(1);
        code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",receipt.path("commandId").asText()),hq),202,null);
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",receipt.path("commandId").asText()),hq),409,"COMMAND_PAYLOAD_CONFLICT");
    }
    @Test void conflictingOrForeignAckCannotChangeRunningAndFinalFailureRequiresStop() {
        prepare(1);prepare(2);var start=start();var child=start.path("sessions").get(0);
        var body=ackBody(child,"FAILED");body.put("errorCode","CONFIG_NOT_SUPPORTED");var path=ackPath(child);code(call(HttpMethod.PUT,path,body,SERVICE),200,null);code(call(HttpMethod.PUT,path,body,SERVICE),200,null);
        code(call(HttpMethod.PUT,path,ackBody(child,"APPLIED"),SERVICE),409,"COMMAND_PAYLOAD_CONFLICT");
        code(call(HttpMethod.POST,"/api/v1/periods/1/commands/"+start.path("commandId").asText()+"/retry",null,hq),409,"SESSION_STATE_CONFLICT");
        state(1,"STARTING");code(call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),hq),202,null);

        var status = call(HttpMethod.GET, "/api/v1/periods/1/commands/" + start.path("commandId").asText(), null, hq);
        code(status, 200, null);
        var sessions = status.getBody().at("/data/sessions");
        assertThat(sessions.get(0).path("state").asText()).isEqualTo("FAILED");
        assertThat(sessions.get(0).path("errorCode").asText()).isEqualTo("CONFIG_NOT_SUPPORTED");
        assertThat(sessions.get(1).path("state").asText()).isEqualTo("SUPERSEDED");

        var replay = call(HttpMethod.PUT, path, body, SERVICE);
        code(replay, 200, null);
        assertThat(replay.getBody().at("/data/state").asText()).isEqualTo("FAILED");
        state(1, "STOPPING");
    }
    @Test void concurrentSameUuidCreatesOneRequestAndScopeIsCheckedOnStatusAndRetry() throws Exception {
        prepare(1);prepare(2);String id=UUID.randomUUID().toString();var gate=new java.util.concurrent.CountDownLatch(1);
        try(var pool=java.util.concurrent.Executors.newVirtualThreadPerTaskExecutor()){
            var a=pool.submit(()->{gate.await();return call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",id),hq);});var b=pool.submit(()->{gate.await();return call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",id),hq);});gate.countDown();
            var aa=a.get(10,java.util.concurrent.TimeUnit.SECONDS);var bb=b.get(10,java.util.concurrent.TimeUnit.SECONDS);code(aa,202,null);code(bb,202,null);assertThat(aa.getBody().path("data")).isEqualTo(bb.getBody().path("data"));
        }
        assertThat(db.queryForObject("SELECT count(*) FROM period_control_request",Integer.class)).isEqualTo(1);
        for(String key:List.of(hall,token("OPERATOR",3),token("ORG",2))){code(call(HttpMethod.GET,"/api/v1/periods/1/commands/"+id,null,key),403,"ACCESS_DENIED");code(call(HttpMethod.POST,"/api/v1/periods/1/commands/"+id+"/retry",null,key),403,"ACCESS_DENIED");}
        var status=call(HttpMethod.GET,"/api/v1/periods/1/commands/"+id,null,hq);code(status,200,null);assertThat(status.getBody().toString()).doesNotContain("actor_json","payload_json",SERVICE);
    }
    @Test void organizationControlsOwnedPeriodAndRecordsActualIdentityWithoutBypassingAcks() throws Exception {
        String id=UUID.randomUUID().toString();
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",id),org),409,"PREPARATION_INCOMPLETE");
        prepare(1);prepare(2);
        var response=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",id),org);code(response,202,null);
        state(1,"STARTING");
        var actor=json.readTree(db.queryForObject("SELECT actor_json::text FROM period_control_request",String.class));
        assertThat(actor.path("type").asText()).isEqualTo("ORG");
        assertThat(actor.path("id").asText()).isEqualTo("1");
        assertThat(actor.path("role").asText()).isEqualTo("ORG");
        code(call(HttpMethod.GET,"/api/v1/periods/1/commands/"+id,null,org),200,null);
        code(call(HttpMethod.POST,"/api/v1/periods/1/commands/"+id+"/retry",null,org),202,null);
        for(String action:List.of("start","stop"))
            code(call(HttpMethod.POST,"/api/v1/periods/2/"+action,Map.of("commandId",UUID.randomUUID().toString()),org),403,"ACCESS_DENIED");
        response.getBody().at("/data/sessions").forEach(c->ack(c,"APPLIED"));state(1,"RUNNING");
        var stop=call(HttpMethod.POST,"/api/v1/periods/1/stop",Map.of("commandId",UUID.randomUUID().toString()),org);code(stop,202,null);state(1,"STOPPING");
        stop.getBody().at("/data/sessions").forEach(c->ack(c,"APPLIED"));state(1,"ENDED");
        assertThat(db.queryForList("SELECT actor_json->>'role' FROM period_control_request",String.class)).containsOnly("ORG");
    }
    @Test void staleLeaseIsRecoveredAndAckTimeoutFailureCanBeExplicitlyRequeued() throws Exception {
        prepare(1);prepare(2);var start=start();
        db.update("UPDATE session_control_command SET state='WAITING_ACK',attempts=3,round_attempts=3,lease_id=CAST(? AS uuid),lease_until=?,next_attempt_at=?",UUID.randomUUID().toString(),clock.instant().atOffset(ZoneOffset.UTC),clock.instant().atOffset(ZoneOffset.UTC));
        var props=new ControlProperties(4,Duration.ofSeconds(30),Duration.ofMinutes(5),Duration.ofSeconds(10),Duration.ofSeconds(30),Duration.ofSeconds(5),Duration.ofSeconds(2),Duration.ofSeconds(5),Duration.ofSeconds(10),Duration.ofSeconds(30),3,false,"http://localhost:1",SERVICE,SERVICE,true);
        try(var client=java.net.http.HttpClient.newHttpClient()){
            var worker=new CommandDispatcher(jdbc,transactions,props,clock,client);assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isFalse();
        }
        assertThat(db.queryForObject("SELECT count(*) FROM session_control_command WHERE state='FAILED' AND last_error='ACK_TIMEOUT'",Integer.class)).isEqualTo(2);
        code(call(HttpMethod.POST,"/api/v1/periods/1/commands/"+start.path("commandId").asText()+"/retry",null,hq),202,null);
        assertThat(db.queryForObject("SELECT count(*) FROM session_control_command WHERE state='QUEUED' AND attempts=3 AND round_attempts=0",Integer.class)).isEqualTo(2);
        start.path("sessions").forEach(c->ack(c,"APPLIED"));state(1,"RUNNING");
    }
    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings={"config","heartbeat","future","short","unresolved","measurement","capability","count","collinear"})
    void invalidEvidenceNeverConfirmsPreparation(String change) throws Exception {
        prepare(1);clock.advance(1);var report=storedReport(1);report.put("reportId",UUID.randomUUID().toString()).put("checkedAt",clock.instant().toString());
        db.execute("UPDATE exam_room_session SET state='PREPARING',config_snapshot=NULL WHERE session_id=1");db.execute("UPDATE exam_period SET status='PREPARING' WHERE period_id=1");
        switch(change){
            case "config"->report.put("configHash","0".repeat(64));
            case "heartbeat"->((ObjectNode)report.path("nodes").get(0)).put("heartbeatAt",clock.instant().minusSeconds(31).toString());
            case "future"->report.put("checkedAt",clock.instant().plusSeconds(6).toString());
            case "short"->((ObjectNode)report.path("phases").get(0)).put("startedAt",clock.instant().minusSeconds(11).toString());
            case "unresolved"->((ObjectNode)report.path("phases").get(0)).put("unresolvedCount",1);
            case "measurement"->((ObjectNode)report.path("phases").get(0)).put("measurementId",UUID.randomUUID().toString());
            case "capability"->db.execute("UPDATE sensor_node SET capabilities_json='{\"fixtureOnly\":true}' WHERE exam_room_id=1");
            case "count"->db.execute("UPDATE sensor_node SET placement_json=jsonb_set(placement_json,'{enabled}','false') WHERE node_uid='NODE-1-0'");
            case "collinear"->db.execute("UPDATE sensor_node SET placement_json=jsonb_set(placement_json,'{y}','2') WHERE exam_room_id=1");
            default->throw new AssertionError(change);
        }
        if(Set.of("capability","count","collinear").contains(change)){var context=call(HttpMethod.GET,"/internal/v1/sessions/1/preparation-context",null,SERVICE);report.put("configHash",context.getBody().path("data").path("configHash").asText());}
        int before=db.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class);
        code(call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",report,SERVICE),change.equals("heartbeat")?200:409,null);
        assertThat(db.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isEqualTo(before+(change.equals("heartbeat")?1:0));
        if(change.equals("heartbeat"))code(call(HttpMethod.POST,"/api/v1/sessions/1/ready",Map.of("expectedVersion",before+1),org),409,"PREPARATION_INCOMPLETE");
        assertThat(db.queryForObject("SELECT config_snapshot FROM exam_room_session WHERE session_id=1",String.class)).isNull();
    }
    @Test void baselineViewDistinguishesAuthenticatedEvidenceFromOpaqueLegacyData(){
        prepare(1);var view=call(HttpMethod.GET,"/api/v1/sessions/1/baseline",null,org);code(view,200,null);
        assertThat(view.getBody().path("data").path("resultStatus").asText()).isEqualTo("VERIFIED");
        assertThat(view.getBody().path("data").path("valid").asBoolean()).isTrue();
        db.execute("UPDATE exam_room_session SET baseline_json='{\"valid\":true,\"source\":\"AUTHENTICATED_ANALYSIS\",\"schemaVersion\":2}' WHERE session_id=2");
        view=call(HttpMethod.GET,"/api/v1/sessions/2/baseline",null,org);code(view,200,null);assertThat(view.getBody().path("data").path("resultStatus").asText()).isEqualTo("UNVERIFIED");
    }
    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(ints={503,422,302})
    void transportFailuresHaveBoundedRetryAndNeverCountAsApplied(int response) throws Exception {
        prepare(1);prepare(2);start();var requests=new java.util.concurrent.atomic.AtomicInteger();
        var server=com.sun.net.httpserver.HttpServer.create(new java.net.InetSocketAddress(java.net.InetAddress.getLoopbackAddress(),0),0);
        server.createContext("/",x->{x.getRequestBody().readAllBytes();requests.incrementAndGet();x.getResponseHeaders().set("Location","http://localhost:"+server.getAddress().getPort()+"/redirect");x.sendResponseHeaders(response,-1);x.close();});server.start();
        try(var client=java.net.http.HttpClient.newBuilder().followRedirects(java.net.http.HttpClient.Redirect.NEVER).build()){
            var worker=new CommandDispatcher(jdbc,transactions,workerPolicy(server),clock,client);assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isFalse();
            assertThat(requests.get()).isEqualTo(2);state(1,"STARTING");
            assertThat(db.queryForObject("SELECT count(*) FROM session_control_command WHERE state=? AND last_error=?",Integer.class,response==503?"QUEUED":"FAILED","HTTP_"+response)).isEqualTo(2);
            if(response==503){for(int i=0;i<2;i++){clock.advance(6);assertThat(worker.dispatchOnce()).isTrue();assertThat(worker.dispatchOnce()).isTrue();}assertThat(db.queryForObject("SELECT count(*) FROM session_control_command WHERE state='FAILED' AND attempts=3",Integer.class)).isEqualTo(2);}
        }finally{server.stop(0);}
    }
    @Test void appliedCallbackRacingHttpCompletionWinsAndExpiredLeaseCanBeResent() throws Exception {
        prepare(1);prepare(2);var receipt=start();var child=receipt.path("sessions").get(0);ack(receipt.path("sessions").get(1),"APPLIED");
        db.update("UPDATE session_control_command SET attempts=1,round_attempts=1,lease_id=CAST(? AS uuid),lease_until=? WHERE command_id=CAST(? AS uuid)",UUID.randomUUID().toString(),clock.instant().minusSeconds(1).atOffset(ZoneOffset.UTC),child.path("commandId").asText());
        var failure=new java.util.concurrent.atomic.AtomicReference<Throwable>();var server=com.sun.net.httpserver.HttpServer.create(new java.net.InetSocketAddress(java.net.InetAddress.getLoopbackAddress(),0),0);
        server.createContext("/",x->{x.getRequestBody().readAllBytes();try{ack(child,"APPLIED");}catch(Throwable t){failure.set(t);}x.sendResponseHeaders(202,-1);x.close();});server.start();
        try(var client=java.net.http.HttpClient.newHttpClient()){
            var worker=new CommandDispatcher(jdbc,transactions,workerPolicy(server),clock,client);assertThat(worker.dispatchOnce()).isTrue();assertThat(failure.get()).isNull();state(1,"RUNNING");
            assertThat(db.queryForObject("SELECT state FROM session_control_command WHERE command_id=CAST(? AS uuid)",String.class,child.path("commandId").asText())).isEqualTo("APPLIED");
            assertThat(db.queryForObject("SELECT attempts FROM session_control_command WHERE command_id=CAST(? AS uuid)",Integer.class,child.path("commandId").asText())).isEqualTo(2);assertThat(worker.dispatchOnce()).isFalse();
        }finally{server.stop(0);}
    }
    ControlProperties workerPolicy(com.sun.net.httpserver.HttpServer server){return new ControlProperties(4,Duration.ofSeconds(30),Duration.ofMinutes(5),Duration.ofSeconds(10),Duration.ofSeconds(30),Duration.ofSeconds(5),Duration.ofSeconds(2),Duration.ofSeconds(5),Duration.ofSeconds(10),Duration.ofSeconds(30),3,false,"http://localhost:"+server.getAddress().getPort(),SERVICE,SERVICE,true);}
    @Test void concurrentGlobalReportIdReuseAcrossSessionsIsConflictRatherThanServerError() throws Exception {
        prepare(1);prepare(2);
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(3,1,'병렬 시험',CURRENT_DATE,'READY')");
        db.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES(3,3,1,'병렬 교시',now(),now()+interval '1 hour','READY')");
        db.execute("UPDATE exam_room_session SET period_id=3 WHERE session_id=2");
        clock.advance(1);var one=storedReport(1);var two=storedReport(2);String report=UUID.randomUUID().toString();one.put("reportId",report).put("checkedAt",clock.instant().toString());two.put("reportId",report).put("checkedAt",clock.instant().toString());
        var gate=new java.util.concurrent.CountDownLatch(1);
        try(var pool=java.util.concurrent.Executors.newVirtualThreadPerTaskExecutor();var held=db.getDataSource().getConnection()){
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.execute("LOCK TABLE session_preparation_evidence IN SHARE MODE");}
            var a=pool.submit(()->{gate.await();return call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",one,SERVICE);});var b=pool.submit(()->{gate.await();return call(HttpMethod.PUT,"/internal/v1/sessions/2/preparation-evidence",two,SERVICE);});gate.countDown();
            long until=System.nanoTime()+java.util.concurrent.TimeUnit.SECONDS.toNanos(5);boolean waiting=false;
            while(System.nanoTime()<until){if(db.queryForObject("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query LIKE 'INSERT INTO session_preparation_evidence%'",Integer.class)==2){waiting=true;break;}Thread.sleep(20);}
            held.commit();assertThat(waiting).isTrue();
            var ra=a.get(10,java.util.concurrent.TimeUnit.SECONDS);var rb=b.get(10,java.util.concurrent.TimeUnit.SECONDS);
            assertThat(List.of(ra.getStatusCode().value(),rb.getStatusCode().value())).containsExactlyInAnyOrder(200,409);
            code(ra.getStatusCode().value()==409?ra:rb,409,"COMMAND_PAYLOAD_CONFLICT");
        }
    }
    @Test void newerNegativeReadinessBlocksStartUntilLaterPositiveObservation() throws Exception {
        prepare(1);prepare(2);clock.advance(1);var report=storedReport(1);var baseline=db.queryForObject("SELECT baseline_json::text FROM exam_room_session WHERE session_id=1",String.class);report.put("reportId",UUID.randomUUID().toString()).put("checkedAt",clock.instant().toString()).put("analysisReady",false);
        code(call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",report,SERVICE),200,null);
        code(call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),hq),409,"PREPARATION_INCOMPLETE");
        assertThat(db.queryForObject("SELECT baseline_json::text FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo(baseline);
        var view=call(HttpMethod.GET,"/api/v1/sessions/1",null,org);assertThat(view.getBody().path("data").path("analysisState").asText()).isEqualTo("NOT_READY");
        var older=storedReport(1);older.put("reportId",UUID.randomUUID().toString());code(call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",older,SERVICE),409,"SESSION_STATE_CONFLICT");
        clock.advance(1);report.put("reportId",UUID.randomUUID().toString()).put("checkedAt",clock.instant().toString()).put("analysisReady",true);
        code(call(HttpMethod.PUT,"/internal/v1/sessions/1/preparation-evidence",report,SERVICE),200,null);start();
    }
    @Test void responseBodyStallDoesNotBlockFollowingSessionCommand() throws Exception {
        prepare(1);prepare(2);start();var release=new java.util.concurrent.CountDownLatch(1);var executor=java.util.concurrent.Executors.newVirtualThreadPerTaskExecutor();
        var server=com.sun.net.httpserver.HttpServer.create(new java.net.InetSocketAddress(java.net.InetAddress.getLoopbackAddress(),0),0);server.setExecutor(executor);
        server.createContext("/",x->{try{x.getRequestBody().readAllBytes();x.sendResponseHeaders(202,1);x.getResponseBody().flush();release.await(10,java.util.concurrent.TimeUnit.SECONDS);}catch(InterruptedException e){Thread.currentThread().interrupt();}finally{x.close();}});server.start();
        try(var client=java.net.http.HttpClient.newHttpClient();var pool=java.util.concurrent.Executors.newVirtualThreadPerTaskExecutor()){
            var worker=new CommandDispatcher(jdbc,transactions,workerPolicy(server),clock,client);
            var task=pool.submit(()->worker.dispatchOnce()&&worker.dispatchOnce());
            try{assertThat(task.get(3,java.util.concurrent.TimeUnit.SECONDS)).isTrue();assertThat(db.queryForObject("SELECT count(*) FROM session_control_command WHERE state='WAITING_ACK'",Integer.class)).isEqualTo(2);}
            finally{release.countDown();}
        }finally{release.countDown();server.stop(0);executor.close();}
    }
    ObjectNode storedReport(long id) throws Exception {var n=(ObjectNode)json.readTree(db.queryForObject("SELECT baseline_json::text FROM exam_room_session WHERE session_id=?",String.class,id));n.remove(List.of("schemaVersion","source"));return n;}
    JsonNode start(){var r=call(HttpMethod.POST,"/api/v1/periods/1/start",Map.of("commandId",UUID.randomUUID().toString()),hq);code(r,202,null);return r.getBody().path("data");}
    String ackPath(JsonNode c){return "/internal/v1/sessions/"+c.path("sessionId").asText()+"/commands/"+c.path("commandId").asText()+"/result";}
    ObjectNode ackBody(JsonNode c,String state){return json.createObjectNode().put("state",state).put("generation",c.path("generation").asLong()).put("configHash",c.path("configHash").asText()).put("acknowledgedAt",clock.instant().toString());}
    @Test
    void expiredReadyCanBeRepreparedWithNewMeasurementsAndStarted() throws Exception {
        var originalContext = prepare(1);
        prepare(2);
        var original = session(1);
        var other = session(2);
        var oldReport = storedReport(1);
        int version = original.path("version").asInt();
        clock.advance(301);

        var reset = reprepare(1, version, hq);
        code(reset, 200, null);
        var resetSession = reset.getBody().path("data");
        assertThat(resetSession.path("state").asText()).isEqualTo("PREPARING");
        assertThat(resetSession.path("version").asInt()).isEqualTo(version + 1);
        for (String field : List.of("configSnapshot", "baseline", "readiness", "analysisState")) {
            assertThat(resetSession.hasNonNull(field)).as(field).isFalse();
        }
        state(1, "PREPARING");
        assertThat(db.queryForObject("SELECT status FROM exam WHERE exam_id=1", String.class)).isEqualTo("PREPARING");
        assertThat(session(2)).isEqualTo(other);

        var control = json.readTree(db.queryForObject(
                "SELECT control_json::text FROM exam_room_session WHERE session_id=1", String.class));
        var history = control.at("/preparationResets/history/0");
        assertThat(history.path("configSnapshot")).isEqualTo(original.path("configSnapshot"));
        assertThat(history.path("baseline")).isEqualTo(original.path("baseline"));
        assertThat(history.at("/actor/role").asText()).isEqualTo("HQ");
        assertThat(history.path("reason").asText()).isEqualTo("기준선 재측정");
        assertThat(control.path("preserve").asBoolean()).isTrue();

        var context = call(HttpMethod.GET, "/internal/v1/sessions/1/preparation-context", null, SERVICE);
        code(context, 200, null);
        assertThat(context.getBody().at("/data/measurementRequests").isEmpty()).isTrue();
        var baseline = call(HttpMethod.GET, "/api/v1/sessions/1/baseline", null, org);
        code(baseline, 200, null);
        assertThat(baseline.getBody().at("/data/resultStatus").asText()).isEqualTo("NOT_AVAILABLE");
        baseline.getBody().at("/data/phases").forEach(phase ->
                assertThat(phase.hasNonNull("latestRequest")).isFalse());

        var oldReceipt = originalContext.at("/measurementRequests/EMPTY_ROOM");
        var replay = call(HttpMethod.POST, "/api/v1/sessions/1/baseline-measurements", Map.of(
                "phase", "EMPTY_ROOM", "commandId", oldReceipt.path("commandId").asText(),
                "expectedVersion", oldReceipt.path("version").asInt() - 1), org);
        code(replay, 202, null);
        assertThat(replay.getBody().at("/data/measurementId")).isEqualTo(oldReceipt.path("measurementId"));
        code(call(HttpMethod.PUT, "/internal/v1/sessions/1/preparation-evidence", oldReport, SERVICE), 200, null);

        var staleMeasurementsReport = oldReport.deepCopy();
        staleMeasurementsReport.put("reportId", UUID.randomUUID().toString());
        staleMeasurementsReport.put("checkedAt", clock.instant().toString());
        staleMeasurementsReport.path("nodes").forEach(node -> ((ObjectNode) node).put("heartbeatAt", clock.instant().toString()));
        for (int i = 0; i < 2; i++) {
            var phase = (ObjectNode) staleMeasurementsReport.path("phases").get(i);
            phase.put("startedAt", clock.instant().minusSeconds(i == 0 ? 20 : 10).toString());
            phase.put("completedAt", clock.instant().minusSeconds(i == 0 ? 10 : 0).toString());
        }
        var rejected = call(HttpMethod.PUT, "/internal/v1/sessions/1/preparation-evidence", staleMeasurementsReport, SERVICE);
        code(rejected, 409, "PREPARATION_INCOMPLETE");
        assertThat(rejected.getBody().at("/error/details/blockers").toString()).contains("BASELINE_MEASUREMENT_MISMATCH");
        code(call(HttpMethod.POST, "/api/v1/sessions/1/ready",
                Map.of("expectedVersion", version + 1), org), 409, "PREPARATION_INCOMPLETE");
        assertThat(session(1)).isEqualTo(resetSession);

        int otherVersion = other.path("version").asInt();
        code(reprepare(2, otherVersion, org), 200, null);
        var newContext = prepare(1, version + 1);
        assertThat(newContext.at("/measurementRequests/EMPTY_ROOM/measurementId")).isNotEqualTo(oldReceipt.path("measurementId"));
        var freshSession = session(1);
        var freshBaseline = call(HttpMethod.GET, "/api/v1/sessions/1/baseline", null, org);
        code(freshBaseline, 200, null);
        assertThat(freshBaseline.getBody().at("/data/resultStatus").asText()).isEqualTo("VERIFIED");
        var oldReportReplay = call(HttpMethod.PUT, "/internal/v1/sessions/1/preparation-evidence", oldReport, SERVICE);
        code(oldReportReplay, 200, null);
        assertThat(oldReportReplay.getBody().at("/data/reportId")).isEqualTo(oldReport.path("reportId"));
        assertThat(oldReportReplay.getBody().at("/data/version").asInt()).isLessThan(freshSession.path("version").asInt());
        assertThat(session(1)).isEqualTo(freshSession);
        var afterReplay = call(HttpMethod.GET, "/api/v1/sessions/1/baseline", null, org);
        code(afterReplay, 200, null);
        assertThat(afterReplay.getBody().path("data")).isEqualTo(freshBaseline.getBody().path("data"));
        prepare(2, otherVersion + 1);
        start();
        state(1, "STARTING");
    }

    @Test
    void reprepareRejectsFreshSessionsUnauthorizedCallersAndAcceptedStarts() {
        prepare(1);
        prepare(2);
        int version = session(1).path("version").asInt();
        var fresh = reprepare(1, version, org);
        code(fresh, 409, "SESSION_STATE_CONFLICT");
        assertThat(fresh.getBody().at("/error/details/reason").asText()).isEqualTo("BASELINE_NOT_EXPIRED");
        db.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES(4,1,'감독관','PROCTOR')");
        db.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES(4,1,1)");
        for (String bearer : List.of(hall, token("OPERATOR", 3), token("ORG", 2), token("OPERATOR", 4))) {
            code(reprepare(1, version, bearer), 403, "ACCESS_DENIED");
        }
        var stale = reprepare(1, version - 1, org);
        code(stale, 409, "SESSION_STATE_CONFLICT");
        assertThat(stale.getBody().at("/error/details/reason").asText()).isEqualTo("VERSION_MISMATCH");
        start();
        clock.advance(301);
        code(reprepare(1, session(1).path("version").asInt(), hq), 409, "SESSION_STATE_CONFLICT");
        state(1, "STARTING");
        assertThat(session(1).hasNonNull("configSnapshot")).isTrue();

        // 상태 표시만 복구된 데이터에서도 접수 이력은 별도로 검사합니다.
        db.execute("UPDATE exam SET status='READY' WHERE exam_id=1");
        db.execute("UPDATE exam_period SET status='READY' WHERE period_id=1");
        db.execute("UPDATE exam_room_session SET state='READY' WHERE period_id=1");
        var accepted = reprepare(1, session(1).path("version").asInt(), hq);
        code(accepted, 409, "SESSION_STATE_CONFLICT");
        assertThat(accepted.getBody().at("/error/details/reason").asText()).isEqualTo("REPREPARE_NOT_ALLOWED");
        assertThat(session(1).hasNonNull("configSnapshot")).isTrue();
    }

    @Test
    void reprepareRejectsLegacyReadySnapshotWithoutChangingPersistedSession() {
        prepare(1);
        db.update("""
                UPDATE exam_room_session
                SET config_snapshot = jsonb_set(config_snapshot, '{schemaVersion}', '1'::jsonb)
                WHERE session_id = 1
                """);
        var before = db.queryForMap("""
                SELECT state, version, config_snapshot::text, baseline_json::text, control_json::text
                FROM exam_room_session WHERE session_id = 1
                """);
        clock.advance(301);

        var response = reprepare(1, ((Number) before.get("version")).intValue(), hq);

        code(response, 409, "SESSION_STATE_CONFLICT");
        assertThat(response.getBody().at("/error/details/reason").asText())
                .isEqualTo("PREPARATION_SNAPSHOT_UNSUPPORTED");
        assertThat(db.queryForMap("""
                SELECT state, version, config_snapshot::text, baseline_json::text, control_json::text
                FROM exam_room_session WHERE session_id = 1
                """)).isEqualTo(before);
    }

    @Test
    void concurrentReprepareRequestsOnlyResetOnceAndRejectStart() throws Exception {
        prepare(1);
        prepare(2);
        clock.advance(301);
        int version = session(1).path("version").asInt();
        var gate = new java.util.concurrent.CountDownLatch(1);
        try (var pool = java.util.concurrent.Executors.newVirtualThreadPerTaskExecutor()) {
            var first = pool.submit(() -> { gate.await(); return reprepare(1, version, hq); });
            var second = pool.submit(() -> { gate.await(); return reprepare(1, version, org); });
            var start = pool.submit(() -> {
                gate.await();
                return call(HttpMethod.POST, "/api/v1/periods/1/start",
                        Map.of("commandId", UUID.randomUUID().toString()), hq);
            });
            gate.countDown();
            assertThat(List.of(first.get(10, java.util.concurrent.TimeUnit.SECONDS).getStatusCode().value(),
                    second.get(10, java.util.concurrent.TimeUnit.SECONDS).getStatusCode().value()))
                    .containsExactlyInAnyOrder(200, 409);
            code(start.get(10, java.util.concurrent.TimeUnit.SECONDS), 409, "PREPARATION_INCOMPLETE");
        }
        assertThat(session(1).path("version").asInt()).isEqualTo(version + 1);
        assertThat(db.queryForObject("SELECT jsonb_array_length(control_json #> '{preparationResets,history}') "
                + "FROM exam_room_session WHERE session_id=1", Integer.class)).isEqualTo(1);
        assertThat(db.queryForObject("SELECT count(*) FROM period_control_request", Integer.class)).isZero();
    }

    private ResponseEntity<JsonNode> reprepare(long id, int version, String bearer) {
        return call(HttpMethod.POST, "/api/v1/sessions/" + id + "/reprepare",
                Map.of("expectedVersion", version, "reason", "기준선 재측정"), bearer);
    }

    private JsonNode session(long id) {
        var response = call(HttpMethod.GET, "/api/v1/sessions/" + id, null, org);
        code(response, 200, null);
        return response.getBody().path("data");
    }

    JsonNode prepare(long id) {
        return prepare(id, 0);
    }

    private JsonNode prepare(long id, int version) {
        var receipts=new LinkedHashMap<String,JsonNode>();
        for(String phase:List.of("EMPTY_ROOM","AFTER_COLLECTION")) {
            var r=call(HttpMethod.POST,"/api/v1/sessions/"+id+"/baseline-measurements",Map.of("phase",phase,"commandId",UUID.randomUUID().toString(),"expectedVersion",version),org);code(r,202,null);var data=r.getBody().path("data");receipts.put(phase,data);version=data.path("version").asInt();
        }
        var context=call(HttpMethod.GET,"/internal/v1/sessions/"+id+"/preparation-context",null,SERVICE);code(context,200,null);var data=context.getBody().path("data");clock.advance(20);
        var report=json.createObjectNode().put("reportId",UUID.randomUUID().toString()).put("configHash",data.path("configHash").asText()).put("checkedAt",clock.instant().toString()).put("analysisReady",true);
        var nodes=report.putArray("nodes");for(int n=0;n<4;n++)nodes.addObject().put("nodeUid","NODE-"+id+"-"+n).put("heartbeatAt",clock.instant().toString());
        var phases=report.putArray("phases");int i=0;for(var entry:receipts.entrySet()) {phases.addObject().put("phase",entry.getKey()).put("measurementId",entry.getValue().path("measurementId").asText()).put("startedAt",clock.instant().minusSeconds(i==0?20:10).toString()).put("completedAt",clock.instant().minusSeconds(i==0?10:0).toString()).put("valid",true).put("unresolvedCount",0);i++;}
        var saved=call(HttpMethod.PUT,"/internal/v1/sessions/"+id+"/preparation-evidence",report,SERVICE);code(saved,200,null);
        var ready=call(HttpMethod.POST,"/api/v1/sessions/"+id+"/ready",Map.of("expectedVersion",saved.getBody().path("data").path("version").asInt()),org);code(ready,200,null);assertThat(ready.getBody().path("data").path("state").asText()).isEqualTo("READY");return data;
    }
    void ack(JsonNode session,String state) {var r=call(HttpMethod.PUT,"/internal/v1/sessions/"+session.path("sessionId").asText()+"/commands/"+session.path("commandId").asText()+"/result",Map.of("state",state,"generation",session.path("generation").asLong(),"configHash",session.path("configHash").asText(),"acknowledgedAt",clock.instant().toString()),SERVICE);code(r,200,null);}
    void state(long period,String expected) {assertThat(db.queryForObject("SELECT status FROM exam_period WHERE period_id=?",String.class,period)).isEqualTo(expected);}
    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return http.exchange(URI.create(http.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);}
    void code(ResponseEntity<JsonNode> response,int status,String code) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);if(code!=null)assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(code);}
    String token(String type,long id) {var now=clock.instant();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(3600)).claim("principalType",type).build())).getTokenValue();}
}
