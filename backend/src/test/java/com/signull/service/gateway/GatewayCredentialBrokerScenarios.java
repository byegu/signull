package com.signull.service.gateway;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.signull.service.access.AccessPolicy;
import com.signull.service.access.Permission;
import com.signull.service.auth.AuthProperties;
import com.signull.service.auth.SignullPrincipal;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import org.eclipse.paho.client.mqttv3.*;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;
import org.junit.jupiter.api.Test;

/**
 * 실제 mosquitto(dynamic security + 비밀번호 파일 + acl_file)에서 발급·갱신·만료 정리를 확인하는 공통 시나리오입니다 (S15P31B104-207).
 * <p>브로커는 시험 전용 dynsec 파일(관리자 {@code signull-api}, 시험 전용 비밀번호)과 저장소의 {@code infra/mosquitto/acl.server},
 * 비밀번호 파일의 {@code sensor-bridge}(시험 전용 비밀번호)를 써야 합니다. 하위 클래스가 브로커 주소만 정합니다.
 */
abstract class GatewayCredentialBrokerScenarios {
    static final String ADMIN_PASSWORD="test-only-mqtt-admin-password";
    static final String BRIDGE_PASSWORD="test-only-bridge-password";
    static final SecureRandom RANDOM=new SecureRandom();

    abstract String brokerUrl();

    final AccessPolicy access=mock(AccessPolicy.class);
    final MutableClock clock=new MutableClock(Instant.parse("2026-11-13T03:00:00Z"));

    GatewayCredentialService service() {
        var p=new GatewayCredentialProperties(brokerUrl(),"signull-api",ADMIN_PASSWORD,"localhost",8883,false,"local",Duration.ofSeconds(5),Duration.ofSeconds(60));
        var auth=new AuthProperties(new AuthProperties.Jwt(null,"signull-service-api","signull-web",Duration.ofMinutes(15)),new AuthProperties.Login(20,Duration.ofMinutes(1)));
        return new GatewayCredentialService(access,new DynsecAdminClient(p,new ObjectMapper()),p,auth,clock);
    }

    SignullPrincipal proctor(long id) {
        var p=new SignullPrincipal(SignullPrincipal.Type.OPERATOR,id,1,1L,SignullPrincipal.Role.PROCTOR,"감독관");
        when(access.requireCapability(p,Permission.ROOM_READ)).thenReturn(p);
        return p;
    }

    @Test void issuedAccountPublishesOnlyToItsOwnGatewayTopics() throws Exception {
        var c=service().issue(proctor(12),7,deviceKey());
        assertThat(c.gatewayId()).matches("pr12-[0-9a-f]{8}");
        var received=new LinkedBlockingQueue<String>();
        var bridge=connect("sensor-bridge",BRIDGE_PASSWORD);
        try {
            bridge.setCallback(collect(received));
            bridge.subscribe(new String[]{"signull/+/v1/gw/+/up","signull/+/v1/gw/+/status"},new int[]{1,1});
            var gw=connect(c.username(),c.password());
            try {
                gw.publish("signull/local/v1/gw/pr999-deadbeef/up","other".getBytes(StandardCharsets.UTF_8),1,false);
                gw.publish("signull/local/v1/gw/"+c.gatewayId()+"/up","mine".getBytes(StandardCharsets.UTF_8),1,false);
                gw.publish("signull/local/v1/gw/"+c.gatewayId()+"/status","online".getBytes(StandardCharsets.UTF_8),1,false);
            } finally { close(gw); }
            var got=new ArrayList<String>();
            for(int i=0;i<2;i++)got.add(received.poll(5,TimeUnit.SECONDS));
            assertThat(got).containsExactly("signull/local/v1/gw/"+c.gatewayId()+"/up=mine","signull/local/v1/gw/"+c.gatewayId()+"/status=online");
            assertThat(received.poll(500,TimeUnit.MILLISECONDS)).as("남의 게이트웨이 토픽 발행은 브로커가 버린다").isNull();
        } finally { close(bridge); }
    }

    @Test void reissueChangesPasswordAndDropsOldConnection() throws Exception {
        var s=service();var who=proctor(13);String key=deviceKey();
        var first=s.issue(who,7,key);
        var old=connect(first.username(),first.password());
        try {
            var second=s.issue(who,7,key);
            assertThat(second.gatewayId()).isEqualTo(first.gatewayId());
            assertThat(second.password()).isNotEqualTo(first.password());
            waitUntil(()->!old.isConnected());
            assertThat(refusal(first.username(),first.password())).isIn(4,5);
            close(connect(second.username(),second.password()));
        } finally { close(old); }
    }

    @Test void sweeperDisablesExpiredAutoAccountsOnlyAndReissueEnablesAgain() throws Exception {
        var s=service();var who=proctor(14);String key=deviceKey();
        var c=s.issue(who,7,key);
        // 이름 규칙 밖 계정은 textname 이 만료 형식이어도 건드리지 않는다
        String manual="lab-gw-"+HexFormat.of().formatHex(bytes(3));
        var admin=new DynsecAdminClient(new GatewayCredentialProperties(brokerUrl(),"signull-api",ADMIN_PASSWORD,"localhost",8883,false,"local",Duration.ofSeconds(5),Duration.ofSeconds(60)),new ObjectMapper());
        assertThat(DynsecCommands.error(admin.execute(List.of(DynsecCommands.createClient(manual,"test-only-manual-password","signull exp=1 room=7"))).get(0))).isNull();
        var live=connect(c.username(),c.password());
        try {
            clock.now=c.expiresAt().plusSeconds(1);
            assertThat(s.sweepExpired()).isGreaterThanOrEqualTo(1);
            waitUntil(()->!live.isConnected());
            assertThat(refusal(c.username(),c.password())).isIn(4,5);
            var clients=admin.execute(List.of(DynsecCommands.listClients())).get(0).path("data").path("clients");
            Map<String,Boolean> disabled=new HashMap<>();
            clients.forEach(n->disabled.put(n.path("username").asText(),n.path("disabled").asBoolean(false)));
            assertThat(disabled).containsEntry(c.username(),true).containsEntry(manual,false).containsEntry("signull-api",false);
            close(connect(manual,"test-only-manual-password"));
            assertThat(s.sweepExpired()).as("이미 끈 계정은 다시 고르지 않는다").isZero();

            var again=s.issue(who,7,key);
            close(connect(again.username(),again.password()));
        } finally { close(live); }
    }

    MqttClient connect(String user,String password) throws MqttException {
        var client=new MqttClient(brokerUrl(),"t-"+HexFormat.of().formatHex(bytes(8)),new MemoryPersistence());
        var o=new MqttConnectOptions();o.setMqttVersion(MqttConnectOptions.MQTT_VERSION_3_1_1);o.setCleanSession(true);o.setConnectionTimeout(5);
        o.setUserName(user);o.setPassword(password.toCharArray());
        client.setTimeToWait(5000);
        try { client.connect(o); } catch(MqttException e) { client.close(); throw e; }
        return client;
    }
    int refusal(String user,String password) {
        try { close(connect(user,password)); return 0; } catch(MqttException e) { return e.getReasonCode(); }
    }
    static void close(MqttClient c) {
        if(c==null)return;
        try { if(c.isConnected())c.disconnect(0); } catch(MqttException ignored) { }
        try { c.close(); } catch(MqttException ignored) { }
    }
    static MqttCallback collect(BlockingQueue<String> out) {
        return new MqttCallback() {
            @Override public void connectionLost(Throwable cause) { }
            @Override public void messageArrived(String topic,MqttMessage m) { out.add(topic+"="+new String(m.getPayload(),StandardCharsets.UTF_8)); }
            @Override public void deliveryComplete(IMqttDeliveryToken token) { }
        };
    }
    static void waitUntil(java.util.function.BooleanSupplier condition) throws InterruptedException {
        for(int i=0;i<50&&!condition.getAsBoolean();i++)Thread.sleep(100);
        assertThat(condition.getAsBoolean()).isTrue();
    }
    static String deviceKey() { return HexFormat.of().formatHex(bytes(8)); }
    static byte[] bytes(int n) { var b=new byte[n];RANDOM.nextBytes(b);return b; }

    static final class MutableClock extends Clock {
        volatile Instant now;
        MutableClock(Instant now) { this.now=now; }
        @Override public ZoneId getZone() { return ZoneOffset.UTC; }
        @Override public Clock withZone(ZoneId zone) { return this; }
        @Override public Instant instant() { return now; }
    }
}
