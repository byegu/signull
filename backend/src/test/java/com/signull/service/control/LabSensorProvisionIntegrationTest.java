package com.signull.service.control;

import static org.assertj.core.api.Assertions.*;

import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import javax.sql.DataSource;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

/**
 * 실험실 센서 장부 정리 SQL({@code infra/provision-lab-sensors.sql})을 실제 PostgreSQL에서 실행해 봅니다 (S15P31B104-197).
 * <p>개발 서버에서 psql 로 수동 실행하는 파일이라, psql 전용 줄({@code \set})과 변수({@code :'room'})만 바꿔 JDBC 로 실행합니다.
 */
@Tag("integration") @Testcontainers @DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.NONE,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=","control.dispatch-enabled=false"})
class LabSensorProvisionIntegrationTest {
    static final String ROOM="수능 제2고사실";
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r){r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @Autowired JdbcTemplate db; @Autowired DataSource dataSource;

    @BeforeEach void fixtures(){
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'수능 기관','exam','x'),(2,'테스트 기관','signull-proctor-test','x')");
        db.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES(10,1,'"+ROOM+"','{}'),(20,2,'연동 테스트 A실','{}')");
        // 예전 provision 결과: 다른 기관 고사실에 S1~S4, 지정 고사실에는 장부 밖 S3 와 와이파이 센서
        for(int k=1;k<=4;k++) node("OBS-B0"+k,2,20L,"S"+k,"{\"x\":1,\"y\":1,\"enabled\":true}");
        node("DEV-OLD-3",1,10L,"S3","{\"x\":2,\"y\":2,\"enabled\":true}");
        node("OBS-W03",1,10L,"S3","{\"x\":3,\"y\":3,\"enabled\":true}");
        node("OBS-B05",2,20L,"S5","{\"x\":5,\"y\":5,\"enabled\":true}");   // 받침 S1~S4 밖 장부 보드
        node("OBS-W05",2,20L,"W5","{\"enabled\":false}");
        db.update("INSERT INTO sensor_fault(sensor_node_id,fault_type,started_at,detail_json) SELECT sensor_node_id,'OFFLINE',now(),'{}'::jsonb FROM sensor_node WHERE node_uid='DEV-OLD-3'");
    }

    @Test void matchesLedgerInTargetRoomAndIsRepeatable() throws Exception {
        run(ROOM);
        assertLedger();
        assertThat(db.queryForObject("SELECT placement_json->>'reason' FROM sensor_node WHERE node_uid='OBS-B03'",String.class)).isEqualTo("실물 설치 위치 미입력");
        // 장부 밖 센서는 지우지 않고 고사실에서만 뺀다(장애 이력 보존)
        assertThat(db.queryForMap("SELECT exam_room_id,label FROM sensor_node WHERE node_uid='DEV-OLD-3'")).containsEntry("exam_room_id",null).containsEntry("label","S3");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_fault",Integer.class)).isEqualTo(1);
        // 받침 밖 장부 보드는 같은 규칙 라벨로 기관 재고
        assertThat(db.queryForList("SELECT node_uid||' '||label||' '||organization_id||' '||coalesce(exam_room_id::text,'-') FROM sensor_node WHERE node_uid IN ('OBS-B05','OBS-W05') ORDER BY node_uid",String.class))
            .containsExactly("OBS-B05 S5-B 1 -","OBS-W05 S5-W 1 -");

        // 같은 고사실에서 저장한 설치 위치는 다시 실행해도 유지
        db.update("UPDATE sensor_node SET placement_json='{\"x\":4,\"y\":4,\"z\":1.2,\"enabled\":true}' WHERE node_uid='OBS-B01'");
        run(ROOM);
        assertLedger();
        assertThat(db.queryForObject("SELECT placement_json->>'x' FROM sensor_node WHERE node_uid='OBS-B01'",String.class)).isEqualTo("4");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_node",Integer.class)).isEqualTo(11);
    }

    @Test void stopsWithoutChangesForFrozenRoomOrUnknownRoom() throws Exception {
        db.execute("INSERT INTO exam(exam_id,organization_id,name,exam_date,status) VALUES(1,1,'시험',CURRENT_DATE,'PREPARING')");
        db.execute("INSERT INTO exam_period(period_id,exam_id,period_no,name,scheduled_start,scheduled_end,status) VALUES(1,1,1,'1교시',now(),now()+interval '1 hour','PREPARING')");
        db.execute("INSERT INTO exam_room_session(session_id,period_id,exam_room_id,state,data_kind) VALUES(1,1,10,'READY','SYNTHETIC')");
        var before=db.queryForList("SELECT node_uid,exam_room_id,label FROM sensor_node ORDER BY node_uid");
        assertThatThrownBy(()->run(ROOM)).hasMessageContaining("확정 구성");
        assertThatThrownBy(()->run("없는 고사실")).hasMessageContaining("정확히 하나");
        assertThat(db.queryForList("SELECT node_uid,exam_room_id,label FROM sensor_node ORDER BY node_uid")).isEqualTo(before);
    }

    private void assertLedger(){
        var rows=db.queryForList("SELECT node_uid,organization_id,exam_room_id,label FROM sensor_node WHERE node_uid ~ '^OBS-[BW]0[1-4]$' ORDER BY node_uid");
        var expected=new ArrayList<Map<String,Object>>();
        for(int k=1;k<=4;k++) expected.add(Map.of("node_uid","OBS-B0"+k,"organization_id",1L,"exam_room_id",10L,"label","S"+k+"-B"));
        for(int k=1;k<=4;k++){var m=new HashMap<String,Object>();m.put("node_uid","OBS-W0"+k);m.put("organization_id",1L);m.put("exam_room_id",null);m.put("label","S"+k+"-W");expected.add(m);}
        assertThat(rows).isEqualTo(expected);
        assertThat(db.queryForList("SELECT node_uid FROM sensor_node WHERE exam_room_id=10 ORDER BY node_uid",String.class))
            .containsExactly("OBS-B01","OBS-B02","OBS-B03","OBS-B04");
    }
    private void node(String uid,long org,Long room,String label,String placement){
        db.update("INSERT INTO sensor_node(organization_id,exam_room_id,node_uid,label,placement_json,capabilities_json,status) VALUES(?,?,?,?,?::jsonb,'{}'::jsonb,'UNKNOWN')",org,room,uid,label,placement);
    }
    private void run(String room) throws Exception {
        var sql=Files.readString(Path.of("../infra/provision-lab-sensors.sql"))
            .replaceAll("(?m)^\\\\.*$","")
            .replace(":'room'","'"+room.replace("'","''")+"'");
        // 파일이 BEGIN·COMMIT 을 직접 쓰므로 한 연결에서 실행하고, 실패하면 같은 연결에서 되돌린다
        try (var c=dataSource.getConnection(); var st=c.createStatement()) {
            try { st.execute(sql); }
            catch (java.sql.SQLException e) { st.execute("ROLLBACK"); throw e; }
        }
    }
}
