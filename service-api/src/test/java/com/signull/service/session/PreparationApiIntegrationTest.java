package com.signull.service.session;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.net.URI;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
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
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M"})
class PreparationApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    String org;
    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING'),(3,1,'다른시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부',now(),now()+interval '1 hour','PREPARING'),(3,3,1,'다른시험',now(),now()+interval '1 hour','PREPARING')");
        for(long id:List.of(1L,2L,3L,4L)) jdbc.update("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json,layout_confirmed) VALUES (?,?,?,CAST(? AS jsonb),true)",id,id==3?2:1,"방"+id,layout());
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (1,1,1,'PREPARING','SYNTHETIC'),(2,1,2,'PREPARING','LIVE'),(3,2,3,'PREPARING','REPLAY'),(4,3,4,'PREPARING','LIVE')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR'),(4,3,'다른본부','HQ')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        org=token("ORG",1);
    }
    @Test void preparationRolesReceiveExplicitUnresolvedBlockersInsteadOfFalseReady() {
        for(String bearer:List.of(org,token("OPERATOR",1),token("OPERATOR",3))) {
            var response=ready("1",Map.of("expectedVersion",0),bearer);code(response,409,"PREPARATION_INCOMPLETE");
            var details=response.getBody().path("error").path("details");
            assertThat(details.path("currentVersion").asInt()).isZero();assertThat(details.path("policyResolved").asBoolean()).isFalse();
            assertThat(blockers(response)).contains("BASELINE_REQUIRED","MINIMUM_SENSOR_COUNT_UNRESOLVED","SENSOR_READINESS_POLICY_UNRESOLVED","BASELINE_PASS_CRITERIA_UNRESOLVED","ANALYSIS_READINESS_UNVERIFIED");
        }
        assertThat(jdbc.queryForObject("SELECT state FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("PREPARING");
        assertThat(jdbc.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isZero();
        assertThat(jdbc.queryForObject("SELECT config_snapshot FROM exam_room_session WHERE session_id=1",String.class)).isNull();
    }
    @Test void opaqueBaselineAndClientForceFlagsCannotSupplyMissingPolicy() {
        jdbc.execute("UPDATE exam_room_session SET baseline_json='{\"valid\":true,\"unresolvedCount\":0}',control_json='{\"keep\":true}' WHERE session_id=1");
        var before=row(1);
        var result=ready("1",Map.of("expectedVersion",0,"forceReady",true,"minimumSensors",0,"baselinePassed",true,"state","READY","configSnapshot",Map.of("injected",true)),org);
        code(result,409,"PREPARATION_INCOMPLETE");assertThat(blockers(result)).contains("BASELINE_PASS_CRITERIA_UNRESOLVED").doesNotContain("BASELINE_REQUIRED");
        assertThat(row(1)).isEqualTo(before);
    }
    @Test void confirmedLayoutAndBaselinePresenceAreFactsRatherThanASuccessGuarantee() {
        jdbc.execute("UPDATE exam_room_session SET baseline_json='{}' WHERE session_id=1");
        var response=ready("1",Map.of("expectedVersion",0),org);code(response,409,"PREPARATION_INCOMPLETE");
        assertThat(blockers(response)).doesNotContain("LAYOUT_INVALID","LAYOUT_NOT_CONFIRMED","BASELINE_REQUIRED");
        assertThat(blockers(response)).contains("MINIMUM_SENSOR_COUNT_UNRESOLVED","BASELINE_PASS_CRITERIA_UNRESOLVED");
    }
    @Test void invalidOrUnconfirmedStoredLayoutAddsActionableFactsAndNeverMutatesIt() {
        jdbc.execute("UPDATE exam_room SET layout_json='{}',layout_confirmed=false WHERE exam_room_id=1");
        var before=jdbc.queryForMap("SELECT * FROM exam_room WHERE exam_room_id=1");
        var response=ready("1",Map.of("expectedVersion",0),org);code(response,409,"PREPARATION_INCOMPLETE");
        assertThat(blockers(response)).contains("LAYOUT_INVALID","LAYOUT_NOT_CONFIRMED");
        assertThat(jdbc.queryForMap("SELECT * FROM exam_room WHERE exam_room_id=1")).isEqualTo(before);
    }
    @Test void unassignedForeignHallwayAndMissingResourcesDoNotRevealVersionOrBlockers() {
        for(String id:List.of("2","3","4","999")) {
            var r=ready(id,Map.of("expectedVersion",123),token("OPERATOR",3));code(r,403,"ACCESS_DENIED");
            assertThat(r.getBody().toString()).doesNotContain("currentVersion","blockers");
        }
        code(ready("1",Map.of("expectedVersion",0),token("OPERATOR",2)),403,"ACCESS_DENIED");
        code(ready("4",Map.of("expectedVersion",0),token("OPERATOR",1)),403,"ACCESS_DENIED");
        code(ready("3",Map.of("expectedVersion",0),org),403,"ACCESS_DENIED");
        code(ready("1",Map.of("expectedVersion",0),null),401,"AUTH_REQUIRED");
    }
    @Test void staleVersionFailsBeforeReadinessAndPreservesAllState() {
        jdbc.execute("UPDATE exam_room_session SET version=7 WHERE session_id=1");var before=row(1);
        var result=ready("1",Map.of("expectedVersion",0),org);code(result,409,"SESSION_STATE_CONFLICT");
        var details=result.getBody().path("error").path("details");assertThat(details.path("reason").asText()).isEqualTo("VERSION_MISMATCH");
        assertThat(details.path("currentVersion").asInt()).isEqualTo(7);assertThat(details.has("blockers")).isFalse();assertThat(row(1)).isEqualTo(before);
    }
    @Test void malformedVersionAndIdsAreRejectedWithoutCoercion() {
        for(Object version:List.of(-1,0.5,"0",true,2147483648L,List.of(0),Map.of("value",0))) code(ready("1",Map.of("expectedVersion",version),org),400,"INVALID_REQUEST");
        code(ready("1",Map.of(),org),400,"INVALID_REQUEST");
        for(String id:List.of("0","01","9223372036854775808")) code(ready(id,Map.of("expectedVersion",0),org),400,"INVALID_REQUEST");
        assertThat(jdbc.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isZero();
    }
    @ParameterizedTest @ValueSource(strings={"READY","STARTING","RUNNING","STOPPING","ENDED"})
    void existingNonPreparingSessionIsNeverReopenedOrOverwritten(String state) {
        jdbc.update("UPDATE exam_room_session SET state=?,config_snapshot='{\"keep\":true}',baseline_json='{\"keep\":true}' WHERE session_id=1",state);var before=row(1);
        code(ready("1",Map.of("expectedVersion",0),org),409,"SESSION_STATE_CONFLICT");assertThat(row(1)).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"READY","STARTING","RUNNING","STOPPING","ENDED"})
    void confirmedOrRunningPeriodCannotBeSilentlyReprepared(String state) {
        jdbc.update("UPDATE exam_period SET status=? WHERE period_id=1",state);var before=row(1);
        code(ready("1",Map.of("expectedVersion",0),org),409,"SESSION_STATE_CONFLICT");assertThat(row(1)).isEqualTo(before);
    }
    @Test void existingPreparingSnapshotIsPreservedUntilRepreparationPolicyExists() {
        jdbc.execute("UPDATE exam_room_session SET config_snapshot='{\"keep\":true}' WHERE session_id=1");var before=row(1);
        code(ready("1",Map.of("expectedVersion",0),org),409,"SESSION_STATE_CONFLICT");assertThat(row(1)).isEqualTo(before);
    }
    @Test void unknownAssignmentsOrCrossInstitutionForeignKeysFailClosed() {
        jdbc.execute("UPDATE operator_room SET validity_json='{\"periodIds\":[\"1\"]}' WHERE operator_id=3");code(ready("1",Map.of("expectedVersion",0),token("OPERATOR",3)),403,"ACCESS_DENIED");
        jdbc.execute("UPDATE exam_room_session SET exam_room_id=3 WHERE session_id=1");code(ready("1",Map.of("expectedVersion",0),org),403,"ACCESS_DENIED");
    }
    @Test void concurrentReadyRequestsBothRemainBlockedAndDoNotCreateSnapshots() throws Exception {
        var start=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{start.await();return ready("1",Map.of("expectedVersion",0),org);});
            var b=pool.submit(()->{start.await();return ready("1",Map.of("expectedVersion",0),org);});start.countDown();
            code(a.get(10,TimeUnit.SECONDS),409,"PREPARATION_INCOMPLETE");code(b.get(10,TimeUnit.SECONDS),409,"PREPARATION_INCOMPLETE");
        }
        assertThat(jdbc.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isZero();
        assertThat(jdbc.queryForObject("SELECT config_snapshot FROM exam_room_session WHERE session_id=1",String.class)).isNull();
    }
    @Test void permissionRevocationWhileWaitingForRoomLockIsRechecked() throws Exception {
        var bearer=token("OPERATOR",3);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            Future<ResponseEntity<JsonNode>> request;
            try(var connection=java.sql.DriverManager.getConnection(POSTGRES.getJdbcUrl(),POSTGRES.getUsername(),POSTGRES.getPassword());var statement=connection.createStatement()) {
                connection.setAutoCommit(false);statement.execute("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE");
                request=pool.submit(()->ready("1",Map.of("expectedVersion",0),bearer));waitForRoomLock();
                jdbc.execute("DELETE FROM operator_room WHERE operator_id=3");connection.commit();
            }
            code(request.get(10,TimeUnit.SECONDS),403,"ACCESS_DENIED");
        }
    }
    @Test void readyValidationDoesNotDeadlockRoomFirstOperatorForeignKeyInsert() throws Exception {
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            Future<ResponseEntity<JsonNode>> request;
            try(var connection=java.sql.DriverManager.getConnection(POSTGRES.getJdbcUrl(),POSTGRES.getUsername(),POSTGRES.getPassword());var statement=connection.createStatement()) {
                connection.setAutoCommit(false);statement.setQueryTimeout(4);statement.execute("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE");
                request=pool.submit(()->ready("1",Map.of("expectedVersion",0),org));waitForRoomLock();
                statement.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (100,1,'동시 담당자','HQ')");connection.commit();
            }
            code(request.get(10,TimeUnit.SECONDS),409,"PREPARATION_INCOMPLETE");
        }
    }
    private void waitForRoomLock() throws InterruptedException {
        long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
        while(System.nanoTime()<deadline) {
            if(Boolean.TRUE.equals(jdbc.queryForObject("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock' AND query LIKE '%FROM exam_room WHERE exam_room_id%')",Boolean.class))) return;
            Thread.sleep(20);
        }
        fail("준비 요청이 고사실 잠금을 기다리지 않았습니다");
    }
    private Map<String,Object> row(long id) {return jdbc.queryForMap("SELECT * FROM exam_room_session WHERE session_id=?",id);}
    @ParameterizedTest @ValueSource(booleans={false,true})
    void preparationUsesRotatedGeometryWithoutPromotingUnresolvedSession(boolean outside) throws Exception {
        var mapper=new com.fasterxml.jackson.databind.ObjectMapper();var input=(com.fasterxml.jackson.databind.node.ObjectNode)mapper.readTree(layout());
        input.withArray("objects").add(mapper.readTree(outside
                ? "{\"id\":\"d\",\"type\":\"DESK\",\"x\":0,\"y\":1,\"width\":1,\"depth\":1,\"rotation\":45}"
                : "{\"id\":\"d\",\"type\":\"DESK\",\"x\":2,\"y\":2,\"width\":1,\"depth\":0.6,\"rotation\":30}"));
        jdbc.update("UPDATE exam_room SET layout_json=CAST(? AS jsonb) WHERE exam_room_id=1",input.toString());
        var sessionBefore=row(1);var roomBefore=jdbc.queryForMap("SELECT * FROM exam_room WHERE exam_room_id=1");
        var result=ready("1",Map.of("expectedVersion",0),org);code(result,409,"PREPARATION_INCOMPLETE");
        if(outside) assertThat(blockers(result)).contains("LAYOUT_INVALID");else assertThat(blockers(result)).doesNotContain("LAYOUT_INVALID");
        assertThat(blockers(result)).contains("BASELINE_PASS_CRITERIA_UNRESOLVED","MINIMUM_SENSOR_COUNT_UNRESOLVED");
        assertThat(row(1)).isEqualTo(sessionBefore);assertThat(jdbc.queryForMap("SELECT * FROM exam_room WHERE exam_room_id=1")).isEqualTo(roomBefore);
    }
    private List<String> blockers(ResponseEntity<JsonNode> r) {var list=new ArrayList<String>();r.getBody().path("error").path("details").path("blockers").forEach(v->list.add(v.asText()));return list;}
    private String layout() {return "{\"schemaVersion\":1,\"unit\":\"m\",\"origin\":\"FRONT_LEFT\",\"width\":10,\"depth\":8,\"height\":3,\"boundary\":[[0,0],[10,0],[10,8],[0,8]],\"objects\":[],\"seats\":[],\"zones\":[]}";}
    private String token(String type,long id) {
        var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    private ResponseEntity<JsonNode> ready(String id,Object body,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+"/api/v1/sessions/"+id+"/ready"),HttpMethod.POST,new HttpEntity<>(body,headers),JsonNode.class);
    }
    private void code(ResponseEntity<JsonNode> r,int status,String code) {assertThat(r.getStatusCode().value()).describedAs(String.valueOf(r.getBody())).isEqualTo(status);assertThat(r.getBody().path("error").path("code").asText()).isEqualTo(code);}
}
