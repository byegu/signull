package com.signull.service.baseline;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import java.net.URI;
import java.time.Instant;
import java.time.Clock;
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
import org.springframework.jdbc.core.simple.JdbcClient;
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
class BaselineApiIntegrationTest {
    @Container static final PostgreSQLContainer<?> POSTGRES=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void database(DynamicPropertyRegistry r) {
        r.add("spring.datasource.url",POSTGRES::getJdbcUrl);r.add("spring.datasource.username",POSTGRES::getUsername);r.add("spring.datasource.password",POSTGRES::getPassword);
    }
    @Autowired TestRestTemplate client;
    @Autowired JdbcTemplate jdbc;
    @Autowired JwtEncoder encoder;
    @Autowired DataSource dataSource;
    @Autowired ObjectMapper json;
    @Autowired JdbcClient query;
    @Autowired AccessPolicy policy;
    @Autowired AuthStore auth;
    @Autowired Clock clock;
    String org;
    static final String COMMAND="38f565f9-60e8-4ab7-9ef5-f80c30b08705";
    static final String BASE="/api/v1/sessions/1";

    @BeforeEach void fixtures() {
        jdbc.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused'),(2,'기관2','two','unused')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험',CURRENT_DATE,'PREPARING'),(2,2,'외부',CURRENT_DATE,'PREPARING'),(3,1,'다른시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING'),(2,2,1,'외부',now(),now()+interval '1 hour','PREPARING'),(3,3,1,'다른시험',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A','{}'),(2,1,'B','{}'),(3,2,'외부','{}'),(4,1,'다른시험','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind,control_json) VALUES (1,1,1,'PREPARING','SYNTHETIC','{\"keep\":{\"value\":1}}'),(2,2,3,'PREPARING','REPLAY','{}'),(3,3,4,'PREPARING','LIVE','{}'),(4,1,2,'PREPARING','SYNTHETIC','{}')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role) VALUES (1,1,'본부','HQ'),(2,1,'복도','HALLWAY'),(3,1,'감독관','PROCTOR')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1)");
        org=token("ORG",1);
    }

    @Test void acceptsDurableRequestWithoutInventingMeasurementOrChangingOtherData() throws Exception {
        var room=jdbc.queryForMap("SELECT * FROM exam_room WHERE exam_room_id=1");
        var accepted=post("1",input("EMPTY_ROOM",COMMAND,0),org);code(accepted,202,null);
        var receipt=accepted.getBody().path("data");
        assertThat(receipt.path("phase").asText()).isEqualTo("EMPTY_ROOM");
        assertThat(receipt.path("commandId").asText()).isEqualTo(COMMAND);
        assertThatCode(()->UUID.fromString(receipt.path("measurementId").asText())).doesNotThrowAnyException();
        assertThat(receipt.path("status").asText()).isEqualTo("QUEUED");
        assertThat(receipt.path("dispatchStatus").asText()).isEqualTo("NOT_DISPATCHED");
        assertThat(receipt.path("version").asInt()).isEqualTo(1);
        assertThat(receipt.path("requestedLayoutVersion").asInt()).isZero();
        assertThat(receipt.path("comparisonPerformed").asBoolean()).isFalse();
        assertThat(receipt.path("comparisonMeasurementId").isNull()).isTrue();
        assertThatCode(()->Instant.parse(receipt.path("requestedAt").asText())).doesNotThrowAnyException();
        var row=row();assertThat(row.get("state")).isEqualTo("PREPARING");assertThat(row.get("version")).isEqualTo(1);
        assertThat(row.get("baseline_json")).isNull();assertThat(row.get("config_snapshot")).isNull();
        var control=json.readTree(row.get("control_json").toString());
        assertThat(control.path("keep").path("value").asInt()).isEqualTo(1);
        assertThat(control.path("baselineMeasurementRequests").path("requests").path(COMMAND).path("receipt")).isEqualTo(receipt);
        assertThat(jdbc.queryForMap("SELECT * FROM exam_room WHERE exam_room_id=1")).isEqualTo(room);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM sensor_node",Integer.class)).isZero();
    }
    @Test void noResultIsUnknownRatherThanEmptySignalsOrValidBaseline() {
        var view=get("1",org);code(view,200,null);var data=view.getBody().path("data");
        assertThat(data.path("resultStatus").asText()).isEqualTo("NOT_AVAILABLE");
        for(String field:List.of("baseline","signals","unresolvedCount","configVersion","valid")) assertThat(data.path(field).isNull()).describedAs(field).isTrue();
        assertThat(data.path("phases").size()).isEqualTo(2);
        data.path("phases").forEach(p->assertThat(p.path("latestRequest").isNull()).isTrue());
        assertThat(view.getHeaders().getCacheControl()).contains("no-store");
    }
    @Test void bothPhasesCanBeQueuedWithoutInventingExecutionOrderOrComparisonPolicy() {
        var first=post("1",input("AFTER_COLLECTION",COMMAND,0),org);code(first,202,null);
        var secondCommand=UUID.randomUUID().toString();var second=post("1",input("EMPTY_ROOM",secondCommand,1),org);code(second,202,null);
        var data=get("1",org).getBody().path("data");assertThat(data.path("version").asInt()).isEqualTo(2);
        assertThat(data.path("phases").get(0).path("latestRequest").path("commandId").asText()).isEqualTo(secondCommand);
        assertThat(data.path("phases").get(1).path("latestRequest").path("commandId").asText()).isEqualTo(COMMAND);
        assertThat(data.path("baseline").isNull()).isTrue();
    }
    @Test void legacyResultIsReturnedAsUnverifiedAndNeverOverwrittenOrPromoted() throws Exception {
        var stored=json.readTree("{\"valid\":true,\"signals\":[{\"signalKey\":\"test-session-key\"}],\"schemaVersion\":77}");
        jdbc.update("UPDATE exam_room_session SET baseline_json=CAST(? AS jsonb) WHERE session_id=1",stored.toString());
        var before=jdbc.queryForObject("SELECT baseline_json::text FROM exam_room_session WHERE session_id=1",String.class);
        code(post("1",input("AFTER_COLLECTION",COMMAND,0),org),202,null);
        var data=get("1",org).getBody().path("data");assertThat(data.path("baseline")).isEqualTo(stored);
        assertThat(data.path("resultStatus").asText()).isEqualTo("UNVERIFIED");
        for(String field:List.of("signals","unresolvedCount","configVersion","valid")) assertThat(data.path(field).isNull()).isTrue();
        assertThat(jdbc.queryForObject("SELECT baseline_json::text FROM exam_room_session WHERE session_id=1",String.class)).isEqualTo(before);
    }
    @Test void ignoredClientClaimsCannotForgeCompletionOrMeasurements() {
        var input=input("EMPTY_ROOM",COMMAND,0);input.put("forceReady",true).put("baselinePassed",true).put("minimumSensors",0).put("measurementId","forged").put("status","COMPLETED");
        var result=post("1",input,org);code(result,202,null);var data=result.getBody().path("data");
        assertThat(data.path("measurementId").asText()).isNotEqualTo("forged");assertThat(data.path("status").asText()).isEqualTo("QUEUED");
        assertThat(row().get("baseline_json")).isNull();
        var ready=call(HttpMethod.POST,BASE+"/ready",Map.of("expectedVersion",1),org);code(ready,409,"PREPARATION_INCOMPLETE");
        assertThat(ready.getBody().path("error").path("details").path("blockers").toString()).contains("BASELINE_REQUIRED","BASELINE_PASS_CRITERIA_UNRESOLVED","MINIMUM_SENSOR_COUNT_UNRESOLVED");
    }
    @Test void preparationRolesCanRequestButHallwayCanOnlyRead() {
        int version=0;
        for(String bearer:List.of(org,token("OPERATOR",1),token("OPERATOR",3))) code(post("1",input("EMPTY_ROOM",UUID.randomUUID().toString(),version++),bearer),202,null);
        for(String bearer:List.of(org,token("OPERATOR",1),token("OPERATOR",2),token("OPERATOR",3))) code(get("1",bearer),200,null);
        var before=row();code(post("1",input("EMPTY_ROOM",COMMAND,3),token("OPERATOR",2)),403,"ACCESS_DENIED");assertThat(row()).isEqualTo(before);
    }
    @Test void foreignExamRoomAndMissingSessionDoNotExposeReceiptsOrVersions() {
        for(String id:List.of("2","3","4","999")) {
            var r=post(id,input("EMPTY_ROOM",COMMAND,0),token("OPERATOR",3));code(r,403,"ACCESS_DENIED");
            assertThat(r.getBody().toString()).doesNotContain("currentVersion","measurementId");code(get(id,token("OPERATOR",3)),403,"ACCESS_DENIED");
        }
        code(get("3",token("OPERATOR",1)),403,"ACCESS_DENIED");code(get("2",org),403,"ACCESS_DENIED");
        code(post("1",input("EMPTY_ROOM",COMMAND,0),null),401,"AUTH_REQUIRED");code(get("1",null),401,"AUTH_REQUIRED");
    }
    @ParameterizedTest @ValueSource(strings={"policy","validity","assigner","deleted"})
    void currentDatabaseRestrictionsApplyToReadAndWrite(String change) {
        var bearer=token("OPERATOR",3);
        switch(change) {
            case "policy"->jdbc.execute("UPDATE exam_operator SET access_policy_json='{\"periodIds\":[1]}' WHERE operator_id=3");
            case "validity"->jdbc.execute("UPDATE operator_room SET validity_json='{\"periodIds\":[1]}' WHERE operator_id=3");
            case "assigner"->jdbc.execute("UPDATE operator_room SET assigned_by=2 WHERE operator_id=3");
            default->jdbc.execute("DELETE FROM operator_room WHERE operator_id=3");
        }
        int status=change.equals("policy")?401:403;String error=status==401?"AUTH_REQUIRED":"ACCESS_DENIED";
        var before=row();code(post("1",input("EMPTY_ROOM",COMMAND,0),bearer),status,error);code(get("1",bearer),status,error);assertThat(row()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"phase:null","phase:12","phase:\"empty_room\"","phase:\"OTHER\"","commandId:null","commandId:1","commandId:\"bad\"","commandId:\"1-1-1-1-1\"","expectedVersion:null","expectedVersion:\"0\"","expectedVersion:0.5","expectedVersion:true","expectedVersion:-1","expectedVersion:2147483648"})
    void strictlyValidatesInputTypesAndRanges(String invalid) throws Exception {
        int separator=invalid.indexOf(':');var request=input("EMPTY_ROOM",COMMAND,0);
        request.set(invalid.substring(0,separator),json.readTree(invalid.substring(separator+1)));
        var before=row();code(post("1",request,org),400,"INVALID_REQUEST");assertThat(row()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"phase","commandId","expectedVersion"})
    void missingRequiredFieldsAreRejected(String field) {var request=input("EMPTY_ROOM",COMMAND,0);request.remove(field);code(post("1",request,org),400,"INVALID_REQUEST");}
    @ParameterizedTest @ValueSource(strings={"01","0","x","9223372036854775808"})
    void validatesSessionIdsForBothRoutes(String id) {code(post(id,input("EMPTY_ROOM",COMMAND,0),org),400,"INVALID_REQUEST");code(get(id,org),400,"INVALID_REQUEST");}
    @Test void exactRetriesReusePersistedReceiptAndDoNotIncrementVersion() {
        var request=input("EMPTY_ROOM",COMMAND,0);var first=post("1",request,org);code(first,202,null);var before=row();
        var repeat=post("1",request,org);code(repeat,202,null);assertThat(repeat.getBody().path("data")).isEqualTo(first.getBody().path("data"));assertThat(row()).isEqualTo(before);
        code(post("1",input("AFTER_COLLECTION",COMMAND,0),org),409,"COMMAND_PAYLOAD_CONFLICT");
        code(post("1",input("EMPTY_ROOM",COMMAND,1),org),409,"COMMAND_PAYLOAD_CONFLICT");assertThat(row()).isEqualTo(before);
    }
    @Test void sameCommandIsScopedToItsOwnSession() {
        var first=post("1",input("EMPTY_ROOM",COMMAND,0),org);code(first,202,null);
        var other=post("4",input("EMPTY_ROOM",COMMAND,0),org);code(other,202,null);
        assertThat(first.getBody().path("data").path("measurementId")).isNotEqualTo(other.getBody().path("data").path("measurementId"));
    }
    @Test void uuidCaseDoesNotCreateASecondCommand() {
        var first=post("1",input("EMPTY_ROOM",COMMAND.toUpperCase(Locale.ROOT),0),org);code(first,202,null);
        assertThat(first.getBody().path("data").path("commandId").asText()).isEqualTo(COMMAND);
        var before=row();var repeated=post("1",input("EMPTY_ROOM",COMMAND,0),org);code(repeated,202,null);
        assertThat(repeated.getBody().path("data")).isEqualTo(first.getBody().path("data"));assertThat(row()).isEqualTo(before);
    }
    @Test void latestPhaseRequestUsesAcceptedVersionRatherThanJsonKeyOrder() {
        String earlier="ffffffff-ffff-4fff-8fff-ffffffffffff",later="00000000-0000-4000-8000-000000000001";
        code(post("1",input("EMPTY_ROOM",earlier,0),org),202,null);code(post("1",input("EMPTY_ROOM",later,1),org),202,null);
        var view=get("1",org);code(view,200,null);
        assertThat(view.getBody().path("data").path("phases").get(0).path("latestRequest").path("commandId").asText()).isEqualTo(later);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_room_session s,LATERAL jsonb_object_keys(s.control_json->'baselineMeasurementRequests'->'requests') WHERE session_id=1",Integer.class)).isEqualTo(2);
    }
    @Test void aNewServiceInstanceReadsThePersistedRequestRatherThanMemory() {
        var first=post("1",input("EMPTY_ROOM",COMMAND,0),org);code(first,202,null);
        var fresh=new BaselineService(query,policy,auth,json,clock);
        var view=fresh.detail(auth.resolve(SignullPrincipal.Type.ORG,1),1);
        assertThat(json.valueToTree(view).path("phases").get(0).path("latestRequest")).isEqualTo(first.getBody().path("data"));
    }
    @Test void staleAndExhaustedVersionNeverWrite() {
        jdbc.execute("UPDATE exam_room_session SET version=7 WHERE session_id=1");var before=row();
        var stale=post("1",input("EMPTY_ROOM",COMMAND,0),org);code(stale,409,"SESSION_STATE_CONFLICT");
        assertThat(stale.getBody().path("error").path("details").path("currentVersion").asInt()).isEqualTo(7);assertThat(row()).isEqualTo(before);
        jdbc.execute("UPDATE exam_room_session SET version=2147483647 WHERE session_id=1");before=row();
        code(post("1",input("EMPTY_ROOM",COMMAND,Integer.MAX_VALUE),org),409,"SESSION_STATE_CONFLICT");assertThat(row()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"READY","STARTING","RUNNING","STOPPING","ENDED"})
    void frozenSessionRejectsNewMeasurementAndPreservesSnapshotAndResult(String state) {
        jdbc.update("UPDATE exam_room_session SET state=?,config_snapshot='{\"keep\":true}',baseline_json='{\"keep\":true}' WHERE session_id=1",state);
        var before=row();code(post("1",input("EMPTY_ROOM",COMMAND,0),org),409,"SESSION_STATE_CONFLICT");assertThat(row()).isEqualTo(before);code(get("1",org),200,null);
    }
    @Test void aCompletedReceiptCanBeRetriedAfterContextFreezesWithoutNewWork() {
        var request=input("EMPTY_ROOM",COMMAND,0);var first=post("1",request,org);code(first,202,null);
        jdbc.execute("UPDATE exam_room_session SET state='READY',config_snapshot='{\"keep\":true}' WHERE session_id=1");var before=row();
        var repeat=post("1",request,org);code(repeat,202,null);assertThat(repeat.getBody().path("data")).isEqualTo(first.getBody().path("data"));assertThat(row()).isEqualTo(before);
    }
    @ParameterizedTest @ValueSource(strings={"READY","RUNNING","ENDED"})
    void frozenPeriodRejectsNewRequest(String state) {
        jdbc.update("UPDATE exam_period SET status=? WHERE period_id=1",state);var before=row();
        code(post("1",input("EMPTY_ROOM",COMMAND,0),org),409,"SESSION_STATE_CONFLICT");assertThat(row()).isEqualTo(before);
    }
    @Test void snapshotOrRunningExamCannotStartNewPreparation() {
        jdbc.execute("UPDATE exam_room_session SET config_snapshot='{}' WHERE session_id=1");var before=row();
        code(post("1",input("EMPTY_ROOM",COMMAND,0),org),409,"SESSION_STATE_CONFLICT");assertThat(row()).isEqualTo(before);
        jdbc.execute("UPDATE exam_room_session SET config_snapshot=NULL WHERE session_id=1");jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        code(post("1",input("EMPTY_ROOM",COMMAND,0),org),409,"SESSION_STATE_CONFLICT");
        code(get("1",token("OPERATOR",3)),403,"ACCESS_DENIED");code(get("1",token("OPERATOR",2)),200,null);code(get("1",token("OPERATOR",1)),200,null);
    }
    @ParameterizedTest @ValueSource(strings={"{\"schemaVersion\":2,\"requests\":{}}","{\"schemaVersion\":1,\"requests\":[]}","{}","[]","{\"schemaVersion\":1,\"requests\":{\"38f565f9-60e8-4ab7-9ef5-f80c30b08705\":{}}}"})
    void unknownRequestStorageShapeIsPreservedRatherThanRepaired(String namespace) {
        jdbc.update("UPDATE exam_room_session SET control_json=jsonb_build_object('baselineMeasurementRequests',CAST(? AS jsonb),'keep',true) WHERE session_id=1",namespace);
        var before=row();code(post("1",input("EMPTY_ROOM",COMMAND,0),org),409,"POLICY_UNRESOLVED");code(get("1",org),409,"POLICY_UNRESOLVED");assertThat(row()).isEqualTo(before);
    }
    @Test void differentConcurrentCommandsCannotBothUseSameExpectedVersion() throws Exception {concurrent(false);}
    @Test void sameConcurrentCommandCreatesExactlyOneReceipt() throws Exception {concurrent(true);}
    void concurrent(boolean same) throws Exception {
        var gate=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var first=pool.submit(()->{gate.await();return post("1",input("EMPTY_ROOM",COMMAND,0),org);});
            var second=pool.submit(()->{gate.await();return post("1",input("EMPTY_ROOM",same?COMMAND:UUID.randomUUID().toString(),0),org);});
            gate.countDown();var a=first.get(12,TimeUnit.SECONDS);var b=second.get(12,TimeUnit.SECONDS);
            assertThat(List.of(a.getStatusCode().value(),b.getStatusCode().value())).containsExactlyInAnyOrder(202,same?202:409);
            if(same) assertThat(a.getBody().path("data")).isEqualTo(b.getBody().path("data"));
        }
        assertThat(jdbc.queryForObject("SELECT version FROM exam_room_session WHERE session_id=1",Integer.class)).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_room_session s,LATERAL jsonb_object_keys(s.control_json->'baselineMeasurementRequests'->'requests') WHERE session_id=1",Integer.class)).isEqualTo(1);
    }
    @Test void revokedAssignmentDuringRoomLockWaitCannotWriteOrRevealReceipt() throws Exception {
        var before=row();var bearer=token("OPERATOR",3);
        try(var held=dataSource.getConnection();var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            held.setAutoCommit(false);try(var statement=held.createStatement()){statement.executeQuery("SELECT exam_room_id FROM exam_room WHERE exam_room_id=1 FOR UPDATE").close();}
            var pending=pool.submit(()->post("1",input("EMPTY_ROOM",COMMAND,0),bearer));
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(5);boolean waiting=false;
            while(System.nanoTime()<deadline) {
                waiting=Boolean.TRUE.equals(jdbc.queryForObject("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND query LIKE '%exam_room%FOR UPDATE%')",Boolean.class));
                if(waiting) break;Thread.sleep(20);
            }
            try {assertThat(waiting).isTrue();jdbc.execute("DELETE FROM operator_room WHERE operator_id=3");held.commit();}
            finally {held.rollback();}
            var response=pending.get(8,TimeUnit.SECONDS);code(response,403,"ACCESS_DENIED");assertThat(response.getBody().toString()).doesNotContain("currentVersion","measurementId");
        }
        assertThat(row()).isEqualTo(before);
    }
    @Test void privateCommandMetadataIsNotReturnedByBaselineRead() {
        code(post("1",input("EMPTY_ROOM",COMMAND,0),org),202,null);
        var response=get("1",org);code(response,200,null);
        assertThat(response.getBody().toString()).doesNotContain("requestedBy","baselineMeasurementRequests","keep","expectedVersion");
    }
    ObjectNode input(String phase,String command,int version) {return json.createObjectNode().put("phase",phase).put("commandId",command).put("expectedVersion",version);}
    Map<String,Object> row() {return jdbc.queryForMap("SELECT state,version,config_snapshot::text,baseline_json::text,control_json::text,data_kind FROM exam_room_session WHERE session_id=1");}
    ResponseEntity<JsonNode> post(String id,Object body,String bearer) {return call(HttpMethod.POST,"/api/v1/sessions/"+id+"/baseline-measurements",body,bearer);}
    ResponseEntity<JsonNode> get(String id,String bearer) {return call(HttpMethod.GET,"/api/v1/sessions/"+id+"/baseline",null,bearer);}
    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {
        var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);
    }
    String token(String type,long id) {
        var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    void code(ResponseEntity<JsonNode> r,int status,String error) {
        assertThat(r.getStatusCode().value()).describedAs(String.valueOf(r.getBody())).isEqualTo(status);
        if(error!=null) assertThat(r.getBody().path("error").path("code").asText()).isEqualTo(error);
    }
}
