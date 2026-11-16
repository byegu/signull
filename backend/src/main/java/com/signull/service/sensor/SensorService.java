package com.signull.service.sensor;

import static com.signull.service.access.Permission.*;
import static com.signull.service.sensor.SensorModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import com.signull.service.room.LayoutValidator;
import java.sql.*;
import java.time.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 기관 소유 수신 노드의 현재 설치 초안을 관리합니다.
 * <p>이동은 센서 행 → 이전·새 고사실 ID 오름차순 잠금 후 다시 검사합니다.
 * snapshot·기준선·장비 지원 기능·수신 상태는 수정하지 않으며 설치 저장이 탐지 준비 완료를 뜻하지 않습니다.
 * <p>응답의 {@code status}는 저장값이 아니라 {@link SensorLiveness}로 마지막 서버 수신 시각을 반영한 값입니다(LR-11).
 */
@Service
public class SensorService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    private final LayoutValidator validator;
    private final SensorLiveness liveness;
    SensorService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json,LayoutValidator validator,SensorLiveness liveness) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;this.validator=validator;this.liveness=liveness;
    }

    @Transactional(readOnly=true)
    CursorPage<View> list(SignullPrincipal subject,Long roomId,Boolean unassigned,ListQuery query) {
        if(roomId!=null && Boolean.TRUE.equals(unassigned)) throw ApiProblem.invalid();
        var p=access.requireCapability(subject,SENSOR_READ);var scope=auth.scope(p);
        if(roomId!=null) access.requireRoom(subject,roomId,SENSOR_READ);
        if(Boolean.TRUE.equals(unassigned) && p.type()!=SignullPrincipal.Type.ORG) throw denied();
        if(p.type()!=SignullPrincipal.Type.ORG && scope.roomIds().isEmpty()) return new CursorPage<>(List.of(),null);
        String filter=roomId==null ? "" : " AND n.exam_room_id=:room";
        if(unassigned!=null) filter+=unassigned ? " AND n.exam_room_id IS NULL" : " AND n.exam_room_id IS NOT NULL";
        if(p.type()!=SignullPrincipal.Type.ORG) filter+=" AND n.exam_room_id IN (:rooms)";
        var statement=jdbc.sql("""
                SELECT n.* FROM sensor_node n WHERE n.organization_id=:org AND n.sensor_node_id>:after
                AND (n.exam_room_id IS NULL OR EXISTS(SELECT 1 FROM exam_room r WHERE r.exam_room_id=n.exam_room_id AND r.organization_id=:org))
                """+filter+" ORDER BY n.sensor_node_id LIMIT :limit")
                .param("org",p.organizationId()).param("after",query.afterId()).param("limit",query.limit()+1);
        if(roomId!=null) statement.param("room",roomId);
        if(p.type()!=SignullPrincipal.Type.ORG) statement.param("rooms",scope.roomIds().stream().map(Long::valueOf).toList());
        return CursorPage.of(statement.query((rs,n)->view(rs)).list(),query,"sensors",View::nodeId);
    }

    @Transactional
    View save(SignullPrincipal subject,long nodeId,Save input) {
        if(!input.roomId().isTextual()) throw ApiProblem.invalid();
        long target=ListQuery.id(input.roomId().textValue());
        var p=access.requireCapability(subject,PREPARATION_WRITE);auth.scope(p);
        var initial=owned(nodeId,p.organizationId(),false);
        permitted(subject,initial.roomId(),target);
        // 잠금 대기 중 이동·배정 변경이 있었을 수 있으므로 현재 설치 방을 다시 읽습니다.
        var locked=owned(nodeId,p.organizationId(),true);
        var rooms=new TreeSet<Long>();rooms.add(target);if(locked.roomId()!=null) rooms.add(locked.roomId());
        for(long id:rooms) jdbc.sql("SELECT exam_room_id FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",id).query(Long.class).optional().orElseThrow(SensorService::denied);
        access.requireCapability(subject,PREPARATION_WRITE);auth.scope(auth.resolve(p.type(),p.subjectId()));
        permitted(subject,locked.roomId(),target);
        for(long id:rooms) requireMutable(id);
        var layout=jdbc.sql("SELECT layout_json::text FROM exam_room WHERE exam_room_id=:id").param("id",target).query(String.class).single();
        validator.validatePlacement(read(layout),input.placement());
        // 외부 JSON의 임의 필드는 설치/장비 상태로 전파하지 않습니다.
        var placement=json.createObjectNode();
        for(String field:List.of("x","y","z","enabled")) placement.set(field,input.placement().get(field));
        if(input.placement().hasNonNull("reason")) placement.set("reason",input.placement().get("reason"));
        jdbc.sql("UPDATE sensor_node SET exam_room_id=:room,label=:label,placement_json=CAST(:placement AS jsonb) WHERE sensor_node_id=:id")
                .param("room",target).param("label",input.label()).param("placement",placement.toString()).param("id",nodeId).update();
        return jdbc.sql("SELECT * FROM sensor_node WHERE sensor_node_id=:id").param("id",nodeId).query((rs,n)->view(rs)).single();
    }

    private Node owned(long id,long organization,boolean lock) {
        return jdbc.sql("SELECT exam_room_id FROM sensor_node WHERE sensor_node_id=:id AND organization_id=:org"+(lock?" FOR UPDATE":""))
                .param("id",id).param("org",organization).query((rs,n)->new Node(rs.getObject(1,Long.class))).optional().orElseThrow(SensorService::denied);
    }
    private void permitted(SignullPrincipal subject,Long source,long target) {
        var p=access.requireCapability(subject,PREPARATION_WRITE);
        if(source==null && p.type()!=SignullPrincipal.Type.ORG) throw denied();
        if(source!=null) access.requireRoom(subject,source,PREPARATION_WRITE);
        access.requireRoom(subject,target,PREPARATION_WRITE);
    }
    /** 시연 모드(signull.demo.open, 기본 꺼짐. 서버 .env 의 SIGNULL_DEMO_OPEN=true). 켜면 확정 구성·기준선·진행 중 세션이 있어도 센서 위치를 바꿀 수 있습니다. 운영에서는 켜지 않습니다(S15P31B104-221). */
    @Value("${signull.demo.open:false}") boolean demoOpen;
    private void requireMutable(long room) {
        if(demoOpen) return;
        boolean frozen=jdbc.sql("""
                SELECT EXISTS(SELECT 1 FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id JOIN exam e ON e.exam_id=ep.exam_id
                WHERE s.exam_room_id=:room AND (s.state IN ('READY','STARTING','RUNNING','STOPPING') OR
                ep.status IN ('READY','STARTING','RUNNING','STOPPING') OR e.status='RUNNING' OR
                (s.state='PREPARING' AND (s.config_snapshot IS NOT NULL OR s.baseline_json IS NOT NULL))))
                """).param("room",room).query(Boolean.class).single();
        if(frozen) throw new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","확정 구성이나 기준선이 있는 고사실의 센서 위치는 변경할 수 없습니다.",Map.of());
    }
    private View view(ResultSet rs) throws SQLException {
        var lastSeen=instant(rs,"last_seen_at");
        return new View(rs.getString("sensor_node_id"),rs.getString("node_uid"),rs.getString("label"),liveness.status(rs.getString("status"),lastSeen),
                instant(rs,"heartbeat_at"),instant(rs,"observed_at"),lastSeen,rs.getString("exam_room_id"),
                read(rs.getString("placement_json")),read(rs.getString("capabilities_json")));
    }
    private Instant instant(ResultSet rs,String field) throws SQLException {var value=rs.getObject(field,OffsetDateTime.class);return value==null?null:value.toInstant();}
    private JsonNode read(String value) {try{return json.readTree(value);}catch(JsonProcessingException e){throw new IllegalStateException("Invalid stored sensor JSON",e);}}
    private static AccessDeniedException denied() {return new AccessDeniedException("Sensor access denied");}
    private record Node(Long roomId) { }
}
