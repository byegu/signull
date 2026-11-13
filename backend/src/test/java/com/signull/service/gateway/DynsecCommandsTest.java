package com.signull.service.gateway;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Duration;
import java.time.Instant;
import org.junit.jupiter.api.Test;

/** 게이트웨이 ID·만료 기록·만료 계정 선택·설정 검증 규칙(S15P31B104-207)을 브로커 없이 확인합니다. */
class DynsecCommandsTest {
    @Test void gatewayIdFollowsAutoAccountRule() {
        String id=DynsecCommands.gatewayId(12,"1a2b3c4d5e6f7a8b");
        assertThat(id).isEqualTo("pr12-1a2b3c4d");
        assertThat(DynsecCommands.AUTO_ACCOUNT.matcher(id).matches()).isTrue();
        assertThat(DynsecCommands.AUTO_ACCOUNT.matcher(DynsecCommands.gatewayId(Long.MAX_VALUE,"ffffffffffffffff")).matches()).isTrue();
        for(String bad:new String[]{null,"","1a2b3c4d","1A2B3C4D5E6F7A8B","1a2b3c4d5e6f7a8g","1a2b3c4d5e6f7a8b0"," 1a2b3c4d5e6f7a8"})
            assertThatThrownBy(()->DynsecCommands.gatewayId(12,bad)).as(String.valueOf(bad)).isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(()->DynsecCommands.gatewayId(0,"1a2b3c4d5e6f7a8b")).isInstanceOf(IllegalArgumentException.class);
    }

    @Test void textnameRoundTripsExpiry() {
        var at=Instant.parse("2026-11-13T12:00:00Z");
        assertThat(DynsecCommands.textname(at,7)).isEqualTo("signull exp="+at.getEpochSecond()+" room=7");
        assertThat(DynsecCommands.expiry(DynsecCommands.textname(at,7))).hasValue(at.getEpochSecond());
        assertThat(DynsecCommands.expiry("signull exp=5")).hasValue(5);
        assertThat(DynsecCommands.expiry(null)).isEmpty();
        assertThat(DynsecCommands.expiry("Dynsec admin user")).isEmpty();
        assertThat(DynsecCommands.expiry("signull exp=abc room=1")).isEmpty();
        assertThat(DynsecCommands.expiry("signull exp=99999999999999999999 room=1")).isEmpty();
    }

    @Test void buildsCreateAndRefreshCommandsInBrokerOrder() {
        var create=DynsecCommands.createClient("pr1-00000000","pw","signull exp=1 room=1");
        assertThat(create.path("command").asText()).isEqualTo("createClient");
        assertThat(create.path("username").asText()).isEqualTo("pr1-00000000");
        assertThat(create.path("textname").asText()).isEqualTo("signull exp=1 room=1");
        assertThat(create.has("roles")).isFalse(); // 역할은 만들지 않는다. 토픽 권한은 acl_file 의 %u 규칙
        var refresh=DynsecCommands.refreshClient("pr1-00000000","pw2","signull exp=2 room=1");
        assertThat(refresh).extracting(n->n.path("command").asText()).containsExactly("setClientPassword","modifyClient","enableClient");
        assertThat(refresh.get(0).path("password").asText()).isEqualTo("pw2");
        assertThat(refresh.get(1).path("textname").asText()).isEqualTo("signull exp=2 room=1");
        assertThat(refresh.get(1).has("password")).isFalse();
    }

    @Test void parsesBrokerErrors() throws Exception {
        var mapper=new ObjectMapper();
        assertThat(DynsecCommands.error(mapper.readTree("{\"command\":\"createClient\",\"correlationData\":\"x-0\"}"))).isNull();
        assertThat(DynsecCommands.error(mapper.readTree("{\"command\":\"createClient\",\"error\":\"Client already exists\"}")))
                .isEqualTo(DynsecCommands.ALREADY_EXISTS);
    }

    @Test void selectsOnlyExpiredEnabledAutoAccounts() throws Exception {
        long now=1_800_000_000L;
        var list=new ObjectMapper().readTree("""
            {"command":"listClients","data":{"totalCount":8,"clients":[
              {"username":"signull-api","textname":"signull exp=1 room=1","roles":[{"rolename":"admin"}]},
              {"username":"lab-gw-01","textname":"signull exp=1 room=1"},
              {"username":"pr12-1a2b3c4d","textname":"signull exp=%d room=1"},
              {"username":"pr12-0000aaaa","textname":"signull exp=%d room=1"},
              {"username":"pr13-1a2b3c4d","textname":"signull exp=%d room=1"},
              {"username":"pr14-1a2b3c4d","textname":"signull exp=1 room=1","disabled":true},
              {"username":"pr15-1a2b3c4d","textname":"사람이 만든 계정"},
              {"username":"pr16-1a2b3c4d"}
            ]}}""".formatted(now-1,now,now+60));
        assertThat(DynsecCommands.expiredAutoAccounts(list,Instant.ofEpochSecond(now))).containsExactly("pr12-1a2b3c4d");
    }

    @Test void propertiesAreOffUntilSecretHostAndEnvExistAndNeverPrintSecret() {
        var off=props("", "k15b104.p.ssafy.io","dev");
        assertThat(off.configured()).isFalse();
        assertThat(props("test-only-secret","","dev").configured()).isFalse();
        assertThat(props("test-only-secret","k15b104.p.ssafy.io","").configured()).isFalse();
        var on=props("test-only-secret","k15b104.p.ssafy.io","dev");
        assertThat(on.configured()).isTrue();
        assertThat(on.toString()).doesNotContain("test-only-secret").contains("REDACTED");
        assertThatThrownBy(()->props("x","k15b104.p.ssafy.io","staging")).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(()->props("x","https://k15b104.p.ssafy.io","dev")).isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(()->new GatewayCredentialProperties("http://mosquitto:1883","signull-api","x","h",8883,true,"dev",Duration.ofSeconds(3),Duration.ofSeconds(60)))
                .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(()->new GatewayCredentialProperties("tcp://user:pw@mosquitto:1883","signull-api","x","h",8883,true,"dev",Duration.ofSeconds(3),Duration.ofSeconds(60)))
                .isInstanceOf(IllegalStateException.class);
    }

    static GatewayCredentialProperties props(String password,String host,String env) {
        return new GatewayCredentialProperties("tcp://mosquitto:1883","signull-api",password,host,8883,true,env,Duration.ofSeconds(3),Duration.ofSeconds(60));
    }
}
