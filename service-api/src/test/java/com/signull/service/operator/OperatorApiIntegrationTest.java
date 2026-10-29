package com.signull.service.operator;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.net.URI;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.*;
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
class OperatorApiIntegrationTest {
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
        jdbc.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES (1,'기관1','one','unused-test-hash'),(2,'기관2','two','unused-test-hash')");
        jdbc.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES (1,1,'내 시험',CURRENT_DATE,'PREPARING'),(2,2,'외부 시험',CURRENT_DATE,'PREPARING'),(3,1,'다른 시험',CURRENT_DATE,'PREPARING')");
        jdbc.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES (1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING')");
        jdbc.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES (1,1,'A실','{}'),(2,1,'B실','{}'),(3,2,'외부실','{}'),(4,1,'미배정실','{}')");
        jdbc.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES (1,1,1,'PREPARING','SYNTHETIC'),(2,1,2,'PREPARING','SYNTHETIC')");
        jdbc.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role,credential_hash) VALUES (1,1,'본부','HQ','private-hash'),(2,1,'복도','HALLWAY','private-hash'),(3,1,'감독관','PROCTOR','private-hash'),(4,2,'외부본부','HQ','foreign-hash'),(5,3,'다른본부','HQ','private-hash')");
        jdbc.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (2,1,1),(3,1,1),(4,3,2)");
        jdbc.execute("SELECT setval('exam_operator_operator_id_seq',5)");
        org=token("ORG",1);
    }

    @Test void organizationCreatesOperatorAndAssignmentsWithoutIssuingCredentials() {
        var input=create("HALLWAY",List.of("1","2"));input.put("contact","무전 3");input.put("credentialHash","injected");input.put("accessCode","1234");input.put("assignedBy","2");
        var result=request(HttpMethod.POST,"/api/v1/exams/1/operators",input,org);
        assertThat(result.getStatusCode().value()).isEqualTo(201);
        var id=result.getBody().path("data").path("operatorId");assertThat(id.isTextual()).isTrue();
        assertThat(result.getBody().toString()).doesNotContain("accessToken","credential","accessCode","injected");
        long value=id.asLong();
        assertThat(jdbc.queryForObject("SELECT credential_hash FROM exam_operator WHERE operator_id=?",String.class,value)).isNull();
        assertThat(jdbc.queryForObject("SELECT access_policy_json::text FROM exam_operator WHERE operator_id=?",String.class,value)).isEqualTo("{}");
        assertThat(jdbc.queryForObject("SELECT contact FROM exam_operator WHERE operator_id=?",String.class,value)).isEqualTo("무전 3");
        assertThat(jdbc.queryForList("SELECT assigned_by FROM operator_room WHERE operator_id=?",Long.class,value)).containsExactly(1L,1L);
        assertThat(jdbc.queryForList("SELECT validity_json::text FROM operator_room WHERE operator_id=?",String.class,value)).containsExactly("{}","{}");
    }
    @Test void unassignedHqCanBeRegisteredWithoutInventingRoomOrAuthenticationPolicy() {
        var result=request(HttpMethod.POST,"/api/v1/exams/1/operators",create("HQ",List.of()),org);
        assertThat(result.getStatusCode().value()).isEqualTo(201);
        assertThat(jdbc.queryForObject("SELECT count(*) FROM operator_room WHERE operator_id=?",Integer.class,result.getBody().path("data").path("operatorId").asLong())).isZero();
    }
    @Test void organizationAndHqListsAreScopedFilteredAndExcludeSecrets() {
        for(var bearer:List.of(org,token("OPERATOR",1))) {
            var result=request(HttpMethod.GET,"/api/v1/exams/1/operators?role=HALLWAY",null,bearer);
            assertThat(result.getStatusCode().value()).isEqualTo(200);
            var items=result.getBody().path("data").path("items");assertThat(items.size()).isEqualTo(1);
            assertThat(items.get(0).path("operatorId").asText()).isEqualTo("2");
            assertThat(items.get(0).path("roomIds").get(0).asText()).isEqualTo("1");
            assertThat(items.get(0).path("periodIds").isNull()).isTrue();
            assertThat(items.get(0).path("policyStatus").asText()).isEqualTo("UNRESTRICTED");
            assertThat(result.getBody().toString()).doesNotContain("private-hash","foreign-hash","credential","accessCode","access_policy");
        }
        assertCode(request(HttpMethod.GET,"/api/v1/exams/2/operators",null,org),403,"ACCESS_DENIED");
        assertCode(request(HttpMethod.GET,"/api/v1/exams/3/operators",null,token("OPERATOR",1)),403,"ACCESS_DENIED");
    }
    @Test void paginationAndRoleFilterNeverEscapeTheParentExam() {
        var first=request(HttpMethod.GET,"/api/v1/exams/1/operators?limit=1",null,org).getBody().path("data");
        assertThat(first.path("items").get(0).path("operatorId").asText()).isEqualTo("1");
        var next=request(HttpMethod.GET,"/api/v1/exams/1/operators?limit=1&cursor="+first.path("nextCursor").asText(),null,org).getBody().path("data");
        assertThat(next.path("items").get(0).path("operatorId").asText()).isEqualTo("2");
        assertCode(request(HttpMethod.GET,"/api/v1/exams/1/operators?role=ORG",null,org),400,"INVALID_REQUEST");
    }
    @Test void onlyOrganizationMayRegisterOrReplaceAndOnlyHqMayAlsoRead() {
        for(long operator:List.of(1L,2L,3L)) {
            var bearer=token("OPERATOR",operator);
            assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",create("HQ",List.of()),bearer),403,"ACCESS_DENIED");
            assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("2"),bearer),403,"ACCESS_DENIED");
            if(operator!=1) assertCode(request(HttpMethod.GET,"/api/v1/exams/1/operators",null,bearer),403,"ACCESS_DENIED");
        }
    }
    @Test void foreignAndMissingRoomsFailWithoutPartialOperatorOrAssignmentWrites() {
        int count=jdbc.queryForObject("SELECT count(*) FROM exam_operator",Integer.class);
        for(String room:List.of("3","9999")) {
            assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",create("PROCTOR",List.of("1",room)),org),403,"ACCESS_DENIED");
            assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("2",room),org),403,"ACCESS_DENIED");
        }
        assertCode(request(HttpMethod.POST,"/api/v1/exams/2/operators",create("HQ",List.of()),org),403,"ACCESS_DENIED");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/4/rooms",rooms("1"),org),403,"ACCESS_DENIED");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/9999/rooms",rooms("1"),org),403,"ACCESS_DENIED");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_operator",Integer.class)).isEqualTo(count);
        assertThat(assigned(2)).containsExactly(1L);
    }
    @Test void duplicateRoomIdsAreConflictAndExistingSetIsPreserved() {
        assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",create("PROCTOR",List.of("1","1")),org),409,"DUPLICATE_ASSIGNMENT");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("2","2"),org),409,"DUPLICATE_ASSIGNMENT");
        assertThat(assigned(2)).containsExactly(1L);
    }
    @Test void nonemptyPeriodRestrictionsAreExplicitlyRejectedAndNeverStored() {
        var input=create("PROCTOR",List.of("1"));input.put("periodIds",List.of("1"));
        assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",input,org),409,"POLICY_UNRESOLVED");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",Map.of("roomIds",List.of("2"),"periodIds",List.of("1")),org),409,"POLICY_UNRESOLVED");
        assertThat(assigned(2)).containsExactly(1L);
        assertThat(jdbc.queryForObject("SELECT validity_json::text FROM operator_room WHERE operator_id=2",String.class)).isEqualTo("{}");
    }
    @Test void existingUnknownPolicyCannotBeClearedByReplacingAssignments() {
        jdbc.update("UPDATE operator_room SET validity_json='{\"periodIds\":[\"1\"]}' WHERE operator_id=2");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms(),org),409,"POLICY_UNRESOLVED");
        assertThat(assigned(2)).containsExactly(1L);
        var item=request(HttpMethod.GET,"/api/v1/exams/1/operators?role=HALLWAY",null,org).getBody().path("data").path("items").get(0);
        assertThat(item.path("periodIds").isNull()).isTrue();assertThat(item.path("policyStatus").asText()).isEqualTo("UNRESOLVED");
        jdbc.update("UPDATE operator_room SET validity_json='{}' WHERE operator_id=2");
        jdbc.update("UPDATE exam_operator SET access_policy_json='{\"unknownRestriction\":true}' WHERE operator_id=2");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("2"),org),409,"POLICY_UNRESOLVED");
        assertThat(jdbc.queryForObject("SELECT credential_hash FROM exam_operator WHERE operator_id=2",String.class)).isEqualTo("private-hash");
        assertThat(jdbc.queryForObject("SELECT access_policy_json->>'unknownRestriction' FROM exam_operator WHERE operator_id=2",String.class)).isEqualTo("true");
    }
    @Test void malformedInputsAndNumericIdsDoNotSilentlyChangeAssignments() {
        for(var invalid:List.of(Map.of("roomIds",List.of(1)),Map.of("roomIds",List.of("0")),Map.of("roomIds",List.of("9223372036854775808")),Map.of("roomIds","1"),Map.of("periodIds",List.of())))
            assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",invalid,org),400,"INVALID_REQUEST");
        var invalid=create("ORG",List.of());assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",invalid,org),400,"INVALID_REQUEST");
        invalid=create("PROCTOR",List.of());invalid.put("name"," ");assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",invalid,org),400,"INVALID_REQUEST");
        assertThat(assigned(2)).containsExactly(1L);
    }
    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.MethodSource("ordinalRoles")
    void numericOrdinalsCannotBeConvertedIntoWorkRoles(Object role) {
        var input=create("PROCTOR",List.of());input.put("role",role);
        assertCode(request(HttpMethod.POST,"/api/v1/exams/1/operators",input,org),400,"INVALID_REQUEST");
        assertThat(jdbc.queryForObject("SELECT count(*) FROM exam_operator",Integer.class)).isEqualTo(5);
    }
    static java.util.stream.Stream<Object> ordinalRoles() { return java.util.stream.Stream.of(0,1,2,"0","1","2"); }
    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings={"HQ","HALLWAY","PROCTOR"})
    void stringRoleCodesRemainValidWhileNumericConversionIsDisabled(String role) {
        var result=request(HttpMethod.POST,"/api/v1/exams/1/operators",create(role,List.of()),org);
        assertThat(result.getStatusCode().value()).isEqualTo(201);
        assertThat(jdbc.queryForObject("SELECT role FROM exam_operator WHERE operator_id=?",String.class,result.getBody().path("data").path("operatorId").asLong())).isEqualTo(role);
    }
    @Test void replacementImmediatelyChangesRestScopeForTheSameExistingJwt() {
        var oldToken=token("OPERATOR",2);
        assertThat(request(HttpMethod.GET,"/api/v1/rooms/1",null,oldToken).getStatusCode().value()).isEqualTo(200);
        var changed=request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("2"),org);
        assertThat(changed.getStatusCode().value()).isEqualTo(200);
        assertCode(request(HttpMethod.GET,"/api/v1/rooms/1",null,oldToken),403,"ACCESS_DENIED");
        assertThat(request(HttpMethod.GET,"/api/v1/rooms/2",null,oldToken).getStatusCode().value()).isEqualTo(200);
        assertThat(request(HttpMethod.GET,"/api/v1/me",null,oldToken).getBody().path("data").path("roomIds").toString()).isEqualTo("[\"2\"]");
    }
    @Test void emptySetRevokesAllRoomsAndEmptyPeriodArrayDoesNotInventRestriction() {
        assertThat(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",Map.of("roomIds",List.of(),"periodIds",List.of()),org).getStatusCode().value()).isEqualTo(200);
        assertThat(assigned(2)).isEmpty();
        assertCode(request(HttpMethod.GET,"/api/v1/rooms/1",null,token("OPERATOR",2)),403,"ACCESS_DENIED");
    }
    @Test void identicalReplacementPreservesAssignmentIdentityAndCredentialData() {
        long existing=jdbc.queryForObject("SELECT assignment_id FROM operator_room WHERE operator_id=2",Long.class);
        for(int i=0;i<2;i++) assertThat(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("1"),org).getStatusCode().value()).isEqualTo(200);
        assertThat(jdbc.queryForObject("SELECT assignment_id FROM operator_room WHERE operator_id=2",Long.class)).isEqualTo(existing);
        assertThat(jdbc.queryForObject("SELECT credential_hash FROM exam_operator WHERE operator_id=2",String.class)).isEqualTo("private-hash");
    }
    @Test void concurrentReplacementsProduceOneCompleteFinalSetInsteadOfMergedRows() throws Exception {
        var ready=new CountDownLatch(2);var start=new CountDownLatch(1);
        try(var pool=Executors.newVirtualThreadPerTaskExecutor()) {
            var a=pool.submit(()->{ready.countDown();start.await();return request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("1","2"),org).getStatusCode().value();});
            var b=pool.submit(()->{ready.countDown();start.await();return request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("4"),org).getStatusCode().value();});
            assertThat(ready.await(5,TimeUnit.SECONDS)).isTrue();start.countDown();
            assertThat(a.get(10,TimeUnit.SECONDS)).isEqualTo(200);assertThat(b.get(10,TimeUnit.SECONDS)).isEqualTo(200);
        }
        assertThat(assigned(2)).isIn(List.of(List.of(1L,2L),List.of(4L)));
    }
    @Test void corruptCrossInstitutionAssignmentsAreNotListedOrSilentlyNormalized() {
        jdbc.update("UPDATE operator_room SET assigned_by=2 WHERE operator_id=2");
        assertCode(request(HttpMethod.GET,"/api/v1/exams/1/operators",null,org),403,"ACCESS_DENIED");
        assertCode(request(HttpMethod.PUT,"/api/v1/operators/2/rooms",rooms("2"),org),403,"ACCESS_DENIED");
        assertThat(assigned(2)).containsExactly(1L);
    }
    private Map<String,Object> create(String role,List<String> ids) { return new HashMap<>(Map.of("name","새 담당자","role",role,"roomIds",ids)); }
    private Map<String,Object> rooms(String...ids) { return Map.of("roomIds",List.of(ids)); }
    private List<Long> assigned(long id) { return jdbc.queryForList("SELECT exam_room_id FROM operator_room WHERE operator_id=? ORDER BY exam_room_id",Long.class,id); }
    private String token(String type,long id) {
        var now=Instant.now();var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
                .issuedAt(now).notBefore(now).expiresAt(now.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
    private ResponseEntity<JsonNode> request(HttpMethod method,String path,Object body,String bearer) {
        var headers=new HttpHeaders();headers.setBearerAuth(bearer);headers.setContentType(MediaType.APPLICATION_JSON);
        return client.exchange(URI.create(client.getRootUri()+path),method,new HttpEntity<>(body,headers),JsonNode.class);
    }
    private void assertCode(ResponseEntity<JsonNode> response,int status,String code) {
        assertThat(response.getStatusCode().value()).isEqualTo(status);assertThat(response.getBody().path("error").path("code").asText()).isEqualTo(code);
    }
}
