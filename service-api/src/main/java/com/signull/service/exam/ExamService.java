package com.signull.service.exam;

import static com.signull.service.access.Permission.*;
import static com.signull.service.exam.ExamModels.*;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.*;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 시험·교시 생성과 현재 권한 범위의 조회를 담당합니다. 세션·운영 상태를 임의로 생성하지 않습니다. */
@Service
public class ExamService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    private final ObjectMapper json;
    ExamService(JdbcClient jdbc,AccessPolicy access,AuthStore auth,ObjectMapper json) {
        this.jdbc=jdbc; this.access=access; this.auth=auth; this.json=json;
    }

    @Transactional
    Created create(SignullPrincipal subject,Create input) {
        access.requireOrganization(subject,EXAM_MANAGE);
        var p=access.requireCapability(subject,EXAM_MANAGE);
        var numbers=new HashSet<Integer>();
        for(var period:input.periods())
            if(!numbers.add(period.periodNo()) || !period.scheduledEnd().isAfter(period.scheduledStart())) throw ApiProblem.invalid();
        long id=jdbc.sql("INSERT INTO exam(organization_id,name,exam_date,status) VALUES (:org,:name,:date,'PREPARING') RETURNING exam_id")
                .param("org",p.organizationId()).param("name",input.name()).param("date",input.examDate()).query(Long.class).single();
        for(var period:input.periods()) jdbc.sql("""
                INSERT INTO exam_period(exam_id,period_no,name,scheduled_start,scheduled_end,status)
                VALUES (:exam,:no,:name,:start,:end,'PREPARING')
                """).param("exam",id).param("no",period.periodNo()).param("name",period.name())
                .param("start",OffsetDateTime.ofInstant(period.scheduledStart(),ZoneOffset.UTC))
                .param("end",OffsetDateTime.ofInstant(period.scheduledEnd(),ZoneOffset.UTC)).update();
        return new Created(Long.toString(id),periods(p,id));
    }

    @Transactional(readOnly=true)
    CursorPage<Summary> list(SignullPrincipal subject,String status,LocalDate date,ListQuery query) {
        var p=access.requireCapability(subject,EXAM_READ); auth.scope(p);
        if(status!=null && !Set.of("PREPARING","READY","RUNNING","ENDED").contains(status)) throw ApiProblem.invalid();
        var sql=new StringBuilder("SELECT exam_id,name,exam_date,status FROM exam WHERE organization_id=:org AND exam_id>:after");
        if(p.type()!=SignullPrincipal.Type.ORG) sql.append(" AND exam_id=:exam");
        if(status!=null) sql.append(" AND status=:status");
        if(date!=null) sql.append(" AND exam_date=:date");
        var statement=jdbc.sql(sql+" ORDER BY exam_id LIMIT :limit").param("org",p.organizationId()).param("after",query.afterId()).param("limit",query.limit()+1);
        if(p.type()!=SignullPrincipal.Type.ORG) statement.param("exam",p.examId());
        if(status!=null) statement.param("status",status);
        if(date!=null) statement.param("date",date);
        return CursorPage.of(statement.query((rs,n)->new Summary(rs.getString("exam_id"),rs.getString("name"),rs.getObject("exam_date",LocalDate.class),rs.getString("status"))).list(),query,"exams",Summary::examId);
    }

    @Transactional(readOnly=true)
    Detail detail(SignullPrincipal subject,long id) {
        access.requireExam(subject,id,EXAM_READ);
        var p=access.requireCapability(subject,EXAM_READ); auth.scope(p);
        var exam=jdbc.sql("SELECT exam_id,name,exam_date,status FROM exam WHERE exam_id=:id").param("id",id)
                .query((rs,n)->new Summary(rs.getString(1),rs.getString(2),rs.getObject(3,LocalDate.class),rs.getString(4))).single();
        return new Detail(exam.examId(),exam.name(),exam.examDate(),exam.status(),periods(p,id));
    }
    private List<Period> periods(SignullPrincipal p,long examId) {
        var scope=auth.scope(p);
        boolean proctorCanRead=p.role()!=SignullPrincipal.Role.PROCTOR || access.permissionsFor(p).contains(ROOM_READ.name());
        List<Session> sessions=List.of();
        if(proctorCanRead && (p.type()==SignullPrincipal.Type.ORG || !scope.roomIds().isEmpty())) {
        String roomScope=p.type()==SignullPrincipal.Type.ORG ? "" : " AND s.exam_room_id IN (:rooms)";
        String stateScope=p.role()==SignullPrincipal.Role.PROCTOR ? " AND s.state IN ('PREPARING','READY') AND ep.status IN ('PREPARING','READY')" : "";
        var statement=jdbc.sql("""
                SELECT s.* FROM exam_room_session s JOIN exam_period ep ON ep.period_id=s.period_id
                JOIN exam_room r ON r.exam_room_id=s.exam_room_id
                WHERE ep.exam_id=:exam AND r.organization_id=:org
                """+roomScope+stateScope+" ORDER BY s.session_id").param("exam",examId).param("org",p.organizationId());
        if(p.type()!=SignullPrincipal.Type.ORG) statement.param("rooms",scope.roomIds().stream().map(Long::valueOf).toList());
        sessions=statement.query((rs,n)->new Session(rs.getString("session_id"),rs.getString("period_id"),rs.getString("exam_room_id"),rs.getString("state"),
                        rs.getInt("version"),null,read(rs.getString("config_snapshot")),read(rs.getString("baseline_json")),null)).list();
        }
        var visible=sessions;
        return jdbc.sql("SELECT * FROM exam_period WHERE exam_id=:exam ORDER BY period_no").param("exam",examId)
                .query((rs,n)-> { String periodId=rs.getString("period_id"); return new Period(periodId,rs.getInt("period_no"),rs.getString("name"),
                        rs.getObject("scheduled_start",OffsetDateTime.class).toInstant(),rs.getObject("scheduled_end",OffsetDateTime.class).toInstant(),
                        rs.getString("status"),visible.stream().filter(s->s.periodId().equals(periodId)).toList()); }).list();
    }
    private JsonNode read(String value) {
        try { return value==null ? null : json.readTree(value); }
        catch(JsonProcessingException error) { throw new IllegalStateException("Invalid stored JSON",error); }
    }
}
