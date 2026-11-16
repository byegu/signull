package com.signull.service.period;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.auth.SignullPrincipal;
import java.net.URI;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import javax.sql.DataSource;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

@Tag("integration") @Testcontainers
@DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M",
        // 분석 서버 ACK를 기다리는 기존 계약을 검증한다. 분석 서버 없는 즉시 종료는 StopWithoutAnalysisIntegrationTest
        "control.apply-without-analysis=false"})
class PeriodControlApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    @Autowired DataSource dataSource;
    @Autowired ObjectMapper json;

    String org;
    static final String BASE="/api/v1/periods/1";

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING'),(3,1,'다른시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부',now(),now()+interval '1 hour','PREPARING'),(3,3,1,'다른시험',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A','{}'),(2,1,'B','{}'),(3,2,'외부','{}'),(4,1,'다른시험','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json,baseline_json) VALUES (1,1,1,'PREPARING','SYNTHETIC','{\"keep\":true}','{\"legacy\":true,\"valid\":true}'),(2,2,3,'PREPARING','REPLAY','{}',NULL),(3,3,4,'PREPARING','LIVE','{}',NULL),(4,1,2,'PREPARING','SYNTHETIC','{}',NULL)");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        jdbc.execute("INSERT INTO detection_event(detection_event_id,session_id,source_event_id,revision,signal_key,severity,status,analysis_json,first_observed_at,last_observed_at) VALUES (1,1,'one',1,'opaque-test','HIGH','OPEN','{\"keep\":true}',now()-interval '1 hour',now()),(2,2,'two',1,'foreign','HIGH','OPEN','{}',now(),now()),(3,3,'three',1,'other','HIGH','OPEN','{}',now(),now()),(4,4,'four',1,'unassigned','HIGH','OPEN','{}',now(),now())");
        org=token("ORG",1);
    }

    @Test void startReportsSessionPreparationFactsAndUnresolvedPoliciesWithoutAcceptingCommand() {
        var before=database();var response=control("1","start",command(),token("OPERATOR",1));
        code(response,409,"PREPARATION_INCOMPLETE");var details=response.getBody().path("error").path("details");
        assertThat(details.path("policyResolved").asBoolean()).isTrue();
        assertThat(details.path("periodId").asText()).isEqualTo("1");assertThat(details.path("operation").asText()).isEqualTo("START");
        var sessions=details.path("sessions");assertThat(sessions.size()).isEqualTo(2);
        assertThat(sessions.get(0).path("sessionId").asText()).isEqualTo("1");
        assertThat(sessions.get(0).path("blockers").toString()).contains("SESSION_NOT_READY","SNAPSHOT_CONFIGURATION_MISMATCH").doesNotContain("\"BASELINE_REQUIRED\"");
        assertThat(sessions.get(1).path("blockers").toString()).contains("BASELINE_REQUIRED");

        assertThat(database()).isEqualTo(before);
        assertThat(response.getBody().toString()).doesNotContain("opaque-test","legacy","valid","control_json");
    }
    @Test void storedReadyAndArbitraryValidBaselineDoNotBypassPolicyOrProduceStarting() {
        ready();var before=database();var input=command().put("forceReady",true).put("minimumSensors",0).put("acknowledged",true);
        code(control("1","start",input,token("OPERATOR",1)),409,"PREPARATION_INCOMPLETE");assertThat(database()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"STARTING","RUNNING","STOPPING"})
    void stopDoesNotSetCutoffChangeStateCloseEventsOrCreateReportWithoutCommandContract(String state) {
        jdbc.update("UPDATE exam_period SET status=? WHERE period_id=1",state);
        jdbc.update("UPDATE exam_room_session SET state=?,started_at=now()-interval '1 hour',config_snapshot='{\"original\":true}' WHERE period_id=1",state);
        jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        jdbc.execute("INSERT INTO exam_report(session_id,revision_no,status,summary_json,closed_at) VALUES (1,1,'QUEUED','{\"original\":true}',now())");
        var before=database();var response=control("1","stop",command().put("reason","교시 종료"),token("OPERATOR",1));
        code(response,409,state.equals("STOPPING")?"SESSION_STATE_CONFLICT":"POLICY_UNRESOLVED");
        if(!state.equals("STOPPING"))assertThat(response.getBody().path("error").path("details").path("policy").asText()).isEqualTo("LEGACY_CONTROL_MIGRATION");
        assertThat(database()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"start","stop"})
    void onlyHeadquartersCanControlAndAuthenticationIsAlwaysRequired(String action) {
        for(String bearer:List.of(token("ORG",2),token("OPERATOR",2),token("OPERATOR",3))) code(control("1",action,command(),bearer),403,"ACCESS_DENIED");
        code(control("1",action,command(),null),401,"AUTH_REQUIRED");
    }
    @ParameterizedTest @ValueSource(strings={"2","3","999"})
    void foreignOtherExamAndMissingPeriodsDoNotDiscloseStateOrPolicy(String period) {
        for(String action:List.of("start","stop")) {var response=control(period,action,command(),token("OPERATOR",1));code(response,403,"ACCESS_DENIED");assertThat(response.getBody().path("error").path("details").toString()).doesNotContain("blockers","periodState");}
    }
    @ParameterizedTest @ValueSource(strings={"start","stop"})
    void crossOrganizationSessionAndMismatchedRoomAreDeniedBeforeAnyStateDetails(String action) {
        jdbc.execute("UPDATE exam_room_session SET exam_room_id=3 WHERE session_id=4");
        var before=database();code(control("1",action,command(),token("OPERATOR",1)),403,"ACCESS_DENIED");assertThat(database()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"start","stop"})
    void emptyPeriodCannotBeSilentlyAccepted(String action) {
        jdbc.execute("DELETE FROM detection_event WHERE session_id IN (1,4)");jdbc.execute("DELETE FROM exam_room_session WHERE period_id=1");
        var response=control("1",action,command(),token("OPERATOR",1));code(response,409,"SESSION_STATE_CONFLICT");
        assertThat(response.getBody().path("error").path("details").path("reason").asText()).isEqualTo("NO_SESSIONS");
    }
    @ParameterizedTest @ValueSource(strings={"STARTING","RUNNING","STOPPING","ENDED"})
    void newStartDoesNotRestartActiveOrEndedPeriod(String state) {
        jdbc.update("UPDATE exam_period SET status=? WHERE period_id=1",state);var before=database();
        code(control("1","start",command(),token("OPERATOR",1)),409,"SESSION_STATE_CONFLICT");assertThat(database()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"PREPARING","READY","ENDED"})
    void stopDoesNotEndUnstartedOrAlreadyEndedPeriod(String state) {
        jdbc.update("UPDATE exam_period SET status=? WHERE period_id=1",state);var before=database();
        code(control("1","stop",command(),token("OPERATOR",1)),409,"SESSION_STATE_CONFLICT");assertThat(database()).isEqualTo(before);
    }
    @Test void endedExamBlocksBothOperationsEvenIfStoredPeriodLooksReadyOrRunning() {
        ready();jdbc.execute("UPDATE exam SET status='ENDED' WHERE exam_id=1");
        code(control("1","start",command(),token("OPERATOR",1)),409,"SESSION_STATE_CONFLICT");
        jdbc.execute("UPDATE exam_period SET status='RUNNING' WHERE period_id=1");code(control("1","stop",command(),token("OPERATOR",1)),409,"SESSION_STATE_CONFLICT");
    }
    @Test void activeSessionInsidePreparingPeriodIsNotRestartedAndPartialStopIsNotGuessed() {
        jdbc.execute("UPDATE exam_room_session SET state='RUNNING',config_snapshot='{}' WHERE session_id=4");
        code(control("1","start",command(),token("OPERATOR",1)),409,"SESSION_STATE_CONFLICT");
        jdbc.execute("UPDATE exam_period SET status='STARTING' WHERE period_id=1");var before=database();
        code(control("1","stop",command(),token("OPERATOR",1)),409,"POLICY_UNRESOLVED");assertThat(database()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"start","stop"})
    void commandUuidRejectsMissingNullNumericNoncanonicalAndInvalidValues(String action) {
        var bearer=token("OPERATOR",1);
        code(control("1",action,json.createObjectNode(),bearer),400,"INVALID_REQUEST");
        code(control("1",action,json.createObjectNode().putNull("commandId"),bearer),400,"INVALID_REQUEST");
        code(control("1",action,command().put("commandId",17),bearer),400,"INVALID_REQUEST");
        for(String value:List.of("x","1-1-1-1-1"," ","8a6a6264-1fe7-4c5c-9ab2-f81d3cef14a8 ")) code(control("1",action,command().put("commandId",value),bearer),400,"INVALID_REQUEST");
    }
    @ParameterizedTest @ValueSource(strings={"0","-1","01","9223372036854775808","word"})
    void pathRequiresPositiveStringBigint(String period) {
        for(String action:List.of("start","stop")) code(control(period,action,command(),token("OPERATOR",1)),400,"INVALID_REQUEST");
    }
    @Test void stopReasonHasStrictOptionalTextBoundary() {
        running();var bearer=token("OPERATOR",1);
        for(ObjectNode input:List.of(command(),command().putNull("reason"),command().put("reason","정상 종료"))) code(control("1","stop",input,bearer),409,"POLICY_UNRESOLVED");
        for(String value:List.of(" ","x".repeat(4001),"bad\u0000text")) code(control("1","stop",command().put("reason",value),bearer),400,"INVALID_REQUEST");
        code(control("1","stop",command().put("reason",true),bearer),400,"INVALID_REQUEST");
    }
    @Test void unresolvedAccessPolicyFailsClosedForBothOperations() {
        var bearer=token("OPERATOR",1);jdbc.execute("UPDATE exam_operator SET access_policy_json='{\"unknown\":true}' WHERE operator_id=1");
        for(String action:List.of("start","stop")) code(control("1",action,command(),bearer),401,"AUTH_REQUIRED");
    }
    @Test void sameUuidAndOppositeOrConcurrentRequestsNeverCreateHiddenCommandOrEndSession() throws Exception {
        ready();var input=command();var bearer=token("OPERATOR",1);var before=database();
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var gate=new CountDownLatch(1);var a=pool.submit(()->{gate.await();return control("1","start",input,bearer);});var b=pool.submit(()->{gate.await();return control("1","start",input,bearer);});gate.countDown();
            code(a.get(10,TimeUnit.SECONDS),409,"PREPARATION_INCOMPLETE");code(b.get(10,TimeUnit.SECONDS),409,"PREPARATION_INCOMPLETE");
        }
        code(control("1","stop",input,bearer),409,"SESSION_STATE_CONFLICT");assertThat(database()).isEqualTo(before);
    }
    @Test void roleRevocationWhileWaitingForRoomLockIsRechecked() throws Exception {
        var bearer=token("OPERATOR",1);var input=command();
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.executeQuery("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE").close();}
            var pending=pool.submit(()->control("1","start",input,bearer));waitForRoomLock();
            try{jdbc.execute("UPDATE exam_operator SET role='HALLWAY' WHERE operator_id=1");held.commit();}finally{held.rollback();}
            code(pending.get(10,TimeUnit.SECONDS),403,"ACCESS_DENIED");
        }
    }
    @Test void roomFirstOperatorInsertDoesNotDeadlockControlValidation() throws Exception {
        var bearer=token("OPERATOR",1);var input=command();
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()) {
                statement.setQueryTimeout(4);statement.executeQuery("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE").close();
                var pending=pool.submit(()->control("1","start",input,bearer));waitForRoomLock();
                statement.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (100,1,'동시 담당자','HQ')");held.commit();
                code(pending.get(10,TimeUnit.SECONDS),409,"PREPARATION_INCOMPLETE");
            }finally{held.rollback();}
        }
    }
    @Test void sessionMovedToAnotherPeriodDuringLockWaitDoesNotDisappearFromValidation() throws Exception {
        var bearer=token("OPERATOR",1);var input=command();
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.executeQuery("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE").close();}
            var pending=pool.submit(()->control("1","start",input,bearer));waitForRoomLock();
            try{jdbc.execute("UPDATE exam_room_session SET period_id=3 WHERE session_id=1");held.commit();}finally{held.rollback();}
            var response=pending.get(10,TimeUnit.SECONDS);code(response,409,"SESSION_STATE_CONFLICT");
            assertThat(response.getBody().path("error").path("details").path("reason").asText()).isEqualTo("CONTEXT_CHANGED");
        }
    }
    @Test void foreignSessionInsertedDuringLockWaitIsDeniedBeforeContextOrReadinessDetails() throws Exception {
        var bearer=token("OPERATOR",1);var input=command();
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.executeQuery("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE").close();}
            var pending=pool.submit(()->control("1","start",input,bearer));waitForRoomLock();
            try{jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (50,1,3,'PREPARING','SYNTHETIC')");held.commit();}finally{held.rollback();}
            var response=pending.get(10,TimeUnit.SECONDS);code(response,403,"ACCESS_DENIED");assertThat(response.getBody().toString()).doesNotContain("CONTEXT_CHANGED","blockers");
        }
    }
    @Test void opaqueExistingControlRecordsArePreservedAndNeverTreatedAsAnAcknowledgement() {
        ready();jdbc.execute("UPDATE exam_room_session SET control_json='{\"unknown\":[1,2],\"commands\":{\"ack\":true},\"baselineMeasurementRequests\":{\"schemaVersion\":999}}' WHERE period_id=1");
        var before=database();code(control("1","start",command(),token("OPERATOR",1)),409,"PREPARATION_INCOMPLETE");assertThat(database()).isEqualTo(before);
    }

    void ready() {jdbc.execute("UPDATE exam_period SET status='READY' WHERE period_id=1");jdbc.execute("UPDATE exam_room_session SET state='READY',config_snapshot='{\"original\":true}',baseline_json='{\"valid\":true}' WHERE period_id=1");}
    void running() {jdbc.execute("UPDATE exam_period SET status='RUNNING' WHERE period_id=1");jdbc.execute("UPDATE exam_room_session SET state='RUNNING',config_snapshot='{}',started_at=now()-interval '1 hour' WHERE period_id=1");}
    ObjectNode command() {return json.createObjectNode().put("commandId",UUID.randomUUID().toString());}
    Map<String,Object> database() {var result=new LinkedHashMap<String,Object>();for(String table:List.of("exam","exam_period","exam_room","exam_room_session","exam_operator","sensor_node","allowed_device","detection_event","event_action","exam_report")) result.put(table,jdbc.queryForObject("SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text)::text FROM "+table+" t",String.class));return result;}
    void waitForRoomLock() throws Exception {long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);while(System.nanoTime()<until){if(Boolean.TRUE.equals(jdbc.queryForObject("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query LIKE '%FROM exam_room WHERE exam_room_id%')",Boolean.class))) return;Thread.sleep(20);}fail("control request did not wait for room lock");}
    ResponseEntity<JsonNode> control(String id,String action,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return client.exchange(URI.create(client.getRootUri()+"/api/v1/periods/"+id+"/"+action),HttpMethod.POST,new HttpEntity<>(body,headers),JsonNode.class);}
    String token(String type,long id) {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status,String error) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);if(error!=null) assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(error);}
}

