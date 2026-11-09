package com.signull.service.baseline;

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
        "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","auth.jwt.access-token-ttl=PT5M"})
class SignalManagementApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    @Autowired DataSource dataSource;
    @Autowired ObjectMapper json;
    @Autowired SignalManagementService service;
    String org;
    static final String BASE="/api/v1/sessions/1";

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING'),(3,1,'다른시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부',now(),now()+interval '1 hour','PREPARING'),(3,3,1,'다른시험',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A','{}'),(2,1,'B','{}'),(3,2,'외부','{}'),(4,1,'다른시험','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json,baseline_json) VALUES (1,1,1,'PREPARING','SYNTHETIC','{\"keep\":true}','{\"legacy\":true,\"valid\":true}'),(2,2,3,'PREPARING','REPLAY','{}',NULL),(3,3,4,'PREPARING','LIVE','{}',NULL),(4,1,2,'PREPARING','SYNTHETIC','{}',NULL)");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        org=token("ORG",1);
    }

    @Test void registersManualSessionAllowanceWithServerActorOnlyAndPreservesBaseline() throws Exception {
        var before=row();var input=allow();input.put("registeredBy","999").put("organizationId","2").put("valid",true).putObject("actor").put("id","999");
        var response=post(input,org);code(response,201,null);var data=response.getBody().path("data");
        assertThat(data.path("scope").asText()).isEqualTo("SESSION");assertThat(data.path("sessionId").asText()).isEqualTo("1");
        assertThat(data.path("allowedDeviceId").isTextual()).isTrue();assertThat(data.path("version").asInt()).isEqualTo(1);
        assertThat(data.path("revokedAt").isNull()).isTrue();assertThat(data.path("signalKey").asText()).isEqualTo("session-key-A");
        var stored=jdbc.queryForMap("SELECT * FROM allowed_device");assertThat(stored.get("registered_by")).isNull();
        var actor=json.readTree(stored.get("actor_json").toString());assertThat(actor.path("type").asText()).isEqualTo("ORG");assertThat(actor.path("id").asText()).isEqualTo("1");
        // meta.requestId(난수 UUID)와 meta.serverTime(나노초)에 "999"가 우연히 들어간다.
        // 본문 전체를 훑으면 수십 번에 한 번씩 무작위로 깨지므로 data 안에서만 확인한다.
        assertThat(data.toString()).doesNotContain("actor_json","registeredBy","password");
        data.properties().forEach(f->assertThat(f.getValue().asText()).as(f.getKey()).isNotEqualTo("999"));
        assertThat(response.getHeaders().getCacheControl()).isEqualTo("no-store");
        assertThat(response.getHeaders().getLocation().toString()).isEqualTo(BASE+"/allowed-devices/1");
        assertPreserved(before,1);
    }
    @Test void servicePersistsPostgresTimestampAndReturnsDatabasePrecision() {
        var data=allow();
        var principal=new SignullPrincipal(SignullPrincipal.Type.ORG,1,1,null,SignullPrincipal.Role.ORG,"기관1");
        var result=service.register(principal,1,new SignalManagementModels.Register(data.get("signalKey"),data.get("signalType"),data.get("label"),data.get("reason")));
        assertThat(result.registeredAt()).isEqualTo(jdbc.queryForObject("SELECT registered_at FROM allowed_device",java.sql.Timestamp.class).toInstant());
    }
    @ParameterizedTest @ValueSource(longs={1,3})
    void permittedOperatorIsRecordedFromCurrentDatabase(long id) throws Exception {
        var response=post(allow(),token("OPERATOR",id));code(response,201,null);
        assertThat(jdbc.queryForObject("SELECT registered_by FROM allowed_device",Long.class)).isEqualTo(id);
        var actor=json.readTree(jdbc.queryForObject("SELECT actor_json::text FROM allowed_device",String.class));assertThat(actor.path("type").asText()).isEqualTo("OPERATOR");assertThat(actor.path("id").asText()).isEqualTo(Long.toString(id));
    }
    @Test void duplicateActiveAllowanceIsConflictAndDoesNotOverwrite() {
        code(post(allow(),org),201,null);var stored=jdbc.queryForMap("SELECT * FROM allowed_device");
        code(post(allow().put("reason","different"),org),409,"ALLOWED_DEVICE_CONFLICT");
        assertThat(jdbc.queryForMap("SELECT * FROM allowed_device")).isEqualTo(stored);assertThat(version()).isEqualTo(1);
    }
    @Test void softRevokeIsIdempotentAndReallowCreatesNewHistory() throws Exception {
        code(post(allow(),org),201,null);var baseline=row();
        var first=del("1",org);code(first,200,null);var revoked=first.getBody().path("data").path("revokedAt").asText();assertThatCode(()->Instant.parse(revoked)).doesNotThrowAnyException();
        var history=jdbc.queryForMap("SELECT * FROM allowed_device");var actor=json.readTree(history.get("actor_json").toString());
        assertThat(actor.path("type").asText()).isEqualTo("ORG");assertThat(actor.path("revocation").path("actor").path("id").asText()).isEqualTo("1");
        var second=del("1",org);code(second,200,null);assertThat(second.getBody().path("data").path("revokedAt").asText()).isEqualTo(revoked);assertThat(version()).isEqualTo(2);
        assertThat(jdbc.queryForMap("SELECT * FROM allowed_device")).isEqualTo(history);assertPreserved(baseline,2);
        var newRow=post(allow(),org);code(newRow,201,null);assertThat(newRow.getBody().path("data").path("allowedDeviceId").asText()).isNotEqualTo("1");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isEqualTo(2);assertThat(version()).isEqualTo(3);
    }
    @Test void listContainsActiveAndRevokedHistoryWithSessionBoundCursorAndNoActorLeak() {
        code(post(allow(),org),201,null);code(del("1",org),200,null);code(post(allow().put("signalKey","session-key-B"),org),201,null);
        var first=call(HttpMethod.GET,BASE+"/allowed-devices?limit=1",null,org);code(first,200,null);
        var data=first.getBody().path("data");assertThat(data.path("items").size()).isEqualTo(1);assertThat(data.path("nextCursor").isTextual()).isTrue();
        assertThat(data.path("items").get(0).path("revokedAt").isTextual()).isTrue();String cursor=data.path("nextCursor").asText();
        var next=call(HttpMethod.GET,BASE+"/allowed-devices?limit=1&cursor="+cursor,null,org);code(next,200,null);assertThat(next.getBody().path("data").path("items").get(0).path("signalKey").asText()).isEqualTo("session-key-B");
        assertThat(next.getBody().toString()).doesNotContain("actor","registeredBy","registered_by");
        code(call(HttpMethod.GET,"/api/v1/sessions/4/allowed-devices?cursor="+cursor,null,org),400,"INVALID_REQUEST");
        code(call(HttpMethod.GET,BASE+"/allowed-devices?limit=101",null,org),400,"INVALID_REQUEST");
    }
    @Test void hallwayCanReadButCannotWriteOrReview() {
        var bearer=token("OPERATOR",2);code(list(bearer),200,null);code(post(allow(),bearer),403,"ACCESS_DENIED");code(del("1",bearer),403,"ACCESS_DENIED");code(review(reviewInput(),bearer),403,"ACCESS_DENIED");
    }
    @Test void allPathsRequireAuthentication() {
        code(list(null),401,"AUTH_REQUIRED");code(post(allow(),null),401,"AUTH_REQUIRED");code(del("1",null),401,"AUTH_REQUIRED");code(review(reviewInput(),null),401,"AUTH_REQUIRED");
    }
    @ParameterizedTest @ValueSource(strings={"2","999"})
    void inaccessibleSessionDoesNotRevealAllowanceOrPolicy(String id) {
        var bearer=token("OPERATOR",3);String path="/api/v1/sessions/"+id;
        code(call(HttpMethod.GET,path+"/allowed-devices",null,bearer),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,path+"/allowed-devices",allow(),org),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,path+"/baseline/reviews",reviewInput(),org),403,"ACCESS_DENIED");
    }
    @Test void operatorCannotUseOtherExamOrUnassignedRoom() {
        var bearer=token("OPERATOR",3);
        for(String id:List.of("3","4")) {String path="/api/v1/sessions/"+id;code(call(HttpMethod.GET,path+"/allowed-devices",null,bearer),403,"ACCESS_DENIED");code(call(HttpMethod.POST,path+"/allowed-devices",allow(),bearer),403,"ACCESS_DENIED");}
        code(call(HttpMethod.POST,"/api/v1/sessions/3/allowed-devices",allow(),token("OPERATOR",1)),403,"ACCESS_DENIED");
    }
    @Test void deletingIdFromAnotherSessionOrMissingIdDoesNotRevokeAnything() {
        code(post(allow(),org),201,null);var stored=jdbc.queryForMap("SELECT * FROM allowed_device");
        code(call(HttpMethod.DELETE,"/api/v1/sessions/4/allowed-devices/1",null,org),403,"ACCESS_DENIED");code(del("999",org),403,"ACCESS_DENIED");assertThat(jdbc.queryForMap("SELECT * FROM allowed_device")).isEqualTo(stored);
    }
    @ParameterizedTest @ValueSource(strings={"signalKey","signalType","label","reason"})
    void requiredAllowanceTextRejectsMissingNumbersAndBlank(String field) {
        var missing=allow();missing.remove(field);code(post(missing,org),400,"INVALID_REQUEST");
        code(post(allow().put(field,10),org),400,"INVALID_REQUEST");code(post(allow().put(field,"  "),org),400,"INVALID_REQUEST");assertThat(version()).isZero();
    }
    @Test void boundsAndRawMacAreRejectedWithoutChangingOpaqueKeysOrProtocolCodes() {
        code(post(allow().put("signalKey","k".repeat(129)),org),400,"INVALID_REQUEST");code(post(allow().put("signalType","t".repeat(21)),org),400,"INVALID_REQUEST");code(post(allow().put("label","가".repeat(101)),org),400,"INVALID_REQUEST");
        for(String mac:List.of("AA:BB:CC:DD:EE:FF","aa-bb-cc-dd-ee-ff","AABBCCDDEEFF","aabb.ccdd.eeff")) code(post(allow().put("signalKey",mac),org),400,"INVALID_REQUEST");
        code(post(allow().put("signalKey"," leading"),org),400,"INVALID_REQUEST");code(post(allow().put("signalKey","AbC_Session-Key").put("signalType","CUSTOM_CODE"),org),201,null);
        assertThat(jdbc.queryForObject("SELECT signal_key FROM allowed_device",String.class)).isEqualTo("AbC_Session-Key");
    }
    @ParameterizedTest @ValueSource(strings={"READY","STARTING","RUNNING","STOPPING","ENDED"})
    void nonPreparingSessionIsNotMutableEvenForOrganization(String state) {
        code(post(allow(),org),201,null);jdbc.update("UPDATE exam_room_session SET state=?,config_snapshot='{}' WHERE session_id=1",state);var before=row();
        code(post(allow().put("signalKey","other"),org),409,"SESSION_STATE_CONFLICT");code(del("1",org),409,"SESSION_STATE_CONFLICT");code(review(reviewInput().put("expectedVersion",1),org),409,"SESSION_STATE_CONFLICT");assertThat(row()).isEqualTo(before);
    }
    @Test void snapshotAndPeriodOrExamStateGuardWrites() {
        jdbc.execute("UPDATE exam_room_session SET config_snapshot='{}' WHERE session_id=1");code(post(allow(),org),409,"SESSION_STATE_CONFLICT");
        jdbc.execute("UPDATE exam_room_session SET config_snapshot=NULL WHERE session_id=1");jdbc.execute("UPDATE exam_period SET status='READY' WHERE period_id=1");code(post(allow(),org),409,"SESSION_STATE_CONFLICT");
        jdbc.execute("UPDATE exam_period SET status='PREPARING' WHERE period_id=1");jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");code(post(allow(),org),409,"SESSION_STATE_CONFLICT");
    }
    @Test void versionExhaustionRollsBackRegistrationAndRevocation() {
        jdbc.execute("UPDATE exam_room_session SET version=2147483647 WHERE session_id=1");code(post(allow(),org),409,"SESSION_STATE_CONFLICT");assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isZero();
        jdbc.execute("UPDATE exam_room_session SET version=0 WHERE session_id=1");code(post(allow(),org),201,null);jdbc.execute("UPDATE exam_room_session SET version=2147483647 WHERE session_id=1");code(del("1",org),409,"SESSION_STATE_CONFLICT");assertThat(jdbc.queryForObject("SELECT revoked_at FROM allowed_device",Object.class)).isNull();
    }
    @Test void futureRegistrationOrUnknownRevocationMetadataCannotBeSilentlyRewritten() {
        code(post(allow(),org),201,null);jdbc.execute("UPDATE allowed_device SET registered_at=now()+interval '1 day' WHERE allowed_device_id=1");var before=jdbc.queryForMap("SELECT * FROM allowed_device");code(del("1",org),409,"ALLOWED_DEVICE_STATE_CONFLICT");assertThat(jdbc.queryForMap("SELECT * FROM allowed_device")).isEqualTo(before);
        jdbc.execute("UPDATE allowed_device SET registered_at=now()-interval '1 hour',actor_json=actor_json||'{\"revocation\":{\"unknown\":true}}' WHERE allowed_device_id=1");before=jdbc.queryForMap("SELECT * FROM allowed_device");code(del("1",org),409,"POLICY_UNRESOLVED");assertThat(jdbc.queryForMap("SELECT * FROM allowed_device")).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"ALLOW","ALLOWED","COLLECTED","RECHECK","PENDING","FUTURE"})
    void reviewDoesNotInventDecisionSetOrPromoteLegacyResult(String decision) {
        var before=row();var response=review(reviewInput().put("decision",decision),org);code(response,409,"POLICY_UNRESOLVED");
        assertThat(response.getBody().path("error").path("details").path("blockers").toString()).contains("BASELINE_REVIEW_DECISIONS_UNRESOLVED","BASELINE_RESULT_SCHEMA_UNRESOLVED");assertThat(row()).isEqualTo(before);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isZero();
    }
    @Test void reviewsUseCurrentVersionBeforeReturningPolicyAndValidateInputTypes() {
        code(review(reviewInput().put("expectedVersion",1),org),409,"SESSION_STATE_CONFLICT");
        code(review(reviewInput().put("expectedVersion","0"),org),400,"INVALID_REQUEST");code(review(reviewInput().put("expectedVersion",0.5),org),400,"INVALID_REQUEST");code(review(reviewInput().put("decision",true),org),400,"INVALID_REQUEST");
        var absent=reviewInput();absent.remove("measurementId");code(review(absent,org),400,"INVALID_REQUEST");
        code(review(reviewInput().put("reason",false),org),400,"INVALID_REQUEST");
    }
    @Test void concurrentDuplicateRegistrationsYieldOneRowAndOneVersion() throws Exception {
        var gate=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{gate.await();return post(allow(),org);});var b=pool.submit(()->{gate.await();return post(allow(),org);});gate.countDown();
            assertThat(List.of(a.get(12,TimeUnit.SECONDS).getStatusCode().value(),b.get(12,TimeUnit.SECONDS).getStatusCode().value())).containsExactlyInAnyOrder(201,409);
        }
        assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isEqualTo(1);assertThat(version()).isEqualTo(1);
    }
    @Test void legacyRawMacIsNotExposedByListOrRevocationResponse() {
        code(post(allow(),org),201,null);jdbc.execute("UPDATE allowed_device SET signal_key='AA:BB:CC:DD:EE:FF' WHERE allowed_device_id=1");
        var listed=list(org);code(listed,409,"POLICY_UNRESOLVED");assertThat(listed.getBody().toString()).doesNotContain("AA:BB:CC:DD:EE:FF");
        var revoked=del("1",org);code(revoked,200,null);assertThat(revoked.getBody().toString()).doesNotContain("signalKey","AA:BB:CC:DD:EE:FF");
        assertThat(jdbc.queryForObject("SELECT signal_key FROM allowed_device",String.class)).isEqualTo("AA:BB:CC:DD:EE:FF");
    }
    @Test void sameKeyRemainsScopedBySessionAndProtocol() {
        code(post(allow(),org),201,null);code(post(allow().put("signalType","OTHER_PROTOCOL"),org),201,null);
        code(call(HttpMethod.POST,"/api/v1/sessions/4/allowed-devices",allow(),org),201,null);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isEqualTo(3);
        assertThat(list(org).getBody().path("data").path("items").size()).isEqualTo(2);
    }
    @Test void concurrentRevokeWritesOneHistoryAndOneVersion() throws Exception {
        code(post(allow(),org),201,null);var gate=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{gate.await();return del("1",org);});var b=pool.submit(()->{gate.await();return del("1",org);});gate.countDown();
            var first=a.get(12,TimeUnit.SECONDS);var second=b.get(12,TimeUnit.SECONDS);code(first,200,null);code(second,200,null);
            assertThat(first.getBody().path("data")).isEqualTo(second.getBody().path("data"));
        }
        assertThat(version()).isEqualTo(2);
    }
    @Test void allowanceAndBaselineRequestShareVersionAndPreserveEachOthersData() throws Exception {
        var gate=new CountDownLatch(1);var before=row();
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{gate.await();return post(allow(),org);});
            var b=pool.submit(()->{gate.await();return call(HttpMethod.POST,BASE+"/baseline-measurements",Map.of("phase","EMPTY_ROOM","commandId",UUID.randomUUID().toString(),"expectedVersion",0),org);});
            gate.countDown();code(a.get(12,TimeUnit.SECONDS),201,null);var baseline=b.get(12,TimeUnit.SECONDS);assertThat(baseline.getStatusCode().value()).isIn(202,409);
            assertThat(version()).isEqualTo(baseline.getStatusCode().value()==202?2:1);
        }
        assertThat(row().get("baseline_json")).isEqualTo(before.get("baseline_json"));assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isEqualTo(1);
        assertThat(json.readTree(row().get("control_json").toString()).path("keep").asBoolean()).isTrue();
    }
    @Test void scalarOrNulValuesNeverReachPostgresAsUncaughtErrors() {
        code(post(allow().put("label","bad\u0000text"),org),400,"INVALID_REQUEST");
        code(post(allow().put("reason",false),org),400,"INVALID_REQUEST");
        code(review(reviewInput().put("expectedVersion",-1),org),400,"INVALID_REQUEST");
        code(review(reviewInput().put("expectedVersion",2147483648L),org),400,"INVALID_REQUEST");
        code(call(HttpMethod.GET,"/api/v1/sessions/0/allowed-devices",null,org),400,"INVALID_REQUEST");
        code(del("0",org),400,"INVALID_REQUEST");
    }
    @Test void assignmentRevocationDuringLockWaitBlocksMutation() throws Exception {
        var bearer=token("OPERATOR",3);var before=row();
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.executeQuery("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE").close();}
            var pending=pool.submit(()->post(allow(),bearer));boolean waiting=false;long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);
            while(System.nanoTime()<deadline) {waiting=Boolean.TRUE.equals(jdbc.queryForObject("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND query LIKE '%exam_room%FOR UPDATE%')",Boolean.class));if(waiting) break;Thread.sleep(20);}
            try {assertThat(waiting).isTrue();jdbc.execute("DELETE FROM operator_room WHERE operator_id=3");held.commit();} finally {held.rollback();}
            code(pending.get(8,TimeUnit.SECONDS),403,"ACCESS_DENIED");
        }
        assertThat(row()).isEqualTo(before);assertThat(jdbc.queryForObject("SELECT count(*) FROM allowed_device",Integer.class)).isZero();
    }
    @Test void unknownAccessPolicyRemainsFailClosed() {
        jdbc.execute("UPDATE exam_operator SET access_policy_json='{\"unknown\":true}' WHERE operator_id=1");var bearer=token("OPERATOR",1);
        code(post(allow(),bearer),401,"AUTH_REQUIRED");code(list(bearer),401,"AUTH_REQUIRED");code(review(reviewInput(),bearer),401,"AUTH_REQUIRED");
    }
    ObjectNode allow() {return json.createObjectNode().put("signalKey","session-key-A").put("signalType","BLE_ADV").put("label","확인한 설비").put("reason","현장 확인");}
    ObjectNode reviewInput() {return json.createObjectNode().put("measurementId","measurement-1").put("signalKey","session-key-A").put("decision","ALLOW").put("expectedVersion",0);}
    int version() {return jdbc.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class);}
    Map<String,Object> row() {return jdbc.queryForMap("SELECT state,version,config_snapshot::text,baseline_json::text,control_json::text,data_kind FROM exam_room_session WHERE session_id=1");}
    void assertPreserved(Map<String,Object> before,int version) {var expected=new HashMap<>(before);expected.put("version",version);assertThat(row()).isEqualTo(expected);}
    ResponseEntity<JsonNode> post(Object body,String bearer) {return call(HttpMethod.POST,BASE+"/allowed-devices",body,bearer);}
    ResponseEntity<JsonNode> del(String id,String bearer) {return call(HttpMethod.DELETE,BASE+"/allowed-devices/"+id,null,bearer);}
    ResponseEntity<JsonNode> list(String bearer) {return call(HttpMethod.GET,BASE+"/allowed-devices",null,bearer);}
    ResponseEntity<JsonNode> review(Object body,String bearer) {return call(HttpMethod.POST,BASE+"/baseline/reviews",body,bearer);}
    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);}
    String token(String type,long id) {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    void code(ResponseEntity<JsonNode> response,int status,String error) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);if(error!=null) assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(error);}
}
