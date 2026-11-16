package com.signull.service.room;

import static com.signull.service.access.Permission.*;
import static com.signull.service.room.RoomModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import com.signull.service.sensor.SensorLiveness;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 현재 고사실 편집을 소유합니다. 행 잠금·버전 비교 후 저장하며 세션 snapshot에는 쓰지 않습니다.
 * <p>상세의 센서 {@code status}는 {@link SensorLiveness}로 마지막 서버 수신 시각을 반영한 값입니다(LR-11).
 */
@Service
public class RoomService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    private final LayoutValidator validator;
    private final SensorLiveness liveness;
    RoomService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json,LayoutValidator validator,SensorLiveness liveness) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;this.validator=validator;this.liveness=liveness;
    }

    @Transactional
    Saved create(SignullPrincipal subject,Create input) {
        access.requireOrganization(subject,PREPARATION_WRITE);
        var p=access.requireCapability(subject,PREPARATION_WRITE);
        validator.validate(input.layout());
        long id=jdbc.sql("""
                INSERT INTO exam_room(organization_id,name,layout_json,layout_version,layout_confirmed)
                VALUES (:org,:name,CAST(:layout AS jsonb),1,false) RETURNING exam_room_id
                """).param("org",p.organizationId()).param("name",input.name()).param("layout",input.layout().toString()).query(Long.class).single();
        return new Saved(Long.toString(id),1,false);
    }

    @Transactional(readOnly=true)
    CursorPage<Summary> list(SignullPrincipal subject,String search,ListQuery query) {
        var p=access.requireCapability(subject,ROOM_LIST); var scope=auth.scope(p);
        if(p.type()!=SignullPrincipal.Type.ORG && scope.roomIds().isEmpty()) return new CursorPage<>(List.of(),null);
        String roomScope=p.type()==SignullPrincipal.Type.ORG ? "" : " AND exam_room_id IN (:rooms)";
        var statement=jdbc.sql("""
                SELECT exam_room_id,name,layout_version,layout_confirmed FROM exam_room
                WHERE organization_id=:org AND exam_room_id>:after AND name ILIKE :search ESCAPE '!'
                """+roomScope+" ORDER BY exam_room_id LIMIT :limit").param("org",p.organizationId()).param("after",query.afterId()).param("limit",query.limit()+1)
                .param("search","%"+(search==null ? "" : search.replace("!","!!").replace("%","!%").replace("_","!_"))+"%");
        if(p.type()!=SignullPrincipal.Type.ORG) statement.param("rooms",scope.roomIds().stream().map(Long::valueOf).toList());
        return CursorPage.of(statement.query((rs,n)->new Summary(rs.getString(1),rs.getString(2),rs.getInt(3),rs.getBoolean(4))).list(),query,"rooms",Summary::roomId);
    }

    @Transactional(readOnly=true)
    Detail detail(SignullPrincipal subject,long roomId) {
        access.requireRoom(subject,roomId,ROOM_READ);
        var p=access.requireCapability(subject,ROOM_READ); auth.scope(p);
        var sensors=jdbc.sql("SELECT * FROM sensor_node WHERE exam_room_id=:room AND organization_id=:org ORDER BY sensor_node_id")
                .param("room",roomId).param("org",p.organizationId()).query((rs,n)->new Sensor(rs.getString("sensor_node_id"),rs.getString("node_uid"),rs.getString("label"),
                        liveness.status(rs.getString("status"),instant(rs.getObject("last_seen_at",OffsetDateTime.class))),
                        instant(rs.getObject("heartbeat_at",OffsetDateTime.class)),instant(rs.getObject("observed_at",OffsetDateTime.class)))).list();
        var scan=jdbc.sql("SELECT status FROM room_scan WHERE exam_room_id=:room ORDER BY created_at DESC,scan_id DESC LIMIT 1").param("room",roomId).query(String.class).optional().orElse(null);
        return jdbc.sql("SELECT * FROM exam_room WHERE exam_room_id=:room").param("room",roomId)
                .query((rs,n)->new Detail(rs.getString("exam_room_id"),rs.getString("name"),rs.getInt("layout_version"),rs.getBoolean("layout_confirmed"),read(rs.getString("layout_json")),scan,sensors)).single();
    }

    /** 시연 모드(signull.demo.open, 기본 꺼짐. 서버 .env 의 SIGNULL_DEMO_OPEN=true). 켜면 확정·진행 중 세션이 있어도 좌석 배치를 저장할 수 있습니다. 운영에서는 켜지 않습니다(S15P31B104-221). */
    @Value("${signull.demo.open:false}") boolean demoOpen;
    @Transactional
    Saved save(SignullPrincipal subject,long roomId,Save input) {
        // 범위 밖 ID에는 잠금·충돌 정보도 노출하지 않고, 잠금 대기 후 현재 권한을 다시 검사합니다.
        access.requireRoom(subject,roomId,PREPARATION_WRITE);
        int version=jdbc.sql("SELECT layout_version FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",roomId).query(Integer.class).single();
        access.requireRoom(subject,roomId,PREPARATION_WRITE);
        boolean frozen=!demoOpen && jdbc.sql("""
                SELECT EXISTS(SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam e ON e.exam_id=ep.exam_id
                WHERE s.exam_room_id=:id AND (s.state IN ('READY','STARTING','RUNNING','STOPPING') OR
                ep.status IN ('READY','STARTING','RUNNING','STOPPING') OR e.status='RUNNING'))
                """).param("id",roomId).query(Boolean.class).single();
        if(frozen) throw new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","확정되었거나 진행 중인 세션의 배치는 변경할 수 없습니다.",Map.of());
        if(version!=input.expectedVersion()) throw new ApiProblem(HttpStatus.CONFLICT,"LAYOUT_VERSION_CONFLICT","다른 사용자가 배치를 수정했습니다. 새로 불러와 주세요.",Map.of("currentVersion",version));
        validator.validate(input.layout());
        var placements=jdbc.sql("SELECT placement_json::text FROM sensor_node WHERE exam_room_id=:room AND organization_id=(SELECT organization_id FROM exam_room WHERE exam_room_id=:room)")
                .param("room",roomId).query(String.class).list();
        for(var placement:placements) {
            var node=read(placement);
            // 꺼진 센서는 설치 위치로 쓰지 않습니다. 다시 켤 때 센서 저장 API가 그때의 배치로 검사합니다.
            if(!node.path("enabled").isBoolean() || !node.path("enabled").booleanValue()) continue;
            try { validator.validatePlacement(input.layout(),node); }
            catch(ApiProblem error) { throw new ApiProblem(HttpStatus.CONFLICT,"SENSOR_PLACEMENT_CONFLICT","설치된 센서 위치가 새 배치의 경계를 벗어나거나 유효하지 않습니다.",Map.of()); }
        }
        jdbc.sql("UPDATE exam_room SET layout_json=CAST(:layout AS jsonb),layout_version=layout_version+1,layout_confirmed=:confirmed,updated_at=now() WHERE exam_room_id=:id")
                .param("layout",input.layout().toString()).param("confirmed",input.confirmed()).param("id",roomId).update();
        return new Saved(Long.toString(roomId),version+1,input.confirmed());
    }
    /** 영상 등록 점군을 고사실마다 하나만 두고 덮어씁니다. 세션 상태와 무관한 화면 배경이라 확정·진행 세션에서도 막지 않습니다. */
    @Transactional
    void saveCloud(SignullPrincipal subject,long roomId,Cloud input) {
        access.requireRoom(subject,roomId,PREPARATION_WRITE);
        boolean board=input.board()!=null;
        if(input.positions().length!=input.count()*6 || input.colors().length!=input.count()*3 || board && !input.board().stream().allMatch(v->v!=null && Double.isFinite(v)))
            throw new ApiProblem(HttpStatus.BAD_REQUEST,"INVALID_REQUEST","점군 크기가 점 수와 맞지 않습니다.",Map.of());
        jdbc.sql("""
                INSERT INTO exam_room_cloud(exam_room_id,point_count,positions,colors,board_json) VALUES (:room,:count,:positions,:colors,CAST(:board AS jsonb))
                ON CONFLICT (exam_room_id) DO UPDATE SET point_count=EXCLUDED.point_count,positions=EXCLUDED.positions,colors=EXCLUDED.colors,board_json=EXCLUDED.board_json,updated_at=now()
                """).param("room",roomId).param("count",input.count()).param("positions",input.positions()).param("colors",input.colors())
                .param("board",board ? json.valueToTree(input.board()).toString() : null).update();
    }

    /** 저장한 점군이 없으면 null입니다 (LiDAR·사진 등록 또는 아직 등록 전). */
    @Transactional(readOnly=true)
    Cloud cloud(SignullPrincipal subject,long roomId) {
        access.requireRoom(subject,roomId,ROOM_READ);
        return jdbc.sql("SELECT point_count,positions,colors,board_json::text FROM exam_room_cloud WHERE exam_room_id=:room").param("room",roomId)
                .query((rs,n)->{
                    var board=rs.getString(4)==null ? null : read(rs.getString(4));
                    return new Cloud(rs.getInt(1),rs.getBytes(2),rs.getBytes(3),board==null ? null : List.of(board.get(0).asDouble(),board.get(1).asDouble()));
                }).optional().orElse(null);
    }

    /** 다른 방식으로 다시 등록하면 이전 영상 점군이 새 배치와 어긋나므로 지웁니다. 없어도 성공입니다. */
    @Transactional
    void deleteCloud(SignullPrincipal subject,long roomId) {
        access.requireRoom(subject,roomId,PREPARATION_WRITE);
        jdbc.sql("DELETE FROM exam_room_cloud WHERE exam_room_id=:room").param("room",roomId).update();
    }

    private Instant instant(OffsetDateTime value) { return value==null ? null : value.toInstant(); }
    private JsonNode read(String value) {
        try { return json.readTree(value); } catch(JsonProcessingException error) { throw new IllegalStateException("Invalid stored layout",error); }
    }
}
