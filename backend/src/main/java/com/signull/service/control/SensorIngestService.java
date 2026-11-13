package com.signull.service.control;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import com.signull.service.common.ApiProblem;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.*;
import java.time.format.DateTimeParseException;
import java.util.*;
import java.util.regex.Pattern;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 분석 서버가 MQTT로 받은 게이트웨이 {@code up} 묶음을 검증해 저장합니다(S15P31B104-23, 계약 docs/sensor-ingest-api.md).
 * <p>묶음 머리말(게이트웨이·부팅·순번·출처·원본 파일)이 틀리면 아무것도 저장하지 않고 거부 이유만 남깁니다.
 * 원소는 하나씩 검증해 통과한 것만 저장하고, 나머지는 원본 내용 없이 이유 코드만 남깁니다.
 * 측정 시각(센서 부팅 후 ms)·게이트웨이 수신 시각·서버 수신 시각을 따로 보존합니다.
 * <p>재전송은 {@code (gatewayId, gwBootId, seq)}로, 끊김 뒤 재발행 겹침은 {@code (gatewayId, recordFile, 줄 번호)}로 한 번만 받습니다.
 * 실장비({@code LIVE}) 묶음의 센서 {@code hb}는 {@code sensor_node.heartbeat_at}을 앞으로만 옮깁니다.
 */
@Service
class SensorIngestService {
    static final int MAX_ITEMS=2000;
    private static final Pattern GATEWAY=Pattern.compile("[A-Za-z0-9_-]{1,32}");
    private static final Pattern BOOT=Pattern.compile("[A-Za-z0-9_.:-]{1,32}");
    private static final Pattern FILE=Pattern.compile("[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}");
    private static final Pattern UID=Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}");
    private static final Pattern MSG_TYPE=Pattern.compile("[a-z][a-z0-9_]{0,19}");
    private static final Pattern TOKEN=Pattern.compile("[0-9a-f]{16}");
    private static final Pattern MAC=Pattern.compile("(?i)(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}|[0-9a-f]{12}");
    private static final Set<String> KINDS=Set.of("LIVE","REPLAY","SYNTHETIC");
    /** 게이트웨이 Recorder 는 session·node·dgram·marker·pin 외에도 host_cmd·udp_stats·health 등을 쓴다. 형식만 보고 받는다 */
    private static final Pattern SRC=Pattern.compile("[a-z][a-z0-9_]{0,19}");
    /** 기기 주소·이름·내용 원문을 담는 키. Iot/tools/aiglass/schema.py 의 FORBIDDEN_COLUMNS 와 같다 */
    private static final Set<String> FORBIDDEN=Set.of("mac","mac_address","macaddr","src_mac","dst_mac","bssid","bd_addr","bdaddr",
        "address","addr","payload","raw_payload","adv_data","raw","raw_bytes","data",
        "ssid","probe_ssid","local_name","device_name","name","ip","ip_address",
        "content","message","imei","phone","email","owner","person","person_name");
    private final JdbcClient jdbc;private final JdbcTemplate template;private final TransactionTemplate tx;
    private final Clock clock;private final ControlProperties properties;private final ObjectMapper json;
    SensorIngestService(JdbcClient jdbc,JdbcTemplate template,TransactionTemplate tx,Clock clock,ControlProperties properties,ObjectMapper json){
        this.jdbc=jdbc;this.template=template;this.tx=tx;this.clock=clock;this.properties=properties;this.json=json;
    }

    /**
     * 묶음 하나를 받습니다. 같은 키의 같은 내용은 처음 결과를 다시 돌려주고, 다른 내용이면 409입니다.
     * @param body 분석 서버가 보낸 묶음
     * @return 저장 결과(받은·겹친·거부 원소 수, 거부 원소의 줄 번호와 이유)
     */
    JsonNode ingest(JsonNode body){
        var now=clock.instant();
        Envelope envelope;
        try{envelope=envelope(body,now);}
        catch(Rejected r){
            var gateway=body!=null&&body.path("gatewayId").isTextual()&&GATEWAY.matcher(body.path("gatewayId").textValue()).matches()?body.path("gatewayId").textValue():null;
            reject(null,gateway,null,null,r.reason,null,now);
            throw new ApiProblem(HttpStatus.BAD_REQUEST,"INVALID_REQUEST","요청 내용을 확인해 주세요.",Map.of("reason",r.reason));
        }
        var hash=sha256(body);
        return tx.execute(s->store(envelope,hash,now));
    }

    private JsonNode store(Envelope e,String hash,Instant now){
        var existing=existing(e);
        if(existing!=null)return replay(existing,hash);
        var at=now.atOffset(ZoneOffset.UTC);
        long previous=jdbc.sql("SELECT COALESCE(MAX(seq),-1) FROM sensor_ingest_batch WHERE gateway_id=:g AND gw_boot_id=:b").param("g",e.gateway()).param("b",e.boot()).query(Long.class).single();
        long missing=Math.max(0,e.seq()-previous-1);
        // 원소 검증
        var uids=new HashSet<String>();
        for(var item:e.items())uid(item).ifPresent(uids::add);
        var nodes=nodes(uids);
        var accepted=new ArrayList<Item>();var rejected=new ArrayList<Rejection>();
        for(int i=0;i<e.items().size();i++){
            long line=e.recordFrom()+i;
            try{accepted.add(item(e.items().get(i),line,nodes,now));}
            catch(Rejected r){rejected.add(new Rejection(line,r.reason,r.uid));}
        }
        var id=jdbc.sql("""
                INSERT INTO sensor_ingest_batch(gateway_id,gw_boot_id,seq,data_kind,record_file,record_from,published_at,received_at,item_count,accepted_count,overlapped_count,rejected_count,missing_before,request_hash)
                VALUES(:g,:b,:seq,:kind,:file,:from,:published,:received,:items,:accepted,0,:rejected,:missing,:hash)
                ON CONFLICT (gateway_id,gw_boot_id,seq) DO NOTHING RETURNING batch_id""")
            .param("g",e.gateway()).param("b",e.boot()).param("seq",e.seq()).param("kind",e.kind()).param("file",e.file()).param("from",e.recordFrom())
            .param("published",e.published().atOffset(ZoneOffset.UTC)).param("received",at).param("items",e.items().size()).param("accepted",accepted.size()).param("rejected",rejected.size())
            .param("missing",missing).param("hash",hash).query(Long.class).optional();
        if(id.isEmpty()){
            // 같은 키가 동시에 들어와 먼저 저장된 쪽이 있다
            return replay(Objects.requireNonNull(existing(e)),hash);
        }
        long batch=id.get();
        if(!accepted.isEmpty())template.batchUpdate("""
                INSERT INTO sensor_ingest_message(batch_id,gateway_id,record_file,record_line,src,msg_type,sensor_node_id,node_uid,device_boot_id,device_ms,gateway_at,body)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,CAST(? AS jsonb)) ON CONFLICT (gateway_id,record_file,record_line) DO NOTHING""",
            accepted.stream().map(a->new Object[]{batch,e.gateway(),e.file(),a.line(),a.src(),a.type(),a.nodeId(),a.uid(),a.bootId(),a.deviceMs(),a.gatewayAt().atOffset(ZoneOffset.UTC),a.body()}).toList());
        // 배치 갱신 수는 드라이버에 따라 SUCCESS_NO_INFO 일 수 있어 실제로 들어간 줄을 센다
        int stored=jdbc.sql("SELECT count(*) FROM sensor_ingest_message WHERE batch_id=:id").param("id",batch).query(Integer.class).single();
        int overlapped=accepted.size()-stored;
        jdbc.sql("UPDATE sensor_ingest_batch SET accepted_count=:a,overlapped_count=:o WHERE batch_id=:id").param("a",stored).param("o",overlapped).param("id",batch).update();
        for(var r:rejected)reject(batch,e.gateway(),e.file(),r.line(),r.reason(),r.uid(),now);
        if(e.kind().equals("LIVE"))heartbeats(accepted);
        return result(batch,false,stored,overlapped,missing,rejected,now);
    }

    /** 실장비 hb 의 게이트웨이 수신 시각으로 센서 heartbeat 를 앞으로만 옮긴다 */
    private void heartbeats(List<Item> accepted){
        // 센서 id 순서로 갱신해 두 게이트웨이가 같은 센서들을 동시에 갱신해도 행 잠금 순서가 엇갈리지 않게 한다
        var latest=new TreeMap<Long,Instant>();
        for(var a:accepted)if(a.nodeId()!=null&&a.type().equals("hb"))latest.merge(a.nodeId(),a.gatewayAt(),(x,y)->x.isAfter(y)?x:y);
        latest.forEach((node,at)->jdbc.sql("UPDATE sensor_node SET heartbeat_at=:at WHERE sensor_node_id=:id AND (heartbeat_at IS NULL OR heartbeat_at<:at)")
            .param("at",at.atOffset(ZoneOffset.UTC)).param("id",node).update());
    }

    private Envelope envelope(JsonNode b,Instant now){
        if(b==null||!b.isObject())throw new Rejected("not_object");
        if(!b.path("schemaVersion").isIntegralNumber()||b.path("schemaVersion").asInt()!=1)throw new Rejected("unknown_version");
        var gateway=text(b,"gatewayId",GATEWAY,"bad_gateway");
        var boot=text(b,"gwBootId",BOOT,"bad_boot_id");
        var seq=b.path("seq");
        if(!seq.isIntegralNumber()||seq.asLong()<0||seq.asLong()>0xFFFF_FFFFL)throw new Rejected("bad_seq");
        var kind=b.path("dataKind");
        if(!kind.isTextual()||!KINDS.contains(kind.textValue()))throw new Rejected("bad_data_kind");
        var file=text(b,"recordFile",FILE,"bad_record_file");
        var from=b.path("recordFrom");
        if(!from.isIntegralNumber()||from.asLong()<0)throw new Rejected("bad_record_from");
        Instant published;
        try{published=OffsetDateTime.parse(b.path("publishedAt").textValue()).toInstant();}
        catch(DateTimeParseException|NullPointerException ex){throw new Rejected("bad_published_at");}
        if(published.isAfter(now.plus(properties.clockSkew())))throw new Rejected("future_published_at");
        var items=b.path("items");
        if(!items.isArray()||items.isEmpty())throw new Rejected("no_items");
        if(items.size()>MAX_ITEMS)throw new Rejected("too_many_items");
        var list=new ArrayList<JsonNode>(items.size());items.forEach(list::add);
        return new Envelope(gateway,boot,seq.asLong(),kind.textValue(),file,from.asLong(),published,list);
    }

    private Item item(JsonNode item,long line,Map<String,Long> nodes,Instant now){
        if(!item.isObject())throw new Rejected("not_object");
        var uid=uid(item).orElse(null);
        var privacy=privacy(item);
        if(privacy!=null)throw new Rejected(privacy,null);
        var src=item.path("src");
        if(!src.isTextual()||!SRC.matcher(src.textValue()).matches())throw new Rejected("bad_src",uid);
        var host=item.path("t_host_ms");
        if(!host.isIntegralNumber()||host.asLong()<0)throw new Rejected("bad_host_time",uid);
        var gatewayAt=Instant.ofEpochMilli(host.asLong());
        if(gatewayAt.isAfter(now.plus(properties.clockSkew())))throw new Rejected("future_host_time",uid);
        String type=src.textValue();Long deviceMs=null;
        if(type.equals("node")){
            var msg=item.path("msg");
            if(!msg.isObject()||!msg.path("type").isTextual()||!MSG_TYPE.matcher(msg.path("type").textValue()).matches())throw new Rejected("bad_message",uid);
            type=msg.path("type").textValue();
            var dev=msg.get("t_dev_ms");
            if(dev!=null&&!dev.isNull()){if(!dev.isIntegralNumber()||dev.asLong()<0)throw new Rejected("bad_device_time",uid);deviceMs=dev.asLong();}
            var token=msg.get("device_token");
            if(token!=null&&!token.isNull()&&(!token.isTextual()||!TOKEN.matcher(token.textValue()).matches()))throw new Rejected("bad_token",uid);
        }
        // 데이터그램 머리말은 항상, 그 밖의 원소는 observer_id 가 있을 때만 등록 센서여야 한다(hello 처럼 센서 ID 없는 줄도 있다)
        var raw=observer(item);
        if(src.textValue().equals("dgram")||raw!=null||item.has("observer_id")||item.path("msg").has("observer_id")){
            if(raw==null||!UID.matcher(raw).matches())throw new Rejected("bad_node",null);
            if(!nodes.containsKey(raw))throw new Rejected("unknown_node",raw);
        }
        var boot=item.has("boot_id")?item.path("boot_id"):item.path("msg").path("boot_id");
        // UDP 데이터그램 boot_id 는 u32 숫자, USB 줄은 문자열일 수 있다
        String bootId=boot.isIntegralNumber()?boot.asText():boot.isTextual()&&BOOT.matcher(boot.textValue()).matches()?boot.textValue():null;
        return new Item(line,src.textValue(),type,uid==null?null:nodes.get(uid),uid,bootId,deviceMs,gatewayAt,write(item));
    }

    /** 금지 키나 MAC 형태 값이 어디든 있으면 그 이유 */
    private static String privacy(JsonNode node){
        if(node.isObject()){
            for(var f:node.properties()){
                if(FORBIDDEN.contains(f.getKey().toLowerCase(Locale.ROOT)))return "forbidden_field";
                var inner=privacy(f.getValue());if(inner!=null)return inner;
            }
        }else if(node.isArray()){
            for(var v:node){var inner=privacy(v);if(inner!=null)return inner;}
        }else if(node.isTextual()&&MAC.matcher(node.textValue().strip()).matches())return "mac_like_value";
        return null;
    }

    private static String observer(JsonNode item){
        var direct=item.path("observer_id");if(direct.isTextual())return direct.textValue();
        var inner=item.path("msg").path("observer_id");return inner.isTextual()?inner.textValue():null;
    }
    private static Optional<String> uid(JsonNode item){
        var raw=item.isObject()?observer(item):null;
        return raw!=null&&UID.matcher(raw).matches()?Optional.of(raw):Optional.empty();
    }
    private Map<String,Long> nodes(Set<String> uids){
        if(uids.isEmpty())return Map.of();
        var out=new HashMap<String,Long>();
        jdbc.sql("SELECT sensor_node_id,node_uid FROM sensor_node WHERE node_uid IN (:uids)").param("uids",uids)
            .query((rs,n)->out.put(rs.getString("node_uid"),rs.getLong("sensor_node_id"))).list();
        return out;
    }

    private Stored existing(Envelope e){
        return jdbc.sql("SELECT batch_id,accepted_count,overlapped_count,missing_before,request_hash,received_at FROM sensor_ingest_batch WHERE gateway_id=:g AND gw_boot_id=:b AND seq=:s")
            .param("g",e.gateway()).param("b",e.boot()).param("s",e.seq())
            .query((rs,n)->new Stored(rs.getLong("batch_id"),rs.getInt("accepted_count"),rs.getInt("overlapped_count"),rs.getLong("missing_before"),rs.getString("request_hash"),rs.getObject("received_at",OffsetDateTime.class).toInstant()))
            .optional().orElse(null);
    }
    private JsonNode replay(Stored s,String hash){
        if(!s.hash().equals(hash))throw new ApiProblem(HttpStatus.CONFLICT,"SENSOR_BATCH_CONFLICT","같은 묶음 번호에 다른 내용을 보낼 수 없습니다.",Map.of());
        var rejected=jdbc.sql("SELECT record_line,reason,node_uid FROM sensor_ingest_rejection WHERE batch_id=:id ORDER BY record_line").param("id",s.id())
            .query((rs,n)->new Rejection(rs.getLong("record_line"),rs.getString("reason"),rs.getString("node_uid"))).list();
        return result(s.id(),true,s.accepted(),s.overlapped(),s.missing(),rejected,s.received());
    }
    private JsonNode result(long batch,boolean duplicate,int accepted,int overlapped,long missing,List<Rejection> rejected,Instant received){
        ObjectNode out=json.createObjectNode();
        out.put("batchId",String.valueOf(batch));out.put("duplicate",duplicate);out.put("accepted",accepted);out.put("overlapped",overlapped);out.put("missingBefore",missing);
        var list=out.putArray("rejected");
        for(var r:rejected){var o=list.addObject();o.put("line",r.line());o.put("reason",r.reason());}
        out.put("receivedAt",received.toString());
        return out;
    }
    private void reject(Long batch,String gateway,String file,Long line,String reason,String uid,Instant now){
        jdbc.sql("INSERT INTO sensor_ingest_rejection(batch_id,gateway_id,record_file,record_line,reason,node_uid,received_at) VALUES(:b,:g,:f,:l,:r,:u,:at)")
            .param("b",batch).param("g",gateway).param("f",file).param("l",line).param("r",reason).param("u",uid).param("at",now.atOffset(ZoneOffset.UTC)).update();
    }

    private static String text(JsonNode b,String field,Pattern pattern,String reason){
        var v=b.path(field);
        if(!v.isTextual()||!pattern.matcher(v.textValue()).matches())throw new Rejected(reason);
        return v.textValue();
    }
    private String write(JsonNode node){
        try{return json.writeValueAsString(node);}catch(JsonProcessingException e){throw new IllegalStateException(e);}
    }
    /** 재시도 때 키 순서가 달라져도 같은 내용이면 같은 값이 되게 객체 키를 정렬해 해시한다 */
    private String sha256(JsonNode body){
        try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(write(sorted(body)).getBytes(StandardCharsets.UTF_8)));}
        catch(NoSuchAlgorithmException e){throw new IllegalStateException(e);}
    }
    private JsonNode sorted(JsonNode node){
        if(node.isObject()){
            var keys=new TreeMap<String,JsonNode>();node.properties().forEach(f->keys.put(f.getKey(),f.getValue()));
            var out=json.createObjectNode();keys.forEach((k,v)->out.set(k,sorted(v)));
            return out;
        }
        if(node.isArray()){var out=json.createArrayNode();node.forEach(v->out.add(sorted(v)));return out;}
        return node;
    }

    private record Envelope(String gateway,String boot,long seq,String kind,String file,long recordFrom,Instant published,List<JsonNode> items){}
    private record Item(long line,String src,String type,Long nodeId,String uid,String bootId,Long deviceMs,Instant gatewayAt,String body){}
    private record Rejection(long line,String reason,String uid){}
    private record Stored(long id,int accepted,int overlapped,long missing,String hash,Instant received){}
    private static final class Rejected extends RuntimeException {
        final String reason;final String uid;
        Rejected(String reason){this(reason,null);}
        Rejected(String reason,String uid){super(reason,null,false,false);this.reason=reason;this.uid=uid;}
    }
}
