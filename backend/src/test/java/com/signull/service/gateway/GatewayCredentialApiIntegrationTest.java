package com.signull.service.gateway;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.*;
import java.util.*;
import org.eclipse.paho.client.mqttv3.*;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;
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
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.junit.jupiter.*;
import org.testcontainers.utility.MountableFile;

/** 감독관 노트북 MQTT 계정 발급 API(S15P31B104-207)를 실제 PostgreSQL·mosquitto 로 확인합니다. */
@Tag("integration") @Testcontainers @DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.dispatch-enabled=false",
    "signull.gateway-credential.admin-password=test-only-mqtt-admin-password",
    "signull.gateway-credential.public-host=k15b104.p.ssafy.io","signull.gateway-credential.env=dev",
    "signull.gateway-credential.sweep-interval=PT1H"})
@Import(GatewayCredentialApiIntegrationTest.TimeConfig.class)
class GatewayCredentialApiIntegrationTest {
    static final Instant NOW=Instant.parse("2026-11-13T03:00:00Z");
    static final String KEY="1a2b3c4d5e6f7a8b";
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @Container static final GenericContainer<?> MQ=new GenericContainer<>("eclipse-mosquitto:2")
        .withCopyFileToContainer(MountableFile.forClasspathResource("mosquitto/mosquitto.conf",0644),"/mosquitto/config/mosquitto.conf")
        .withCopyFileToContainer(MountableFile.forHostPath(Path.of("..","infra","mosquitto","acl.server"),0644),"/mosquitto/config/acl")
        .withCopyFileToContainer(MountableFile.forClasspathResource("mosquitto/passwd",0644),"/mosquitto/config/passwd")
        .withCopyFileToContainer(MountableFile.forClasspathResource("mosquitto/dynamic-security.json",0666),"/mosquitto/data/dynamic-security.json")
        .withExposedPorts(1883).waitingFor(Wait.forLogMessage(".*mosquitto version .* running.*",1));
    @DynamicPropertySource static void props(DynamicPropertyRegistry r){
        r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);
        r.add("signull.gateway-credential.admin-url",GatewayCredentialApiIntegrationTest::brokerUrl);
    }
    @TestConfiguration static class TimeConfig {@Bean @Primary Clock testClock(){return Clock.fixed(NOW,ZoneOffset.UTC);}}
    @Autowired TestRestTemplate http; @Autowired JdbcTemplate db; @Autowired JwtEncoder encoder;

    static String brokerUrl(){return "tcp://"+MQ.getHost()+":"+MQ.getMappedPort(1883);}

    @BeforeEach void fixtures(){
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'기관','one','unused')");
        db.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES(1,1,'방','{}'::jsonb),(2,1,'다른 방','{}'::jsonb)");
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(1,1,'시험',DATE '2026-11-13','PREPARING')");
        db.execute("INSERT INTO exam_operator(operator_id,exam_id,name,role,credential_hash) VALUES(1,1,'감독관','PROCTOR','private-hash'),(2,1,'복도','HALLWAY','private-hash'),(3,1,'본부','HQ','private-hash'),(4,1,'다른 감독관','PROCTOR','private-hash')");
        db.execute("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES(1,1,1),(2,1,1),(3,1,1),(4,2,1)");
    }

    @Test void assignedProctorGetsWorkingGatewayAccount() throws Exception {
        var res=post("1",token("OPERATOR",1),Map.of("deviceKey",KEY));
        assertThat(res.getStatusCode().value()).isEqualTo(200);
        assertThat(res.getHeaders().getCacheControl()).contains("no-store");
        var d=res.getBody().path("data");
        assertThat(d.path("host").asText()).isEqualTo("k15b104.p.ssafy.io");
        assertThat(d.path("port").asInt()).isEqualTo(8883);
        assertThat(d.path("tls").asBoolean()).isTrue();
        assertThat(d.path("env").asText()).isEqualTo("dev");
        assertThat(d.path("gatewayId").asText()).isEqualTo("pr1-1a2b3c4d");
        assertThat(d.path("username").asText()).isEqualTo("pr1-1a2b3c4d");
        assertThat(d.path("password").asText()).matches("[A-Za-z0-9_-]{43}");
        assertThat(Instant.parse(d.path("expiresAt").asText())).isEqualTo(NOW.plus(Duration.ofMinutes(5)));
        // 시험 컨테이너는 TLS 가 없어 내부 평문 포트로 같은 계정을 확인한다
        var client=new MqttClient(brokerUrl(),"t-api-gw",new MemoryPersistence());
        var o=new MqttConnectOptions();o.setUserName(d.path("username").asText());o.setPassword(d.path("password").asText().toCharArray());o.setConnectionTimeout(5);
        client.connect(o);
        client.publish("signull/dev/v1/gw/pr1-1a2b3c4d/up","{}".getBytes(StandardCharsets.UTF_8),1,false);
        client.disconnect();client.close();

        var hallway=post("1",token("OPERATOR",2),Map.of("deviceKey",KEY));
        assertThat(hallway.getStatusCode().value()).isEqualTo(200);
        assertThat(hallway.getBody().path("data").path("gatewayId").asText()).isEqualTo("pr2-1a2b3c4d");
    }

    @Test void rejectsOtherRolesRoomsAndBadInput(){
        var body=Map.of("deviceKey",KEY);
        assertThat(post("1",null,body).getStatusCode().value()).isEqualTo(401);
        assertThat(post("1",token("ORG",1),body).getStatusCode().value()).isEqualTo(403);
        assertThat(post("1",token("OPERATOR",3),body).getStatusCode().value()).isEqualTo(403); // 본부
        assertThat(post("1",token("OPERATOR",4),body).getStatusCode().value()).isEqualTo(403); // 배정되지 않은 고사실
        assertThat(post("999",token("OPERATOR",1),body).getStatusCode().value()).isEqualTo(403); // 없는 고사실도 존재를 드러내지 않는다
        for(Object bad:List.of(Map.of("deviceKey","1A2B3C4D5E6F7A8B"),Map.of("deviceKey","1a2b3c4d"),Map.of("deviceKey",123),Map.of())){
            var res=post("1",token("OPERATOR",1),bad);
            assertThat(res.getStatusCode().value()).as(bad.toString()).isEqualTo(400);
            assertThat(res.getBody().path("error").path("code").asText()).isEqualTo("INVALID_REQUEST");
        }
        assertThat(post("abc",token("OPERATOR",1),body).getStatusCode().value()).isEqualTo(400);
    }

    private ResponseEntity<JsonNode> post(String room,String bearer,Object body){
        var h=new HttpHeaders();h.setContentType(MediaType.APPLICATION_JSON);if(bearer!=null)h.setBearerAuth(bearer);
        return http.exchange("/api/v1/rooms/"+room+"/sensor-gateway-credentials",HttpMethod.POST,new HttpEntity<>(body,h),JsonNode.class);
    }
    private String token(String type,long id){
        var claims=JwtClaimsSet.builder().issuer("signull-service-api").audience(List.of("signull-web")).subject(Long.toString(id))
            .issuedAt(NOW).notBefore(NOW).expiresAt(NOW.plusSeconds(300)).claim("principalType",type).build();
        return encoder.encode(JwtEncoderParameters.from(JwsHeader.with(MacAlgorithm.HS256).build(),claims)).getTokenValue();
    }
}
