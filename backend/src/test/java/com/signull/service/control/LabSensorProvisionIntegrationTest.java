package com.signull.service.control;

import static org.assertj.core.api.Assertions.*;

import java.nio.file.*;
import javax.sql.DataSource;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.*;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.junit.jupiter.*;

/**
 * 실험실 센서 장부 정리 SQL({@code infra/provision-lab-sensors.sql})을 실제 PostgreSQL에서 실행해 봅니다 (S15P31B104-197).
 * <p>개발 서버에서 psql 로 수동 실행하는 파일이라, psql 전용 줄({@code \set})과 변수({@code :'room'})만 바꿔 JDBC 로 실행합니다.
 * 픽스처는 2026-11-12 개발 DB 모양(자리표시 센서 S1~, OBS 보드 S1·W3, 다른 고사실의 보드)을 줄여 옮긴 것입니다.
 */
@Tag("integration") @Testcontainers @DirtiesContext(classMode=DirtiesContext.ClassMode.AFTER_CLASS)
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
    "auth.jwt.secret-base64=dGVzdC1vbmx5LWtleS1tdXN0LW5vdC1iZS11c2VkLWluLXByb2R1Y3Rpb24=",
    "auth.jwt.access-token-ttl=PT5M","control.service-token=test-only-analysis-service-key-32-bytes-minimum",
    "control.dispatch-enabled=false"})
class LabSensorProvisionIntegrationTest {
    static final String ROOM="수능 제1고사실";
    @Container static final PostgreSQLContainer<?> PG=new PostgreSQLContainer<>("postgres:16-alpine");
    @DynamicPropertySource static void db(DynamicPropertyRegistry r){r.add("spring.datasource.url",PG::getJdbcUrl);r.add("spring.datasource.username",PG::getUsername);r.add("spring.datasource.password",PG::getPassword);}
    @Autowired JdbcTemplate db; @Autowired DataSource dataSource;

    @BeforeEach void fixtures(){
        db.execute("TRUNCATE organization RESTART IDENTITY CASCADE");
        db.execute("INSERT INTO organization(organization_id,name,login_id,password_hash) VALUES(1,'감독관 연동 테스트 기관','signull-proctor-test','x'),(2,'다른 기관','other','x')");
        db.execute("INSERT INTO exam_room(exam_room_id,organization_id,name,layout_json) VALUES(10,1,'"+ROOM+"','{}'),(20,2,'다른 고사실','{}')");
        node("<센서1 ID>",1,10L,"S1","{\"x\":2,\"y\":3,\"z\":1.2,\"enabled\":true}");   // 화면에서 좌표를 저장한 자리표시 센서
        node("<센서3 ID>",1,10L,"S3","{}");
        node("OBS-B01",1,10L,"S1","{\"enabled\":false,\"reason\":\"센서·구역 지정에서 뺌\"}");
        node("OBS-W03",1,10L,"W3","{\"x\":7,\"y\":7,\"enabled\":true}");
        node("OBS-B05",2,20L,"S5","{\"x\":5,\"y\":5,\"enabled\":true}");
        node("DEMO-X",2,20L,"S1","{}");
        db.update("INSERT INTO sensor_fault(sensor_node_id,fault_type,started_at,detail_json) SELECT sensor_node_id,'OFFLINE',now(),'{}'::jsonb FROM sensor_node WHERE node_uid='<센서3 ID>'");
    }

    @Test void namesBoardsByStandInTargetRoomAndIsRepeatable() throws Exception {
        run(ROOM);
        assertRoom();
        // 자리표시 S1 의 좌표는 같은 받침의 B1·W1 로, 이미 좌표가 있던 W3 는 그대로
        assertThat(xy("OBS-B01")).isEqualTo("2,3");
        assertThat(xy("OBS-W01")).isEqualTo("2,3");
        assertThat(xy("OBS-W03")).isEqualTo("7,7");
        // 다른 고사실에서 옮긴 보드는 예전 좌표를 지운다
        assertThat(db.queryForMap("SELECT organization_id,placement_json->>'reason' AS reason FROM sensor_node WHERE node_uid='OBS-B05'"))
            .containsEntry("organization_id",1L).containsEntry("reason","실물 설치 위치 미입력");
        // 장부 밖 센서는 지우지 않고 고사실에서만 뺀다(장애 이력 보존), 다른 고사실 센서는 그대로
        assertThat(db.queryForList("SELECT node_uid FROM sensor_node WHERE exam_room_id IS NULL ORDER BY node_uid",String.class)).containsExactly("<센서1 ID>","<센서3 ID>");
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_fault",Integer.class)).isEqualTo(1);
        assertThat(db.queryForObject("SELECT exam_room_id FROM sensor_node WHERE node_uid='DEMO-X'",Long.class)).isEqualTo(20L);

        db.update("UPDATE sensor_node SET placement_json='{\"x\":4,\"y\":4,\"z\":1.2,\"enabled\":true}' WHERE node_uid='OBS-B02'");
        run(ROOM);
        assertRoom();
        assertThat(xy("OBS-B02")).isEqualTo("4,4");   // 같은 고사실에서 저장한 좌표는 다시 실행해도 유지
        assertThat(db.queryForObject("SELECT count(*) FROM sensor_node",Integer.class)).isEqualTo(12);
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

    private void assertRoom(){
        assertThat(db.queryForList("SELECT node_uid||'='||label FROM sensor_node WHERE exam_room_id=10 ORDER BY node_uid",String.class))
            .containsExactly("OBS-B01=B1","OBS-B02=B2","OBS-B03=B3","OBS-B04=B4","OBS-B05=B5","OBS-W01=W1","OBS-W02=W2","OBS-W03=W3","OBS-W04=W4");
        assertThat(db.queryForObject("SELECT count(DISTINCT label)=count(*) FROM sensor_node WHERE exam_room_id=10",Boolean.class)).isTrue();
    }
    private String xy(String uid){
        return db.queryForObject("SELECT (placement_json->>'x')||','||(placement_json->>'y') FROM sensor_node WHERE node_uid=?",String.class,uid);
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
