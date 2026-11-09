package com.signull.service.control;

import com.fasterxml.jackson.databind.JsonNode;
import java.time.Instant;
import java.util.*;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Component;

/** 시험→교시→고사실→세션 잠금 순서와 세션 문맥을 공유합니다. 센서 행 잠금으로 기존 설치 API와 교착하지 않습니다. */
@Component
class LifecycleStore {
    private final JdbcClient jdbc;private final ControlJson json;
    LifecycleStore(JdbcClient jdbc,ControlJson json){this.jdbc=jdbc;this.json=json;}
    record Session(long id,long periodId,long roomId,String state,int version,String dataKind,JsonNode snapshot,JsonNode baseline,JsonNode control,Instant started,Instant ended){}
    record Room(long id,long organizationId,JsonNode layout,int layoutVersion,boolean confirmed){}
    record Locked(long periodId,long examId,long organizationId,String examState,String periodState,List<Session> sessions,Map<Long,Room> rooms){
        Session session(long id){return sessions.stream().filter(s->s.id()==id).findFirst().orElseThrow(()->ControlJson.conflict("CONTEXT_CHANGED"));}
    }
    long periodFor(long session){return jdbc.sql("SELECT period_id FROM exam_room_session WHERE session_id=:id").param("id",session).query(Long.class).optional().orElseThrow(LifecycleStore::denied);}
    /** 호출자의 트랜잭션에서 대상 전체를 잠그고 대기 중 이동·교차 기관 참조를 거부합니다. */
    Locked lock(long periodId){
        long exam=jdbc.sql("SELECT exam_id FROM exam_period WHERE period_id=:id").param("id",periodId).query(Long.class).optional().orElseThrow(LifecycleStore::denied);
        var owner=jdbc.sql("SELECT organization_id,status FROM exam WHERE exam_id=:id FOR NO KEY UPDATE").param("id",exam).query((r,n)->new Owner(r.getLong(1),r.getString(2))).optional().orElseThrow(LifecycleStore::denied);
        var p=jdbc.sql("SELECT exam_id,status FROM exam_period WHERE period_id=:id FOR NO KEY UPDATE").param("id",periodId).query((r,n)->new Owner(r.getLong(1),r.getString(2))).optional().orElseThrow(LifecycleStore::denied);
        if(p.id()!=exam)throw denied();
        var refs=jdbc.sql("SELECT session_id,exam_room_id FROM exam_room_session WHERE period_id=:id ORDER BY session_id").param("id",periodId).query((r,n)->List.of(r.getLong(1),r.getLong(2))).list();
        var rooms=new TreeMap<Long,Room>();for(long id:new TreeSet<>(refs.stream().map(ref->ref.get(1)).toList())){
            var room=jdbc.sql("SELECT * FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",id).query((r,n)->new Room(id,r.getLong("organization_id"),json.read(r.getString("layout_json")),r.getInt("layout_version"),r.getBoolean("layout_confirmed"))).optional().orElseThrow(LifecycleStore::denied);
            if(room.organizationId()!=owner.id())throw denied();rooms.put(id,room);
        }
        var sessions=jdbc.sql("SELECT * FROM exam_room_session WHERE period_id=:id ORDER BY session_id FOR UPDATE").param("id",periodId).query((r,n)->new Session(r.getLong("session_id"),r.getLong("period_id"),r.getLong("exam_room_id"),r.getString("state"),r.getInt("version"),r.getString("data_kind"),json.read(r.getString("config_snapshot")),json.read(r.getString("baseline_json")),json.read(r.getString("control_json")),r.getObject("started_at",java.time.OffsetDateTime.class)==null?null:r.getObject("started_at",java.time.OffsetDateTime.class).toInstant(),r.getObject("ended_at",java.time.OffsetDateTime.class)==null?null:r.getObject("ended_at",java.time.OffsetDateTime.class).toInstant())).list();
        for(var s:sessions){long org=jdbc.sql("SELECT organization_id FROM exam_room WHERE exam_room_id=:id").param("id",s.roomId()).query(Long.class).single();if(org!=owner.id())throw denied();}
        if(!refs.equals(sessions.stream().map(s->List.of(s.id(),s.roomId())).toList()))throw ControlJson.conflict("CONTEXT_CHANGED");
        return new Locked(periodId,exam,owner.id(),owner.state(),p.state(),sessions,rooms);
    }
    void aggregate(long period,long exam){
        var states=jdbc.sql("SELECT state FROM exam_room_session WHERE period_id=:id").param("id",period).query(String.class).list();
        String state=states.isEmpty()?"PREPARING":states.stream().allMatch("ENDED"::equals)?"ENDED":states.contains("STOPPING")?"STOPPING":states.contains("STARTING")?"STARTING":states.stream().allMatch("RUNNING"::equals)?"RUNNING":states.stream().allMatch("READY"::equals)?"READY":"PREPARING";
        jdbc.sql("UPDATE exam_period SET status=:state WHERE period_id=:id").param("state",state).param("id",period).update();
        var periods=jdbc.sql("SELECT status FROM exam_period WHERE exam_id=:id").param("id",exam).query(String.class).list();
        String status=periods.stream().anyMatch(s->Set.of("STARTING","RUNNING","STOPPING").contains(s))?"RUNNING":!periods.isEmpty()&&periods.stream().allMatch("ENDED"::equals)?"ENDED":periods.stream().anyMatch(s->Set.of("READY","ENDED").contains(s))?"READY":"PREPARING";
        jdbc.sql("UPDATE exam SET status=:status WHERE exam_id=:id").param("status",status).param("id",exam).update();
    }
    private record Owner(long id,String state){}
    private static AccessDeniedException denied(){return new AccessDeniedException("Lifecycle scope denied");}
}
