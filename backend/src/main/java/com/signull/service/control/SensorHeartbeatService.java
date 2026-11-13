package com.signull.service.control;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.common.ApiProblem;
import java.time.*;
import java.time.format.DateTimeParseException;
import java.util.*;
import java.util.regex.Pattern;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 현장 노트북(수집기)이 모은 센서 연결 상태를 {@code sensor_node}에 반영합니다.
 * <p>MQTT 수집(S15P31B104-23·108)이 준비되기 전의 HTTP 중계 경로입니다. 노트북이 이미 판정한 상태를 그대로 저장하며
 * 서버는 지연·오프라인 임계값을 새로 계산하지 않습니다. {@code last_seen_at}은 노트북이 살아 있다고 보고한 노드에 대해
 * 서버가 보고를 받은 시각이고, {@code observed_at}은 노트북이 마지막으로 그 노드의 데이터를 받은 시각입니다.
 * <p>전용 키 경로({@link InternalSensorController})는 모든 등록 노드를, 감독관 경로({@link RoomSensorHeartbeatController})는
 * 접근 가능한 한 고사실의 노드만 갱신합니다.
 * <p>노드 UID는 기기 원문 주소가 아닌 장치 ID(예: {@code OBS-B01})만 받습니다. 등록되지 않은 UID는 새로 만들지 않고 응답에만 알립니다.
 */
@Service
class SensorHeartbeatService {
    static final int MAX_NODES=100;
    private static final Pattern UID=Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}");
    private static final Set<String> STATUSES=Set.of("ONLINE","DELAYED","OFFLINE");
    private final JdbcClient jdbc;private final Clock clock;private final ControlProperties properties;private final ObjectMapper json;
    SensorHeartbeatService(JdbcClient jdbc,Clock clock,ControlProperties properties,ObjectMapper json){this.jdbc=jdbc;this.clock=clock;this.properties=properties;this.json=json;}

    /**
     * 보고 한 건을 검증한 뒤 등록된 노드만 갱신합니다. 형식 오류가 하나라도 있으면 아무것도 저장하지 않습니다.
     * @param body {@code schemaVersion=1, reportedAt, nodes[{nodeUid,status,lastReceivedAt}]}
     * @return 갱신한 UID와 등록되지 않은 UID
     */
    @Transactional
    JsonNode report(JsonNode body) {
        return report(body,null);
    }

    /**
     * 감독관 로그인으로 들어온 보고를 한 고사실 범위에서만 반영합니다. 호출 전에 고사실 접근 권한을 검사해야 합니다.
     * <p>다른 고사실·기관의 같은 UID는 갱신하지 않고 {@code unknown}으로 돌려줍니다.
     * @param body 전용 키 경로와 같은 보고 형식
     * @param organizationId 고사실 소유 기관
     * @param roomId 감독관이 접근할 수 있는 고사실
     * @return 갱신한 UID와 이 고사실에 없는 UID
     */
    @Transactional
    JsonNode reportForRoom(JsonNode body,long organizationId,long roomId) {
        return report(body,new Room(organizationId,roomId));
    }

    private JsonNode report(JsonNode body,Room room) {
        if(body==null||!body.isObject()||body.path("schemaVersion").asInt(-1)!=1||!body.path("schemaVersion").isIntegralNumber())throw ApiProblem.invalid();
        var now=clock.instant();var skew=properties.clockSkew();
        instant(body.get("reportedAt"),now,skew,false);
        var nodes=body.get("nodes");
        if(nodes==null||!nodes.isArray()||nodes.isEmpty()||nodes.size()>MAX_NODES)throw ApiProblem.invalid();
        var parsed=new LinkedHashMap<String,Node>();
        for(var n:nodes){
            if(!n.isObject())throw ApiProblem.invalid();
            var uid=n.path("nodeUid");var status=n.path("status");
            if(!uid.isTextual()||!UID.matcher(uid.textValue()).matches()||!status.isTextual()||!STATUSES.contains(status.textValue()))throw ApiProblem.invalid();
            var last=instant(n.get("lastReceivedAt"),now,skew,true);
            if(parsed.put(uid.textValue(),new Node(status.textValue(),last))!=null)throw ApiProblem.invalid();
        }
        var at=now.atOffset(ZoneOffset.UTC);var updated=json.createArrayNode();var unknown=json.createArrayNode();
        for(var e:parsed.entrySet()){
            var node=e.getValue();boolean alive=!node.status().equals("OFFLINE");
            var update=jdbc.sql("""
                    UPDATE sensor_node SET status=:status,
                      observed_at=COALESCE(:observed,observed_at),
                      last_seen_at=CASE WHEN :alive THEN :now ELSE last_seen_at END
                    WHERE node_uid=:uid"""+(room==null?"":" AND organization_id=:org AND exam_room_id=:room"));
            if(room!=null)update=update.param("org",room.organizationId()).param("room",room.roomId());
            int n=update.param("status",node.status()).param("observed",node.lastReceived()==null?null:node.lastReceived().atOffset(ZoneOffset.UTC))
                .param("alive",alive).param("now",at).param("uid",e.getKey()).update();
            (n>0?updated:unknown).add(e.getKey());
        }
        ObjectNode out=json.createObjectNode();out.set("updated",updated);out.set("unknown",unknown);out.put("receivedAt",now.toString());
        return out;
    }

    private static Instant instant(JsonNode v,Instant now,Duration skew,boolean nullable){
        if(v==null||v.isNull()){if(nullable)return null;throw ApiProblem.invalid();}
        if(!v.isTextual())throw ApiProblem.invalid();
        try{var t=OffsetDateTime.parse(v.textValue()).toInstant();if(t.isAfter(now.plus(skew)))throw ApiProblem.invalid();return t;}
        catch(DateTimeParseException e){throw ApiProblem.invalid();}
    }
    private record Node(String status,Instant lastReceived){}
    private record Room(long organizationId,long roomId){}
}
