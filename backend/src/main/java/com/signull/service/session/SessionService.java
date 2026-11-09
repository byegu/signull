package com.signull.service.session;

import static com.signull.service.access.Permission.*;
import static com.signull.service.session.SessionModels.*;

import com.fasterxml.jackson.databind.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import java.util.*;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 교시×고사실 초안을 원자적으로 생성하고 실제 DB 권한으로 조회합니다.
 * <p>생성 잠금 순서는 시험→교시→고사실 ID 오름차순입니다. READY 이후 구성·센서 점유·분석 명령은 다루지 않습니다.
 */
@Service
public class SessionService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    SessionService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json) {
        this.jdbc=jdbc;this.access=access;this.auth=auth;this.json=json;
    }

    @Transactional
    Created create(SignullPrincipal subject,long periodId,Create input) {
        access.requireOrganization(subject,SESSION_CREATE);
        access.requirePeriod(subject,periodId,SESSION_CREATE);
        var p=access.requireCapability(subject,SESSION_CREATE);
        var rooms=roomIds(input.roomIds());
        for(long room:rooms) access.requireRoom(subject,room,SESSION_CREATE);
        String kind=dataKind(input.dataKind());
        long exam=jdbc.sql("SELECT exam_id FROM exam_period WHERE period_id=:id").param("id",periodId).query(Long.class).single();
        // 상태 변경은 막되, 방을 먼저 잠근 담당자 생성의 FK KEY SHARE와 충돌하지 않아야 합니다.
        String examStatus=jdbc.sql("SELECT status FROM exam WHERE exam_id=:id AND organization_id=:org FOR NO KEY UPDATE")
                .param("id",exam).param("org",p.organizationId()).query(String.class).optional().orElseThrow(SessionService::denied);
        var period=jdbc.sql("SELECT exam_id,status FROM exam_period WHERE period_id=:id FOR NO KEY UPDATE").param("id",periodId)
                .query((rs,n)->new Period(rs.getLong("exam_id"),rs.getString("status"))).optional().orElseThrow(SessionService::denied);
        access.requireOrganization(subject,SESSION_CREATE);access.requirePeriod(subject,periodId,SESSION_CREATE);
        if(period.exam()!=exam) throw denied();
        for(long room:new TreeSet<>(rooms)) {
            long owner=jdbc.sql("SELECT organization_id FROM exam_room WHERE exam_room_id=:id FOR UPDATE").param("id",room)
                    .query(Long.class).optional().orElseThrow(SessionService::denied);
            if(owner!=p.organizationId()) throw denied();
            access.requireRoom(subject,room,SESSION_CREATE);
        }
        if(!Set.of("PREPARING","READY").contains(examStatus) || !period.state().equals("PREPARING"))
            throw new ApiProblem(HttpStatus.CONFLICT,"SESSION_STATE_CONFLICT","확정되었거나 진행·종료된 교시에는 새 세션을 추가할 수 없습니다.",Map.of());
        boolean duplicate=jdbc.sql("SELECT EXISTS(SELECT 1 FROM exam_room_session WHERE period_id=:period AND exam_room_id IN (:rooms))")
                .param("period",periodId).param("rooms",rooms).query(Boolean.class).single();
        if(duplicate) throw duplicate();
        var result=new ArrayList<SessionView>();
        try {
            for(long room:rooms) result.add(jdbc.sql("""
                    INSERT INTO exam_room_session(period_id,exam_room_id,state,data_kind,version)
                    VALUES (:period,:room,'PREPARING',:kind,0) RETURNING *
                    """).param("period",periodId).param("room",room).param("kind",kind).query((rs,n)->SessionView.fromRow(rs,json)).single());
        } catch(DuplicateKeyException error) {throw duplicate();}
        return new Created(List.copyOf(result));
    }

    @Transactional(readOnly=true)
    SessionView detail(SignullPrincipal subject,long sessionId) {
        access.requireSession(subject,sessionId,SESSION_READ);
        auth.scope(access.requireCapability(subject,SESSION_READ));
        return jdbc.sql("SELECT * FROM exam_room_session WHERE session_id=:id").param("id",sessionId).query((rs,n)->SessionView.fromRow(rs,json)).single();
    }

    private List<Long> roomIds(JsonNode value) {
        if(value==null || !value.isArray() || value.isEmpty()) throw ApiProblem.invalid();
        var ids=new LinkedHashSet<Long>();
        for(var id:value) {
            if(!id.isTextual()) throw ApiProblem.invalid();
            if(!ids.add(ListQuery.id(id.textValue()))) throw duplicate();
        }
        return List.copyOf(ids);
    }
    private String dataKind(JsonNode value) {
        if(value==null || value.isNull()) throw new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","세션 데이터 구분을 임의로 정할 수 없습니다. 명시적인 데이터 구분이 필요합니다.",Map.of("policy","SESSION_DATA_KIND"));
        if(!value.isTextual() || !Set.of("LIVE","REPLAY","SYNTHETIC").contains(value.textValue())) throw ApiProblem.invalid();
        return value.textValue();
    }
    private static ApiProblem duplicate() {return new ApiProblem(HttpStatus.CONFLICT,"DUPLICATE_ASSIGNMENT","같은 교시와 고사실의 세션을 중복 생성할 수 없습니다.",Map.of());}
    private static AccessDeniedException denied() {return new AccessDeniedException("Session access denied");}
    private record Period(long exam,String state) { }
}
