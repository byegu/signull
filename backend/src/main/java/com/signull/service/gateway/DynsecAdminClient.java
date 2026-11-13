package com.signull.service.gateway;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import java.io.IOException;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;
import org.eclipse.paho.client.mqttv3.IMqttDeliveryToken;
import org.eclipse.paho.client.mqttv3.MqttCallback;
import org.eclipse.paho.client.mqttv3.MqttClient;
import org.eclipse.paho.client.mqttv3.MqttConnectOptions;
import org.eclipse.paho.client.mqttv3.MqttException;
import org.eclipse.paho.client.mqttv3.MqttMessage;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;
import org.springframework.stereotype.Component;

/**
 * mosquitto dynamic security 관리 요청을 MQTT로 보내고 응답을 받는 전송 계층입니다.
 * <p>요청마다 짧은 관리자 연결을 새로 열고 닫습니다(MQTT 3.1.1, clean session, 임의 client ID). 브로커는 $CONTROL 응답을
 * 요청을 보낸 클라이언트에게만 보내므로 그 연결에 오는 첫 응답이 이 요청의 응답입니다. 그래도 MQTT 3.1.1에는 상관 ID가 없어
 * 명령마다 dynsec {@code correlationData}를 붙여 대조하고, 한 서버 안에서는 관리 요청을 한 번에 하나만 보냅니다.
 * <p>각 단계(연결·구독·발행·응답 대기)는 {@link GatewayCredentialProperties#adminTimeout()}을 넘기면 실패합니다.
 * 명령에는 발급 비밀번호가 들어가므로 명령·응답 원문과 관리자 비밀번호를 로그·예외 메시지에 넣지 않습니다.
 */
@Component
class DynsecAdminClient {
    static final String REQUEST_TOPIC="$CONTROL/dynamic-security/v1";
    static final String RESPONSE_TOPIC="$CONTROL/dynamic-security/v1/response";
    private static final SecureRandom RANDOM=new SecureRandom();
    private final GatewayCredentialProperties properties;
    private final ObjectMapper mapper;
    private final ReentrantLock inFlight=new ReentrantLock(true);

    DynsecAdminClient(GatewayCredentialProperties properties,ObjectMapper mapper) { this.properties=properties; this.mapper=mapper; }

    /** 명령 묶음을 한 요청으로 보내고 같은 순서의 응답 항목을 돌려줍니다.
     * <p>dynsec는 한 요청의 명령을 순서대로 실행합니다. 개별 명령의 {@code error}는 호출자가 판단합니다.
     * @param commands 실행할 명령. 이 메서드가 {@code correlationData}를 덮어씁니다
     * @return 명령과 같은 순서·개수의 응답 항목
     * @throws DynsecUnavailableException 설정 없음·연결 실패·시간 초과·응답 형식 오류
     */
    List<JsonNode> execute(List<ObjectNode> commands) {
        if(!properties.configured())throw new DynsecUnavailableException("not configured");
        long timeoutMs=Math.max(1,properties.adminTimeout().toMillis());
        try {
            if(!inFlight.tryLock(timeoutMs,TimeUnit.MILLISECONDS))throw new DynsecUnavailableException("admin request busy");
        } catch(InterruptedException e) { Thread.currentThread().interrupt(); throw new DynsecUnavailableException("interrupted"); }
        try { return send(commands,timeoutMs); } finally { inFlight.unlock(); }
    }

    private List<JsonNode> send(List<ObjectNode> commands,long timeoutMs) {
        String prefix=HexFormat.of().formatHex(bytes(8));
        ArrayNode list=mapper.createArrayNode();
        for(int i=0;i<commands.size();i++)list.add(commands.get(i).deepCopy().put("correlationData",prefix+"-"+i));
        byte[] payload;
        try { payload=mapper.writeValueAsBytes(mapper.createObjectNode().set("commands",list)); }
        catch(IOException e) { throw new DynsecUnavailableException("request encoding failed"); }
        BlockingQueue<byte[]> responses=new LinkedBlockingQueue<>();
        MqttClient client=null;
        try {
            // MQTT 3.1.1 client ID 23자 제한 안: "signull-api-" + 11자
            client=new MqttClient(properties.adminUrl(),"signull-api-"+HexFormat.of().formatHex(bytes(6)).substring(0,11),new MemoryPersistence());
            client.setTimeToWait(timeoutMs);
            client.setCallback(new MqttCallback() {
                @Override public void connectionLost(Throwable cause) { }
                @Override public void messageArrived(String topic,MqttMessage message) { if(RESPONSE_TOPIC.equals(topic))responses.add(message.getPayload()); }
                @Override public void deliveryComplete(IMqttDeliveryToken token) { }
            });
            var options=new MqttConnectOptions();
            options.setMqttVersion(MqttConnectOptions.MQTT_VERSION_3_1_1);
            options.setCleanSession(true);
            options.setAutomaticReconnect(false);
            options.setConnectionTimeout((int)Math.max(1,(timeoutMs+999)/1000));
            options.setKeepAliveInterval(30);
            options.setUserName(properties.adminUsername());
            options.setPassword(properties.adminPassword().toCharArray());
            client.connect(options);
            var granted=client.subscribeWithResponse(RESPONSE_TOPIC,1).getGrantedQos();
            if(granted.length!=1||granted[0]>2)throw new DynsecUnavailableException("response subscription refused");
            client.publish(REQUEST_TOPIC,payload,1,false);
            byte[] body=responses.poll(timeoutMs,TimeUnit.MILLISECONDS);
            if(body==null)throw new DynsecUnavailableException("response timeout");
            return parse(body,prefix,commands.size());
        } catch(MqttException e) {
            throw new DynsecUnavailableException("broker error reason="+e.getReasonCode());
        } catch(InterruptedException e) {
            Thread.currentThread().interrupt(); throw new DynsecUnavailableException("interrupted");
        } finally {
            close(client);
        }
    }

    private List<JsonNode> parse(byte[] body,String prefix,int expected) {
        JsonNode root;
        try { root=mapper.readTree(body); } catch(IOException e) { throw new DynsecUnavailableException("response is not JSON"); }
        var items=root.path("responses");
        if(!items.isArray()||items.size()!=expected)throw new DynsecUnavailableException("unexpected response count");
        var out=new ArrayList<JsonNode>(expected);
        for(int i=0;i<expected;i++) {
            var item=items.get(i);
            if(!(prefix+"-"+i).equals(item.path("correlationData").asText(null)))throw new DynsecUnavailableException("response correlation mismatch");
            out.add(item);
        }
        return out;
    }

    private static void close(MqttClient client) {
        if(client==null)return;
        try { if(client.isConnected())client.disconnect(0); } catch(MqttException ignored) { /* 연결 정리 실패는 요청 결과와 무관합니다. */ }
        try { client.close(); } catch(MqttException ignored) { /* 위와 같습니다. */ }
    }

    private static byte[] bytes(int n) { var b=new byte[n]; RANDOM.nextBytes(b); return b; }

    /** 관리 요청 실패입니다. 메시지에는 원인 분류만 넣고 명령·비밀번호·응답 원문을 넣지 않습니다. */
    static final class DynsecUnavailableException extends RuntimeException {
        DynsecUnavailableException(String reason) { super(reason,null,false,false); }
    }
}
