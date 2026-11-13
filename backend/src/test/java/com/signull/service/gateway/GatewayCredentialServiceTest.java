package com.signull.service.gateway;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.access.Permission;
import com.signull.service.auth.AuthProperties;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.auth.SignullPrincipal.Role;
import com.signull.service.auth.SignullPrincipal.Type;
import com.signull.service.common.ApiProblem;
import java.time.*;
import java.util.*;
import java.util.function.Function;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.security.access.AccessDeniedException;

/** 발급 권한·입력 검증·브로커 명령 흐름·503·만료 정리 선택(S15P31B104-207)을 가짜 브로커로 확인합니다. */
class GatewayCredentialServiceTest {
    static final Instant NOW=Instant.parse("2026-11-13T03:00:00.700Z");
    static final ObjectMapper JSON=new ObjectMapper();
    final AccessPolicy access=mock(AccessPolicy.class);
    final FakeBroker broker=new FakeBroker(DynsecCommandsTest.props("test-only-secret","k15b104.p.ssafy.io","dev"));

    @Test void proctorAndHallwayReceiveOwnGatewayAccount() {
        for(Role role:List.of(Role.PROCTOR,Role.HALLWAY)) {
            broker.calls.clear();
            var principal=operator(12,role);
            when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
            var c=service(broker).issue(principal,7,"1a2b3c4d5e6f7a8b");
            assertThat(c.gatewayId()).isEqualTo("pr12-1a2b3c4d");
            assertThat(c.username()).isEqualTo(c.gatewayId());
            assertThat(c.host()).isEqualTo("k15b104.p.ssafy.io");
            assertThat(c.port()).isEqualTo(8883);
            assertThat(c.tls()).isTrue();
            assertThat(c.env()).isEqualTo("dev");
            assertThat(c.password()).matches("[A-Za-z0-9_-]{43}");
            assertThat(c.expiresAt()).isEqualTo(Instant.parse("2026-11-13T03:15:00Z"));
            assertThat(c.toString()).doesNotContain(c.password());
            verify(access,atLeastOnce()).requireRoom(principal,7,Permission.ROOM_READ);
            assertThat(broker.calls).hasSize(1);
            var create=broker.calls.get(0).get(0);
            assertThat(create.path("command").asText()).isEqualTo("createClient");
            assertThat(create.path("username").asText()).isEqualTo("pr12-1a2b3c4d");
            assertThat(create.path("password").asText()).isEqualTo(c.password());
            assertThat(create.path("textname").asText()).isEqualTo("signull exp="+c.expiresAt().getEpochSecond()+" room=7");
        }
    }

    @Test void passwordsAreFreshEachTime() {
        var principal=operator(12,Role.PROCTOR);
        when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
        var s=service(broker);
        assertThat(s.issue(principal,7,"1a2b3c4d5e6f7a8b").password()).isNotEqualTo(s.issue(principal,7,"1a2b3c4d5e6f7a8b").password());
    }

    @Test void organizationHeadquartersAndPendingAreDenied() {
        var cases=List.of(new SignullPrincipal(Type.ORG,1,1,null,Role.ORG,"기관"),operator(3,Role.HQ),operator(4,Role.PENDING_PROCTOR));
        for(var principal:cases) {
            when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
            assertThatThrownBy(()->service(broker).issue(principal,7,"1a2b3c4d5e6f7a8b")).as(principal.role().name()).isInstanceOf(AccessDeniedException.class);
        }
        assertThat(broker.calls).isEmpty();
    }

    @Test void unassignedRoomIsDeniedBeforeBroker() {
        var principal=operator(12,Role.PROCTOR);
        when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
        doThrow(new AccessDeniedException("x")).when(access).requireRoom(principal,8,Permission.ROOM_READ);
        assertThatThrownBy(()->service(broker).issue(principal,8,"1a2b3c4d5e6f7a8b")).isInstanceOf(AccessDeniedException.class);
        assertThat(broker.calls).isEmpty();
    }

    @Test void rejectsMalformedDeviceKeys() {
        var principal=operator(12,Role.PROCTOR);
        when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
        for(String bad:Arrays.asList(null,"","1a2b3c4d","1A2B3C4D5E6F7A8B","1a2b3c4d5e6f7a8z","1a2b3c4d5e6f7a8b9","1a2b-3c4d5e6f7a8")) {
            assertThatThrownBy(()->service(broker).issue(principal,7,bad)).as(String.valueOf(bad)).isInstanceOfSatisfying(ApiProblem.class,p->{
                assertThat(p.status()).isEqualTo(HttpStatus.BAD_REQUEST);assertThat(p.code()).isEqualTo("INVALID_REQUEST");});
        }
        assertThat(broker.calls).isEmpty();
    }

    @Test void unconfiguredReturns503WithoutBrokerCall() {
        var principal=operator(12,Role.PROCTOR);
        when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
        for(var p:List.of(DynsecCommandsTest.props("","h","dev"),DynsecCommandsTest.props("s","","dev"),DynsecCommandsTest.props("s","h",""))) {
            var off=new FakeBroker(p);
            assertThatThrownBy(()->service(off,p).issue(principal,7,"1a2b3c4d5e6f7a8b")).isInstanceOfSatisfying(ApiProblem.class,this::unavailable);
            assertThat(service(off,p).sweepExpired()).isZero();
            assertThat(off.calls).isEmpty();
        }
    }

    @Test void existingAccountGetsNewPasswordExpiryAndIsEnabled() {
        var principal=operator(12,Role.HALLWAY);
        when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
        broker.reply=cmds->cmds.get(0).path("command").asText().equals("createClient")
                ?List.of(response("createClient","Client already exists")):cmds.stream().map(c->response(c.path("command").asText(),null)).toList();
        var c=service(broker).issue(principal,7,"1a2b3c4d5e6f7a8b");
        assertThat(broker.calls).hasSize(2);
        var refresh=broker.calls.get(1);
        assertThat(refresh).extracting(n->n.path("command").asText()).containsExactly("setClientPassword","modifyClient","enableClient");
        assertThat(refresh).allSatisfy(n->assertThat(n.path("username").asText()).isEqualTo("pr12-1a2b3c4d"));
        assertThat(refresh.get(0).path("password").asText()).isEqualTo(c.password());
        assertThat(refresh.get(1).path("textname").asText()).isEqualTo("signull exp="+c.expiresAt().getEpochSecond()+" room=7");
    }

    @Test void brokerFailuresBecome503() {
        var principal=operator(12,Role.PROCTOR);
        when(access.requireCapability(principal,Permission.ROOM_READ)).thenReturn(principal);
        List<Function<List<ObjectNode>,List<JsonNode>>> failures=List.of(
            cmds->{throw new DynsecAdminClient.DynsecUnavailableException("response timeout");},
            cmds->List.of(response("createClient","Internal error")),
            cmds->cmds.get(0).path("command").asText().equals("createClient")?List.of(response("createClient","Client already exists"))
                    :List.of(response("setClientPassword",null),response("modifyClient","Client not found"),response("enableClient",null)));
        for(var f:failures) {
            broker.reply=f;
            assertThatThrownBy(()->service(broker).issue(principal,7,"1a2b3c4d5e6f7a8b")).isInstanceOfSatisfying(ApiProblem.class,this::unavailable);
        }
    }

    @Test void sweeperDisablesOnlyExpiredAutoAccounts() throws Exception {
        long now=NOW.getEpochSecond();
        var listed=JSON.readTree("""
            {"command":"listClients","data":{"clients":[
              {"username":"signull-api","textname":"Dynsec admin user"},
              {"username":"pr12-1a2b3c4d","textname":"signull exp=%d room=7"},
              {"username":"pr13-1a2b3c4d","textname":"signull exp=%d room=7"},
              {"username":"pr14-1a2b3c4d","textname":"signull exp=%d room=7"}]}}""".formatted(now-1,now+100,now-500));
        broker.reply=cmds->cmds.get(0).path("command").asText().equals("listClients")?List.of(listed)
                :cmds.stream().map(c->response("disableClient",c.path("username").asText().equals("pr14-1a2b3c4d")?"Client not found":null)).toList();
        assertThat(service(broker).sweepExpired()).isEqualTo(1);
        assertThat(broker.calls).hasSize(2);
        assertThat(broker.calls.get(0).get(0).path("verbose").asBoolean()).isTrue();
        assertThat(broker.calls.get(1)).extracting(n->n.path("command").asText()+":"+n.path("username").asText())
                .containsExactly("disableClient:pr12-1a2b3c4d","disableClient:pr14-1a2b3c4d");

        broker.calls.clear();
        broker.reply=cmds->{throw new DynsecAdminClient.DynsecUnavailableException("broker error reason=32103");};
        assertThat(service(broker).sweepExpired()).isZero(); // 브로커 장애는 다음 주기에 다시 시도
    }

    private void unavailable(ApiProblem p) {
        assertThat(p.status()).isEqualTo(HttpStatus.SERVICE_UNAVAILABLE);
        assertThat(p.code()).isEqualTo("MQTT_CREDENTIAL_UNAVAILABLE");
    }
    private GatewayCredentialService service(FakeBroker b) { return service(b,DynsecCommandsTest.props("test-only-secret","k15b104.p.ssafy.io","dev")); }
    private GatewayCredentialService service(FakeBroker b,GatewayCredentialProperties p) {
        var auth=new AuthProperties(new AuthProperties.Jwt(null,"signull-service-api","signull-web",Duration.ofMinutes(15)),new AuthProperties.Login(20,Duration.ofMinutes(1)));
        return new GatewayCredentialService(access,b,p,auth,Clock.fixed(NOW,ZoneOffset.UTC));
    }
    private static SignullPrincipal operator(long id,Role role) { return new SignullPrincipal(Type.OPERATOR,id,1,1L,role,"담당자"); }
    static JsonNode response(String command,String error) {
        var n=JSON.createObjectNode().put("command",command);
        if(error!=null)n.put("error",error);
        return n;
    }

    /** 명령을 기록하고 정해진 응답을 돌려주는 가짜 전송 계층입니다. */
    static final class FakeBroker extends DynsecAdminClient {
        final List<List<ObjectNode>> calls=new ArrayList<>();
        Function<List<ObjectNode>,List<JsonNode>> reply=cmds->cmds.stream().map(c->response(c.path("command").asText(),null)).toList();
        FakeBroker(GatewayCredentialProperties p) { super(p,JSON); }
        @Override List<JsonNode> execute(List<ObjectNode> commands) { calls.add(commands); return reply.apply(commands); }
    }
}
