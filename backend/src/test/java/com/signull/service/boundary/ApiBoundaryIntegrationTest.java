package com.signull.service.boundary;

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
class ApiBoundaryIntegrationTest {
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
    static final String COMMAND="3ff2e0d6-6252-4cbc-9832-aa3eeb872fc2";
    record Endpoint(HttpMethod method,String path,Map<String,Object> body,String feature) { }
    List<Endpoint> endpoints() {return List.of(
        new Endpoint(HttpMethod.POST,"/api/v1/sensors/1/identify",Map.of("commandId",COMMAND),"SENSOR-03"),
        new Endpoint(HttpMethod.POST,"/api/v1/sessions/1/sensor-replacements",Map.of("oldNodeId","1","newNodeId","2","reason","교체","expectedVersion",0),"SENSOR-04"),
        new Endpoint(HttpMethod.POST,"/api/v1/sessions/1/sensor-exclusions",Map.of("nodeId","1","reason","제외","expectedVersion",0),"SENSOR-05"),
        new Endpoint(HttpMethod.POST,"/api/v1/sessions/1/test/start",Map.of("commandId",COMMAND),"TEST-01"),
        new Endpoint(HttpMethod.POST,"/api/v1/sessions/1/test/stop",Map.of("commandId",COMMAND),"TEST-02"),
        new Endpoint(HttpMethod.GET,"/api/v1/sessions/1/events",null,"EVENT-01"),
        new Endpoint(HttpMethod.GET,"/api/v1/events/1",null,"EVENT-02"));}
    @Test void validBoundariesAreExplicitlyUnimplementedAndNeverMutateDatabase() {
        var before=snapshot();
        for(var e:endpoints()) {
            if(e.feature().equals("EVENT-01")) continue;
            var r=call(e.method(),e.path(),e.body(),org);code(r,501,"FEATURE_NOT_IMPLEMENTED");
            assertThat(r.getBody().path("error").path("details").path("feature").asText()).isEqualTo(e.feature());
            assertThat(r.getBody().has("data")).isFalse();
            assertThat(r.getHeaders().getCacheControl()).contains("no-store");
        }
        assertThat(snapshot()).isEqualTo(before);
    }
    @Test void authenticationAndOrganizationIsolationApplyToEveryBoundary() {
        for(var e:endpoints()) {
            code(call(e.method(),e.path(),e.body(),null),401,"AUTH_REQUIRED");
            code(call(e.method(),e.path(),e.body(),token("ORG",2)),403,"ACCESS_DENIED");
        }
    }
    @Test void operatorRolesRetainPreparationAndEventSeparation() {
        for(var e:endpoints()) {
            boolean event=e.feature().startsWith("EVENT");
            reached(call(e.method(),e.path(),e.body(),token("OPERATOR",1)),e);
            if(event) reached(call(e.method(),e.path(),e.body(),token("OPERATOR",2)),e);
            else code(call(e.method(),e.path(),e.body(),token("OPERATOR",2)),403,"ACCESS_DENIED");
            code(call(e.method(),e.path(),e.body(),token("OPERATOR",3)),event?403:501,event?"ACCESS_DENIED":"FEATURE_NOT_IMPLEMENTED");
        }
    }
    @Test void missingResourcesDoNotRevealExistence() {
        for(var e:endpoints()) code(call(e.method(),e.path().replace("/1/","/999/").replace("/events/1","/events/999"),e.body(),org),403,"ACCESS_DENIED");
    }
    @Test void revokedAssignmentsAndRunningExamBlockProctorPreparation() {
        jdbc.execute("DELETE FROM operator_room WHERE operator_id=3");
        for(var e:endpoints().subList(0,5)) code(call(e.method(),e.path(),e.body(),token("OPERATOR",3)),403,"ACCESS_DENIED");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (3,1,1)");
        jdbc.execute("UPDATE exam SET status='RUNNING' WHERE exam_id=1");
        for(var e:endpoints().subList(0,5)) code(call(e.method(),e.path(),e.body(),token("OPERATOR",3)),403,"ACCESS_DENIED");
    }
    @Test void sameOrganizationDifferentExamAndUnassignedRoomsAreDenied() {
        for(String path:List.of("/api/v1/sessions/3/events","/api/v1/events/3")) code(call(HttpMethod.GET,path,null,token("OPERATOR",1)),403,"ACCESS_DENIED");
        for(String path:List.of("/api/v1/sessions/4/events","/api/v1/events/4")) code(call(HttpMethod.GET,path,null,token("OPERATOR",2)),403,"ACCESS_DENIED");
        for(long id:List.of(3L,4L)) code(call(HttpMethod.POST,"/api/v1/sessions/"+id+"/test/start",Map.of("commandId",COMMAND),token("OPERATOR",3)),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/sensors/6/identify",Map.of("commandId",COMMAND),token("OPERATOR",1)),403,"ACCESS_DENIED");
    }
    @Test void replacementChecksBothNodesAndRestrictsInventoryToOrganization() {
        var e=endpoints().get(1);
        for(String field:List.of("oldNodeId","newNodeId")) for(String id:List.of("3","999")) {
            var input=new HashMap<>(e.body());input.put(field,id);code(call(e.method(),e.path(),input,org),403,"ACCESS_DENIED");
        }
        var input=new HashMap<>(e.body());input.put("newNodeId","4");code(call(e.method(),e.path(),input,token("OPERATOR",3)),403,"ACCESS_DENIED");
        input.put("newNodeId","5");code(call(e.method(),e.path(),input,token("OPERATOR",3)),403,"ACCESS_DENIED");
        code(call(e.method(),e.path(),input,org),501,"FEATURE_NOT_IMPLEMENTED");
        input.put("oldNodeId","4");code(call(e.method(),e.path(),input,org),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/sensors/5/identify",Map.of("commandId",COMMAND),token("OPERATOR",1)),403,"ACCESS_DENIED");
        code(call(HttpMethod.POST,"/api/v1/sensors/5/identify",Map.of("commandId",COMMAND),org),501,"FEATURE_NOT_IMPLEMENTED");
    }
    @Test void exclusionChecksTargetNodeMembership() {
        var e=endpoints().get(2);
        for(String node:List.of("3","4","5","999")) code(call(e.method(),e.path(),Map.of("nodeId",node,"reason","제외","expectedVersion",0),org),403,"ACCESS_DENIED");
    }
    @Test void rejectsMalformedBodiesWithoutWrites() {
        var before=snapshot();
        for(var e:endpoints().subList(0,5)) {code(call(e.method(),e.path(),Map.of(),org),400,"INVALID_REQUEST");code(call(e.method(),e.path(),null,org),400,"INVALID_REQUEST");}
        for(var e:List.of(endpoints().get(0),endpoints().get(3),endpoints().get(4)))
            for(Object value:List.of(123,"","1-1-1-1-1","not-a-uuid")) code(call(e.method(),e.path(),Map.of("commandId",value),org),400,"INVALID_REQUEST");
        var e=endpoints().get(1);
        for(String field:List.of("oldNodeId","newNodeId")) for(Object value:List.of(1,"01","0","9223372036854775808")) {
            var input=new HashMap<>(e.body());input.put(field,value);code(call(e.method(),e.path(),input,org),400,"INVALID_REQUEST");
        }
        for(var operation:List.of(endpoints().get(1),endpoints().get(2))) {
            for(Object value:List.of("0",-1,1.5,true)) {var input=new HashMap<>(operation.body());input.put("expectedVersion",value);code(call(operation.method(),operation.path(),input,org),400,"INVALID_REQUEST");}
            for(Object value:List.of("",true," ","x".repeat(4001))) {var input=new HashMap<>(operation.body());input.put("reason",value);code(call(operation.method(),operation.path(),input,org),400,"INVALID_REQUEST");}
        }
        var same=new HashMap<>(e.body());same.put("newNodeId","1");code(call(e.method(),e.path(),same,org),400,"INVALID_REQUEST");assertThat(snapshot()).isEqualTo(before);
    }
    @Test void listQueryValidationDoesNotInventSeverityVocabularyOrExposeData() {
        for(String q:List.of("limit=0","limit=101","limit=abc","severity=","status=UNKNOWN","cursor=")) code(call(HttpMethod.GET,"/api/v1/sessions/1/events?"+q,null,org),400,"INVALID_REQUEST");
        var high=call(HttpMethod.GET,"/api/v1/sessions/1/events?severity=HIGH&status=OPEN&limit=20",null,org);code(high,200,null);
        assertThat(high.getBody().path("data").path("items").findValuesAsText("eventId")).containsExactly("1");
        var none=call(HttpMethod.GET,"/api/v1/sessions/1/events?severity=SUSPICIOUS&status=OPEN&limit=20",null,org);code(none,200,null);
        assertThat(none.getBody().path("data").path("items")).isEmpty();
    }
    @Test void explicitNullAndOverflowInputsAreRejected() {
        for(var e:endpoints().subList(0,5)) {
            for(String field:e.body().keySet()) {
                var input=new HashMap<>(e.body());input.put(field,null);
                code(call(e.method(),e.path(),input,org),400,"INVALID_REQUEST");
            }
        }
        for(var e:List.of(endpoints().get(1),endpoints().get(2))) {
            var input=new HashMap<>(e.body());input.put("expectedVersion",2147483648L);
            code(call(e.method(),e.path(),input,org),400,"INVALID_REQUEST");
        }
    }
    @Test void unresolvedAssignmentAndSessionOrPeriodProgressCannotBypassPreparationGuard() {
        jdbc.execute("UPDATE operator_room SET validity_json='{\"undecided\":true}' WHERE operator_id=3");
        for(var e:endpoints().subList(0,5)) code(call(e.method(),e.path(),e.body(),token("OPERATOR",3)),403,"ACCESS_DENIED");
        jdbc.execute("UPDATE operator_room SET validity_json='{}' WHERE operator_id=3");
        for(String table:List.of("exam_room_session","exam_period")) {
            String state=table.equals("exam_period")?"status":"state";
            String snapshot=table.equals("exam_room_session")?",config_snapshot='{}'":"";
            jdbc.execute("UPDATE "+table+" SET "+state+"='RUNNING'"+snapshot);
            for(var e:endpoints().subList(0,5)) code(call(e.method(),e.path(),e.body(),token("OPERATOR",3)),403,"ACCESS_DENIED");
            jdbc.execute("UPDATE "+table+" SET "+state+"='PREPARING'");
        }
    }
    @Test void newPathsDoNotOpenUnrelatedInternalOrMutationRoutes() {
        for(String path:List.of("/api/v1/events/1","/api/v1/sensors/1/identify/extra","/internal/v1/sessions/1/events/source")) code(call(HttpMethod.PUT,path,Map.of(),org),403,"ACCESS_DENIED");
    }
    @Test void malformedPathIdsAreRejected() {
        for(var e:endpoints()) code(call(e.method(),e.path().replace("/1/","/01/").replace("/events/1","/events/01"),e.body(),org),400,"INVALID_REQUEST");
    }
    Map<String,Object> snapshot() {
        var result=new LinkedHashMap<String,Object>();
        for(String table:List.of("sensor_node","exam_room_session","exam_period","detection_event","event_action")) result.put(table,jdbc.queryForObject("SELECT COALESCE(jsonb_agg(to_jsonb(t)),'[]')::text FROM "+table+" t",String.class));
        return result;
    }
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
        jdbc.execute("INSERT INTO sensor_node(sensor_node_id,organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES (1,1,1,'n1','one','{}','{}','UNKNOWN'),(2,1,1,'n2','two','{}','{}','UNKNOWN'),(3,2,3,'n3','foreign','{}','{}','UNKNOWN'),(4,1,2,'n4','unassigned-room','{}','{}','UNKNOWN'),(5,1,NULL,'n5','inventory','{}','{}','UNKNOWN'),(6,1,4,'n6','other-exam','{}','{}','UNKNOWN')");
        org=token("ORG",1);
    }

    ResponseEntity<JsonNode> call(HttpMethod method,String path,Object body,String bearer) {var headers=new HttpHeaders();if(bearer!=null) headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);}
    String token(String type,long id) {var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id)).issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();}
    /** 구현된 EVENT-01은 200, 나머지 경계는 501이다. */
    void reached(ResponseEntity<JsonNode> response,Endpoint e) {if(e.feature().equals("EVENT-01")) code(response,200,null);else code(response,501,"FEATURE_NOT_IMPLEMENTED");}
    void code(ResponseEntity<JsonNode> response,int status,String error) {assertThat(response.getStatusCode().value()).describedAs(String.valueOf(response.getBody())).isEqualTo(status);if(error!=null) assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(error);}
}
