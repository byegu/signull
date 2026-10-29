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
class SessionApiIntegrationTest {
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
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,1,2,'2교시',now()+interval '1 hour',now()+interval '2 hours','PREPARING'),(3,2,1,'외부',now(),now()+interval '1 hour','PREPARING'),(4,3,1,'다른시험',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A','{}'),(2,1,'B','{}'),(3,2,'외부','{}'),(4,1,'C','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (1,1,1,'PREPARING','SYNTHETIC'),(2,1,2,'PREPARING','LIVE'),(3,3,3,'PREPARING','REPLAY'),(4,4,4,'PREPARING','LIVE')");
        jdbc.execute("SELECT setval('exam_room_session_session_id_seq',4)");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR'),(4,3,'다른본부','HQ')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        org=token("ORG",1);
    }

    @Test void organizationCreatesWholeBatchAsDraftWithoutInventingReadinessOrSnapshot() {
        var input=create("SYNTHETIC","2","1");input.put("state","READY");input.put("version",99);input.put("configSnapshot",Map.of("injected",true));input.put("organizationId","2");
        var response=call(HttpMethod.POST,"/api/v1/periods/2/sessions",input,org);status(response,201);
        var rows=response.getBody().path("data").path("sessions");assertThat(rows.size()).isEqualTo(2);
        assertThat(rows.get(0).path("roomId").asText()).isEqualTo("2");assertThat(rows.get(1).path("roomId").asText()).isEqualTo("1");
        for(var row:rows) {
            assertThat(row.path("sessionId").isTextual()).isTrue();assertThat(row.path("periodId").asText()).isEqualTo("2");
            assertThat(row.path("state").asText()).isEqualTo("PREPARING");assertThat(row.path("version").asInt()).isZero();
            for(String field:List.of("readiness","analysisState","configSnapshot","baseline")) assertThat(row.path(field).isNull()).describedAs(field).isTrue();
            assertThat(row.path("dataKind").asText()).isEqualTo("SYNTHETIC");
        }
        assertThat(jdbc.queryForObject("SELECT count(*) FROM sensor_node",Integer.class)).isZero();
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_room WHERE layout_confirmed",Integer.class)).isZero();
        assertThat(jdbc.queryForObject("SELECT status FROM exam_period WHERE period_id=2",String.class)).isEqualTo("PREPARING");
    }
    @ParameterizedTest @ValueSource(strings={"LIVE","REPLAY","SYNTHETIC"})
    void explicitExistingDataKindsAreStoredWithoutDefaultOrInference(String kind) {
        var response=call(HttpMethod.POST,"/api/v1/periods/2/sessions",create(kind,"1"),org);status(response,201);
        long id=response.getBody().path("data").path("sessions").get(0).path("sessionId").asLong();
        assertThat(jdbc.queryForObject("SELECT data_kind FROM exam_room_session WHERE session_id=?",String.class,id)).isEqualTo(kind);
    }
    @Test void omittedOrNullDataKindIsUnresolvedAndNeverCreatesRows() {
        var input=create("LIVE","1");input.remove("dataKind");code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",input,org),409,"POLICY_UNRESOLVED");
        input.put("dataKind",null);code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",input,org),409,"POLICY_UNRESOLVED");assertThat(count(2)).isZero();
    }
    @Test void unsupportedOrMalformedDataKindIsNotAnImplicitTestMode() {
        for(Object kind:List.of("TEST","live","",0,true,List.of("LIVE"),Map.of("kind","LIVE"))) {
            var input=create("LIVE","1");input.put("dataKind",kind);
            code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",input,org),400,"INVALID_REQUEST");
        }
        assertThat(count(2)).isZero();
    }
    @Test void onlyOrganizationCanCreateAndForeignOrMissingPeriodIsNotDisclosed() {
        for(long id:List.of(1L,2L,3L,4L)) code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1"),token("OPERATOR",id)),403,"ACCESS_DENIED");
        for(String period:List.of("3","999")) code(call(HttpMethod.POST,"/api/v1/periods/"+period+"/sessions",create("LIVE","1"),org),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1"),null),401,"AUTH_REQUIRED");assertThat(count(2)).isZero();
    }
    @Test void invalidRoomInBatchRollsBackAllWithoutCreatingEarlierRoom() {
        for(String room:List.of("3","999")) code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1",room),org),403,"ACCESS_DENIED");
        assertThat(count(2)).isZero();
    }
    @Test void repeatedRoomInRequestOrExistingAssignmentIsConflictAndNotUpsert() {
        code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1","1"),org),409,"DUPLICATE_ASSIGNMENT");
        code(call(HttpMethod.POST,"/api/v1/periods/1/sessions",create("REPLAY","4","1"),org),409,"DUPLICATE_ASSIGNMENT");
        assertThat(count(1)).isEqualTo(2);assertThat(count(2)).isZero();
        assertThat(jdbc.queryForObject("SELECT data_kind FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("SYNTHETIC");
    }
    @Test void malformedIdsAndEmptyBatchAreRejectedBeforeAnyWrite() {
        for(Object ids:List.of(List.of(),List.of(1),List.of("0"),List.of("01"),List.of("9223372036854775808"),"1",Map.of("id","1"))) {
            var input=create("LIVE","1");input.put("roomIds",ids);code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",input,org),400,"INVALID_REQUEST");
        }
        code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",Map.of("dataKind","LIVE"),org),400,"INVALID_REQUEST");
        for(String id:List.of("0","01","9223372036854775808")) code(call(HttpMethod.POST,"/api/v1/periods/"+id+"/sessions",create("LIVE","1"),org),400,"INVALID_REQUEST");
        assertThat(count(2)).isZero();
    }
    @ParameterizedTest @ValueSource(strings={"READY","STARTING","RUNNING","STOPPING","ENDED"})
    void confirmedOrPastPeriodCannotReceiveNewSessions(String state) {
        jdbc.update("UPDATE exam_period SET status=? WHERE period_id=2",state);
        code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1"),org),409,"SESSION_STATE_CONFLICT");assertThat(count(2)).isZero();
    }
    @ParameterizedTest @ValueSource(strings={"RUNNING","ENDED"})
    void runningOrEndedExamCannotBeSilentlyReopened(String state) {
        jdbc.update("UPDATE exam SET status=? WHERE exam_id=1",state);
        code(call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1"),org),409,"SESSION_STATE_CONFLICT");assertThat(count(2)).isZero();
    }
    @Test void sameRoomInAnotherPeriodIsAnIndependentDraftAndDoesNotCopyEarlierBaseline() {
        jdbc.execute("UPDATE exam_room_session SET baseline_json='{\"valid\":true}',config_snapshot='{\"keep\":true}' WHERE session_id=1");
        var response=call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("REPLAY","1"),org);status(response,201);
        assertThat(response.getBody().path("data").path("sessions").get(0).path("baseline").isNull()).isTrue();
        assertThat(jdbc.queryForObject("SELECT baseline_json->>'valid' FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo("true");
    }
    @Test void orgHqHallwayAndProctorCanReadOnlyCurrentAuthorizedSession() {
        for(String bearer:List.of(org,token("OPERATOR",1),token("OPERATOR",2),token("OPERATOR",3))) {
            var response=call(HttpMethod.GET,"/api/v1/sessions/1",null,bearer);status(response,200);
            assertThat(response.getBody().path("data").path("dataKind").asText()).isEqualTo("SYNTHETIC");
        }
        for(long id:List.of(2L,3L,4L)) code(call(HttpMethod.GET,"/api/v1/sessions/2",null,token("OPERATOR",id)),403,"ACCESS_DENIED");
        for(String id:List.of("3","999")) code(call(HttpMethod.GET,"/api/v1/sessions/"+id,null,org),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/sessions/4",null,token("OPERATOR",1)),403,"ACCESS_DENIED");
        code(call(HttpMethod.GET,"/api/v1/sessions/1",null,null),401,"AUTH_REQUIRED");
    }
    @Test void examNestedSessionAndStandaloneSessionUseTheSameStoredReadModel() {
        jdbc.execute("UPDATE exam_room_session SET state='READY',version=7,config_snapshot='{\"schemaVersion\":1,\"room\":\"old\"}',baseline_json='{\"valid\":false}' WHERE session_id=1");
        var standalone=call(HttpMethod.GET,"/api/v1/sessions/1",null,org);status(standalone,200);
        var nested=call(HttpMethod.GET,"/api/v1/exams/1",null,org).getBody().path("data").path("periods").get(0).path("sessions").get(0);
        assertThat(standalone.getBody().path("data")).isEqualTo(nested);
        assertThat(nested.path("configSnapshot").path("room").asText()).isEqualTo("old");assertThat(nested.path("version").asInt()).isEqualTo(7);
        assertThat(nested.path("readiness").isNull()).isTrue();assertThat(nested.path("analysisState").isNull()).isTrue();
    }
    @Test void corruptCrossInstitutionSessionAndUnknownPolicyFailClosed() {
        jdbc.execute("UPDATE exam_room_session SET exam_room_id=3 WHERE session_id=1");code(call(HttpMethod.GET,"/api/v1/sessions/1",null,org),403,"ACCESS_DENIED");
        jdbc.execute("UPDATE exam_room_session SET exam_room_id=1 WHERE session_id=1");
        jdbc.execute("UPDATE operator_room SET validity_json='{\"periodIds\":[\"1\"]}' WHERE operator_id=2");
        code(call(HttpMethod.GET,"/api/v1/sessions/1",null,token("OPERATOR",2)),403,"ACCESS_DENIED");
        jdbc.execute("UPDATE exam_operator SET access_policy_json='{\"unknown\":true}' WHERE operator_id=2");
        code(call(HttpMethod.GET,"/api/v1/sessions/1",null,token("OPERATOR",2)),401,"AUTH_REQUIRED");
    }
    @Test void existingJwtImmediatelyUsesChangedRoomAssignment() {
        var bearer=token("OPERATOR",2);status(call(HttpMethod.GET,"/api/v1/sessions/1",null,bearer),200);
        status(call(HttpMethod.PUT,"/api/v1/operators/2/rooms",Map.of("roomIds",List.of("2")),org),200);
        code(call(HttpMethod.GET,"/api/v1/sessions/1",null,bearer),403,"ACCESS_DENIED");status(call(HttpMethod.GET,"/api/v1/sessions/2",null,bearer),200);
    }
    @Test void proctorCannotReadRunningSessionButHqAndAssignedHallwayCan() {
        jdbc.execute("UPDATE exam_room_session SET state='RUNNING',config_snapshot='{}' WHERE session_id=1");
        code(call(HttpMethod.GET,"/api/v1/sessions/1",null,token("OPERATOR",3)),403,"ACCESS_DENIED");
        status(call(HttpMethod.GET,"/api/v1/sessions/1",null,token("OPERATOR",1)),200);status(call(HttpMethod.GET,"/api/v1/sessions/1",null,token("OPERATOR",2)),200);
        code(call(HttpMethod.POST,"/api/v1/sessions/1/ready",Map.of("expectedVersion",0),org),409,"SESSION_STATE_CONFLICT");
    }
    @Test void concurrentOverlappingBatchesProduceOneCompleteBatchAndOneConflict() throws Exception {
        var start=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{start.await();return call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1","2"),org);});
            var b=pool.submit(()->{start.await();return call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("REPLAY","4","2"),org);});
            start.countDown();var responses=List.of(a.get(10,TimeUnit.SECONDS),b.get(10,TimeUnit.SECONDS));
            assertThat(responses.stream().map(r->r.getStatusCode().value())).containsExactlyInAnyOrder(201,409);
            code(responses.stream().filter(r->r.getStatusCode().value()==409).findFirst().orElseThrow(),409,"DUPLICATE_ASSIGNMENT");
        }
        assertThat(count(2)).isEqualTo(2);
        assertThat(jdbc.queryForList("SELECT exam_room_id FROM exam_room_session WHERE period_id=2 ORDER BY exam_room_id",Long.class)).isIn(List.of(List.of(1L,2L),List.of(2L,4L)));
        assertThat(jdbc.queryForObject("SELECT count(DISTINCT data_kind) FROM exam_room_session WHERE period_id=2",Integer.class)).isEqualTo(1);
    }
    @Test void sessionCreationDoesNotDeadlockRoomFirstOperatorInsertForeignKey() throws Exception {
        // 기존 OperatorService.create의 room FOR UPDATE → exam_operator INSERT/FK 순서를 강제로 재현합니다.
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            Future<ResponseEntity<JsonNode>> session;
            try(var operator=java.sql.DriverManager.getConnection(POSTGRES.getJdbcUrl(),POSTGRES.getUsername(),POSTGRES.getPassword());
                var statement=operator.createStatement()) {
                operator.setAutoCommit(false);statement.setQueryTimeout(4);
                statement.execute("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE");
                session=pool.submit(()->call(HttpMethod.POST,"/api/v1/periods/2/sessions",create("LIVE","1"),org));
                long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
                boolean waiting=false;
                while(System.nanoTime()<deadline) {
                    waiting=Boolean.TRUE.equals(jdbc.queryForObject("""
                            SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                            AND wait_event_type='Lock' AND query LIKE '%SELECT organization_id FROM exam_room%')
                            """,Boolean.class));
                    if(waiting) break;
                    Thread.sleep(20);
                }
                assertThat(waiting).describedAs("세션이 시험 잠금을 얻고 고사실 잠금을 기다려야 합니다").isTrue();
                statement.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (100,1,'동시 사전 설정','HQ')");
                operator.commit();
            }
            status(session.get(10,TimeUnit.SECONDS),201);
        }
        assertThat(count(2)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_operator WHERE operator_id=100",Integer.class)).isEqualTo(1);
    }

    private int count(long period) {return jdbc.queryForObject("SELECT count(*) FROM exam_room_session WHERE period_id=?",Integer.class,period);}
    private Map<String,Object> create(String kind,String...rooms) {return new HashMap<>(Map.of("roomIds",List.of(rooms),"dataKind",kind));}
    private String token(String type,long id) {
        var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    private ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null)headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);
    }
    private void status(ResponseEntity<JsonNode> r,int expected) {assertThat(r.getStatusCode().value()).describedAs(String.valueOf(r.getBody())).isEqualTo(expected);}
    private void code(ResponseEntity<JsonNode> r,int status,String code) {status(r,status);assertThat(r.getBody().path("error").path("code").asText()).isEqualTo(code);}
}
