package com.signull.service.control;

import static org.assertj.core.api.Assertions.*;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.*;
import org.springframework.boot.test.web.client.TestRestTemplate;
import org.springframework.context.annotation.*;
import org.springframework.http.*;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

/** 분석 서버가 넘긴 게이트웨이 MQTT 묶음의 검증·저장(S15P31B104-23)을 실제 PostgreSQL에서 확인합니다. */
@Tag("integration") @Testcontainers @DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.service-token=test-only-analysis-service-key-32-bytes-minimum",
    "control.dispatch-enabled=false"})
@Import(SensorIngestIntegrationTest.TimeConfig.class)
class SensorIngestIntegrationTest {
    static final String SERVICE="test-only-analysis-service-key-32-bytes-minimum";
    static final Instant NOW=Instant.parse("2026-11-12T03:00:00Z");
    static final long HOST=NOW.minusSeconds(2).toEpochMilli();
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r){r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @TestConfiguration static class TimeConfig {@Bean @Primary Clock testClock(){return Clock.fixed(NOW,ZoneOffset.UTC);}}
    @Autowired TestRestTemplate http; @Autowired JdbcTemplate db;

    @BeforeEach void fixtures(){
        db.execute("TRUNCATE sensor_ingest_rejection,sensor_ingest_message,sensor_ingest_batch RESTART IDENTITY CASCADE");
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'기관','one','unused')");
        db.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES(1,1,'방','{}'::jsonb)");
        for(int i=1;i<=2;i++)db.update("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES(1,1,?,?,'{}'::jsonb,'{}'::jsonb,'UNKNOWN')","OBS-B0"+i,"S"+i);
    }

    @Test void storesValidItemsWithSeparateTimesAndRecordsRejectionReasonsWithoutContent(){
        var res=put(SERVICE,batch(0,"LIVE",100,List.of(
            obs("OBS-B01",512340,HOST),
            hb("OBS-B01",515000,HOST+5),
            dgram("OBS-B02",HOST+6),
            Map.of("t_host_ms",HOST+7,"src","node","port","usb","msg",Map.of("type","hello","fw","0.4.0")),
            obs("OBS-B09",1,HOST+8),
            Map.of("t_host_ms",HOST+9,"src","node","msg",Map.of("type","obs","observer_id","OBS-B01","t_dev_ms",2,"mac","aa:bb:cc:dd:ee:ff")),
            Map.of("t_host_ms",HOST+10,"src","node","msg",Map.of("type","obs","observer_id","OBS-B01","t_dev_ms",3,"device_token","AA:BB:CC:DD:EE:FF")),
            Map.of("t_host_ms",HOST+11,"src","node","msg",Map.of("type","obs","observer_id","OBS-B01","t_dev_ms",-1)),
            Map.of("t_host_ms",HOST+12,"src","Bad Src!"),
            Map.of("t_host_ms",HOST+13,"src","node","msg",Map.of("type","obs","observer_id","OBS-B01","device_token","not-a-token")),
            // 계약 표 밖의 게이트웨이 기록 줄도 형식이 맞으면 받는다
            Map.of("t_host_ms",HOST+14,"src","host_cmd","cmd","SYNC","port","udp:17777"))));
        assertThat(res.getStatusCode().value()).isEqualTo(200);
        assertThat(res.getHeaders().getCacheControl()).contains("no-store");
        var data=res.getBody().path("data");
        assertThat(data.path("duplicate").asBoolean()).isFalse();
        assertThat(data.path("accepted").asInt()).isEqualTo(5);
        assertThat(data.path("overlapped").asInt()).isZero();
        var reasons=new LinkedHashMap<Long,String>();data.path("rejected").forEach(r->reasons.put(r.path("line").asLong(),r.path("reason").asText()));
        assertThat(reasons).containsExactly(Map.entry(104L,"unknown_node"),Map.entry(105L,"forbidden_field"),Map.entry(106L,"mac_like_value"),
            Map.entry(107L,"bad_device_time"),Map.entry(108L,"bad_src"),Map.entry(109L,"bad_token"));

        // 측정(센서 부팅 후 ms)·게이트웨이 수신·서버 수신 시각을 따로 남긴다
        var obs=db.queryForMap("SELECT m.record_line,m.msg_type,m.node_uid,m.sensor_node_id,m.device_ms,m.gateway_at,b.received_at,b.published_at FROM sensor_ingest_message m JOIN sensor_ingest_batch b USING(batch_id) WHERE m.record_line=100");
        assertThat(obs).containsEntry("msg_type","obs").containsEntry("node_uid","OBS-B01").containsEntry("device_ms",512340L);
        assertThat(obs.get("sensor_node_id")).isNotNull();
        assertThat(instant(obs.get("gateway_at"))).isEqualTo(Instant.ofEpochMilli(HOST));
        assertThat(instant(obs.get("received_at"))).isEqualTo(NOW);
        assertThat(db.queryForObject("SELECT body->'msg'->>'device_token' FROM sensor_ingest_message WHERE record_line=100",String.class)).isEqualTo("aaaaaaaaaaaaaaaa");
        // 센서 ID 없는 hello 줄은 센서 없이 저장한다
        // UDP 데이터그램의 숫자 boot_id 도 센서 부팅 ID 로 남긴다
        assertThat(db.queryForObject("SELECT device_boot_id FROM sensor_ingest_message WHERE record_line=102",String.class)).isEqualTo("3405691582");
        assertThat(db.queryForObject("SELECT msg_type FROM sensor_ingest_message WHERE record_line=110",String.class)).isEqualTo("host_cmd");
        assertThat(db.queryForObject("SELECT record_file FROM sensor_ingest_rejection WHERE record_line=104",String.class)).isEqualTo("20261112T025900Z.jsonl");
        assertThat(db.queryForMap("SELECT msg_type,node_uid FROM sensor_ingest_message WHERE record_line=103")).containsEntry("msg_type","hello").containsEntry("node_uid",null);

        // 거부 원소는 이유만 남기고 내용은 어디에도 저장하지 않는다
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_ingest_rejection WHERE batch_id IS NOT NULL",Integer.class)).isEqualTo(6);
        assertThat(db.queryForObject("SELECT node_uid FROM sensor_ingest_rejection WHERE record_line=104",String.class)).isEqualTo("OBS-B09");
        assertThat(db.queryForObject("SELECT node_uid FROM sensor_ingest_rejection WHERE record_line=105",String.class)).isNull();
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_ingest_message WHERE body::text ILIKE '%aa:bb%'",Integer.class)).isZero();
        assertThat(db.queryForMap("SELECT item_count,accepted_count,overlapped_count,rejected_count,missing_before FROM sensor_ingest_batch"))
            .containsEntry("item_count",11).containsEntry("accepted_count",5).containsEntry("overlapped_count",0).containsEntry("rejected_count",6).containsEntry("missing_before",0L);

        // 실장비 hb 는 센서 heartbeat 를 앞으로만 옮긴다
        assertThat(instant(db.queryForObject("SELECT heartbeat_at FROM sensor_node WHERE node_uid='OBS-B01'",Object.class))).isEqualTo(Instant.ofEpochMilli(HOST+5));
        put(SERVICE,batch(1,"LIVE",200,List.of(hb("OBS-B01",1,HOST-60_000))));
        assertThat(instant(db.queryForObject("SELECT heartbeat_at FROM sensor_node WHERE node_uid='OBS-B01'",Object.class))).isEqualTo(Instant.ofEpochMilli(HOST+5));
        assertThat(db.queryForObject("SELECT heartbeat_at FROM sensor_node WHERE node_uid='OBS-B02'",Object.class)).isNull();
    }

    @Test void retransmissionReturnsFirstResultAndDifferentContentConflicts(){
        var body=batch(7,"LIVE",0,List.of(obs("OBS-B01",1,HOST),obs("OBS-B09",2,HOST)));
        var first=put(SERVICE,body).getBody().path("data");
        var again=put(SERVICE,body);
        assertThat(again.getStatusCode().value()).isEqualTo(200);
        var data=again.getBody().path("data");
        assertThat(data.path("duplicate").asBoolean()).isTrue();
        assertThat(data.path("batchId").asText()).isEqualTo(first.path("batchId").asText());
        assertThat(data.path("accepted").asInt()).isEqualTo(1);
        assertThat(data.path("rejected").get(0).path("reason").asText()).isEqualTo("unknown_node");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_ingest_message",Integer.class)).isEqualTo(1);
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_ingest_rejection",Integer.class)).isEqualTo(1);

        var conflict=put(SERVICE,batch(7,"LIVE",0,List.of(obs("OBS-B01",9,HOST))));
        assertThat(conflict.getStatusCode().value()).isEqualTo(409);
        assertThat(conflict.getBody().path("error").path("code").asText()).isEqualTo("SENSOR_BATCH_CONFLICT");
    }

    @Test void republishedLinesAreStoredOnceAndSequenceGapsAreCounted(){
        put(SERVICE,batch(0,"LIVE",0,List.of(obs("OBS-B01",1,HOST),obs("OBS-B01",2,HOST+1))));
        // 끊긴 뒤 줄 1부터 다시 보냈고, 그 사이 seq 1·2 묶음은 오지 않았다
        var data=put(SERVICE,batch(3,"LIVE",1,List.of(obs("OBS-B01",2,HOST+1),obs("OBS-B01",3,HOST+2)))).getBody().path("data");
        assertThat(data.path("accepted").asInt()).isEqualTo(1);
        assertThat(data.path("overlapped").asInt()).isEqualTo(1);
        assertThat(data.path("missingBefore").asLong()).isEqualTo(2);
        assertThat(db.queryForList("SELECT record_line FROM sensor_ingest_message ORDER BY record_line",Long.class)).containsExactly(0L,1L,2L);
    }

    @Test void replayAndSyntheticBatchesAreStoredButDoNotMarkSensorsAlive(){
        var data=put(SERVICE,batch(0,"REPLAY",0,List.of(hb("OBS-B01",1,HOST)))).getBody().path("data");
        assertThat(data.path("accepted").asInt()).isEqualTo(1);
        put(SERVICE,batch(0,"SYNTHETIC",0,List.of(hb("OBS-B02",1,HOST))),"GW-SIM");
        assertThat(db.queryForObject("SELECT data_kind FROM sensor_ingest_batch WHERE gateway_id='OBS-GW-1'",String.class)).isEqualTo("REPLAY");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_node WHERE heartbeat_at IS NOT NULL",Integer.class)).isZero();
    }

    @Test void invalidEnvelopeStoresNothingButTheReason(){
        var bad=new LinkedHashMap<>(batch(0,"LIVE",0,List.of(obs("OBS-B01",1,HOST))));
        bad.put("dataKind","REAL_MODIFIED");
        var res=put(SERVICE,bad);
        assertThat(res.getStatusCode().value()).isEqualTo(400);
        assertThat(res.getBody().path("error").path("code").asText()).isEqualTo("INVALID_REQUEST");
        assertThat(res.getBody().path("error").path("details").path("reason").asText()).isEqualTo("bad_data_kind");
        bad.put("dataKind","LIVE");bad.put("publishedAt",NOW.plusSeconds(60).toString());
        assertThat(put(SERVICE,bad).getBody().path("error").path("details").path("reason").asText()).isEqualTo("future_published_at");
        bad.put("publishedAt",NOW.toString());bad.put("recordFile","../etc/passwd");
        assertThat(put(SERVICE,bad).getBody().path("error").path("details").path("reason").asText()).isEqualTo("bad_record_file");
        bad.put("recordFile","a.jsonl");bad.put("schemaVersion",2);
        assertThat(put(SERVICE,bad).getBody().path("error").path("details").path("reason").asText()).isEqualTo("unknown_version");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_ingest_batch",Integer.class)).isZero();
        assertThat(db.queryForList("SELECT reason FROM sensor_ingest_rejection WHERE batch_id IS NULL ORDER BY rejection_id",String.class))
            .containsExactly("bad_data_kind","future_published_at","bad_record_file","unknown_version");
        assertThat(db.queryForObject("SELECT DISTINCT gateway_id FROM sensor_ingest_rejection",String.class)).isEqualTo("OBS-GW-1");
    }

    @Test void requiresServiceKey(){
        var body=batch(0,"LIVE",0,List.of(obs("OBS-B01",1,HOST)));
        assertThat(put(null,body).getStatusCode().value()).isEqualTo(401);
        assertThat(put("wrong-key-wrong-key-wrong-key-wrong-key",body).getStatusCode().value()).isEqualTo(401);
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_ingest_batch",Integer.class)).isZero();
    }

    private static Map<String,Object> batch(long seq,String kind,long from,List<Map<String,Object>> items){
        var b=new LinkedHashMap<String,Object>();
        b.put("schemaVersion",1);b.put("gatewayId","OBS-GW-1");b.put("gwBootId","20261112T025900Z");b.put("seq",seq);b.put("dataKind",kind);
        b.put("recordFile","20261112T025900Z.jsonl");b.put("recordFrom",from);b.put("publishedAt",NOW.minusSeconds(1).toString());b.put("items",items);
        return b;
    }
    private static Map<String,Object> obs(String uid,long dev,long host){
        return Map.of("t_host_ms",host,"src","node","port","udp:17777","boot_id","3f2a","msg",
            Map.of("type","obs","observer_id",uid,"t_dev_ms",dev,"modality","ble","device_token","aaaaaaaaaaaaaaaa","rssi_dbm",-61,"channel",37));
    }
    private static Map<String,Object> hb(String uid,long dev,long host){
        return Map.of("t_host_ms",host,"src","node","port","udp:17777","boot_id","3f2a","msg",Map.of("type","hb","observer_id",uid,"t_dev_ms",dev,"started",true));
    }
    private static Map<String,Object> dgram(String uid,long host){
        return Map.of("t_host_ms",host,"src","dgram","port","udp:17777","observer_id",uid,"boot_id",3405691582L,"seq",118,"n_msgs",2,"wire_len",41,"raw_len",41,"bad_lines",0);
    }
    private ResponseEntity<JsonNode> put(String key,Map<String,Object> body){return put(key,body,null);}
    private ResponseEntity<JsonNode> put(String key,Map<String,Object> body,String gateway){
        var b=new LinkedHashMap<>(body);if(gateway!=null)b.put("gatewayId",gateway);
        var headers=new HttpHeaders();if(key!=null)headers.setBearerAuth(key);headers.setContentType(MediaType.APPLICATION_JSON);
        return http.exchange(InternalSensorController.BATCHES,HttpMethod.PUT,new HttpEntity<>(b,headers),JsonNode.class);
    }
    private static Instant instant(Object v){
        return v instanceof java.sql.Timestamp t?t.toInstant():v instanceof OffsetDateTime o?o.toInstant():Instant.parse(v.toString());
    }
}
