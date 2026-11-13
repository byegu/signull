package com.signull.service.operator;

import static com.signull.service.access.Permission.*;
import static com.signull.service.operator.OperatorModels.*;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.*;
import java.util.*;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 시험 담당자와 현재 고사실 배정을 관리합니다. 등록은 로그인 자격 발급과 별개입니다.
 * <p>배정 PUT은 담당자 행으로 직렬화하고 방을 ID 순서로 잠급니다. 미정 제한은 삭제·재해석하지 않습니다.
 */
@Service
public class OperatorService {
    private final JdbcClient jdbc;
    private final AccessPolicy access;
    private final AuthStore auth;
    OperatorService(JdbcClient jdbc,AccessPolicy access,AuthStore auth) { this.jdbc=jdbc;this.access=access;this.auth=auth; }

    @Transactional(readOnly=true)
    CursorPage<View> list(SignullPrincipal subject,long examId,Role role,ListQuery query) {
        access.requireExam(subject,examId,OPERATOR_READ);
        var p=access.requireCapability(subject,OPERATOR_READ);auth.scope(p);
        String filter=role==null ? "" : " AND o.role=:role";
        var statement=jdbc.sql("""
                SELECT o.operator_id,o.exam_id,o.name,o.role,o.contact,o.access_policy_json='{}'::jsonb AS known_policy
                FROM exam_operator o JOIN exam e ON e.exam_id=o.exam_id
                WHERE o.exam_id=:exam AND e.organization_id=:org AND o.operator_id>:after
                """+filter+" ORDER BY o.operator_id LIMIT :limit").param("exam",examId).param("org",p.organizationId())
                .param("after",query.afterId()).param("limit",query.limit()+1);
        if(role!=null) statement.param("role",role.name());
        var rows=statement.query((rs,n)->new OperatorRow(rs.getLong("operator_id"),rs.getLong("exam_id"),rs.getString("name"),Role.valueOf(rs.getString("role")),rs.getString("contact"),rs.getBoolean("known_policy"))).list();
        if(rows.isEmpty()) return new CursorPage<>(List.of(),null);
        var assignments=assignments(rows.stream().map(OperatorRow::id).toList());
        validateOwnership(assignments,p.organizationId());
        var views=rows.stream().map(o->{
            var owned=assignments.stream().filter(a->a.operatorId()==o.id()).toList();
            var status=o.knownPolicy() && owned.stream().allMatch(AssignmentRow::knownPolicy) ? PolicyStatus.UNRESTRICTED : PolicyStatus.UNRESOLVED;
            return new View(Long.toString(o.id()),o.name(),o.role(),o.contact(),owned.stream().map(a->Long.toString(a.roomId())).toList(),null,status);
        }).toList();
        return CursorPage.of(views,query,"operators",View::operatorId);
    }

    @Transactional
    Created create(SignullPrincipal subject,long examId,Create input) {
        access.requireOrganization(subject,OPERATOR_MANAGE);
        access.requireExam(subject,examId,OPERATOR_MANAGE);
        var p=access.requireCapability(subject,OPERATOR_MANAGE);
        rejectPeriodRestriction(input.periodIds());
        var rooms=roomIds(input.roomIds());lockRooms(subject,p.organizationId(),rooms);
        long operator=jdbc.sql("""
                INSERT INTO exam_operator(exam_id,name,role,contact) VALUES (:exam,:name,:role,:contact) RETURNING operator_id
                """).param("exam",examId).param("name",input.name()).param("role",input.role().name())
                .param("contact",input.contact(),java.sql.Types.VARCHAR).query(Long.class).single();
        add(operator,rooms,p.organizationId());
        return new Created(Long.toString(operator));
    }

    @Transactional
    Assigned replace(SignullPrincipal subject,long operatorId,AssignmentInput input) {
        access.requireOrganization(subject,OPERATOR_MANAGE);
        var p=access.requireCapability(subject,OPERATOR_MANAGE);
        var operator=jdbc.sql("""
                SELECT o.operator_id,o.exam_id,o.name,o.role,o.contact,o.access_policy_json='{}'::jsonb AS known_policy
                FROM exam_operator o JOIN exam e ON e.exam_id=o.exam_id
                WHERE o.operator_id=:id AND e.organization_id=:org FOR UPDATE OF o
                """).param("id",operatorId).param("org",p.organizationId())
                .query((rs,n)->new OperatorRow(rs.getLong("operator_id"),rs.getLong("exam_id"),rs.getString("name"),Role.valueOf(rs.getString("role")),rs.getString("contact"),rs.getBoolean("known_policy")))
                .optional().orElseThrow(OperatorService::denied);
        access.requireOrganization(subject,OPERATOR_MANAGE);
        access.requireExam(subject,operator.examId(),OPERATOR_MANAGE);
        var enrollment=jdbc.sql("SELECT status FROM exam_proctor_registration WHERE operator_id=:id FOR UPDATE")
                .param("id",operatorId).query(String.class).optional();
        if(enrollment.isPresent() && !enrollment.get().equals("APPROVED"))
            throw new ApiProblem(HttpStatus.CONFLICT,"REGISTRATION_STATE_CONFLICT","승인된 감독관만 고사실 배정을 변경할 수 있습니다.",Map.of());
        rejectPeriodRestriction(input.periodIds());
        var wanted=roomIds(input.roomIds());
        var existing=assignments(List.of(operatorId));
        validateOwnership(existing,p.organizationId());
        if(!operator.knownPolicy() || existing.stream().anyMatch(a->!a.knownPolicy())) throw unresolved("EXISTING_POLICY");
        var existingIds=existing.stream().map(AssignmentRow::roomId).toList();
        var locked=new TreeSet<Long>(wanted);locked.addAll(existingIds);
        lockRooms(subject,p.organizationId(),new ArrayList<>(locked));
        var removed=existingIds.stream().filter(id->!wanted.contains(id)).toList();
        if(!removed.isEmpty()) jdbc.sql("DELETE FROM operator_room WHERE operator_id=:operator AND exam_room_id IN (:rooms)")
                .param("operator",operatorId).param("rooms",removed).update();
        add(operatorId,wanted.stream().filter(id->!existingIds.contains(id)).toList(),p.organizationId());
        return new Assigned(Long.toString(operatorId),wanted.stream().map(String::valueOf).toList(),null,PolicyStatus.UNRESTRICTED);
    }

    private List<AssignmentRow> assignments(List<Long> operators) {
        return jdbc.sql("""
                SELECT a.operator_id,a.exam_room_id,r.organization_id,a.assigned_by,a.validity_json='{}'::jsonb AS known_policy
                FROM operator_room a JOIN exam_room r ON r.exam_room_id=a.exam_room_id
                WHERE a.operator_id IN (:operators) ORDER BY a.operator_id,a.exam_room_id
                """).param("operators",operators).query((rs,n)->new AssignmentRow(rs.getLong("operator_id"),rs.getLong("exam_room_id"),rs.getLong("organization_id"),rs.getLong("assigned_by"),rs.getBoolean("known_policy"))).list();
    }
    private void validateOwnership(List<AssignmentRow> assignments,long organization) {
        if(assignments.stream().anyMatch(a->a.roomOrganization()!=organization || a.assignedBy()!=organization)) throw denied();
    }
    private void lockRooms(SignullPrincipal subject,long organization,List<Long> rooms) {
        if(rooms.isEmpty()) return;
        for(long room:rooms) access.requireRoom(subject,room,OPERATOR_MANAGE);
        var owners=jdbc.sql("SELECT organization_id FROM exam_room WHERE exam_room_id IN (:rooms) ORDER BY exam_room_id FOR UPDATE")
                .param("rooms",rooms).query(Long.class).list();
        if(owners.size()!=rooms.size() || owners.stream().anyMatch(owner->owner!=organization)) throw denied();
    }
    private void add(long operator,List<Long> rooms,long organization) {
        for(long room:rooms) jdbc.sql("INSERT INTO operator_room(operator_id,exam_room_id,assigned_by) VALUES (:operator,:room,:org)")
                .param("operator",operator).param("room",room).param("org",organization).update();
    }
    private List<Long> roomIds(JsonNode value) {
        if(value==null || !value.isArray()) throw ApiProblem.invalid();
        var result=new TreeSet<Long>();
        for(var id:value) {
            if(!id.isTextual()) throw ApiProblem.invalid();
            if(!result.add(ListQuery.id(id.asText()))) throw new ApiProblem(HttpStatus.CONFLICT,"DUPLICATE_ASSIGNMENT","같은 고사실을 중복 배정할 수 없습니다.",Map.of());
        }
        return new ArrayList<>(result);
    }
    private void rejectPeriodRestriction(JsonNode periods) {
        if(periods==null || periods.isNull()) return;
        if(!periods.isArray()) throw ApiProblem.invalid();
        if(!periods.isEmpty()) throw unresolved("PERIOD_RESTRICTION");
    }
    private static ApiProblem unresolved(String policy) { return new ApiProblem(HttpStatus.CONFLICT,"POLICY_UNRESOLVED","아직 정해지지 않은 제한 정책을 적용하거나 해제할 수 없습니다.",Map.of("policy",policy)); }
    private static AccessDeniedException denied() { return new AccessDeniedException("Resource access denied"); }
    private record OperatorRow(long id,long examId,String name,Role role,String contact,boolean knownPolicy) { }
    private record AssignmentRow(long operatorId,long roomId,long roomOrganization,long assignedBy,boolean knownPolicy) { }
}
