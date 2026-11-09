package com.signull.service.sensor;

import static com.signull.service.access.Permission.PREPARATION_WRITE;
import static com.signull.service.common.BoundaryInput.*;
import static com.signull.service.sensor.SensorOperationModels.*;

import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import com.signull.service.common.ApiProblem;
import java.util.Objects;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 센서 명령의 현재 소유권·배정 및 입력을 검증합니다. 장비 명령이나 DB 갱신은 수행하지 않습니다. */
@Service
public class SensorOperationService {
    private final AccessPolicy access;
    private final AuthStore auth;
    private final JdbcClient jdbc;
    SensorOperationService(AccessPolicy access,AuthStore auth,JdbcClient jdbc) {this.access=access;this.auth=auth;this.jdbc=jdbc;}

    @Transactional(readOnly=true)
    Identification identify(SignullPrincipal subject,long nodeId,Identify input) {
        var principal=current(subject);
        requireNode(principal,nodeId);
        return executeIdentify(principal,nodeId,command(input.commandId()));
    }
    @Transactional(readOnly=true)
    Changed replace(SignullPrincipal subject,long sessionId,Replace input) {
        var principal=current(subject);access.requireSession(principal,sessionId,PREPARATION_WRITE);
        var request=new Replacement(id(input.oldNodeId()),id(input.newNodeId()),text(input.reason(),4000),version(input.expectedVersion()));
        if(request.oldNodeId()==request.newNodeId()) throw ApiProblem.invalid();
        requireSessionNode(principal,sessionId,request.oldNodeId());requireNode(principal,request.newNodeId());
        return executeReplacement(principal,sessionId,request);
    }
    @Transactional(readOnly=true)
    Changed exclude(SignullPrincipal subject,long sessionId,Exclude input) {
        var principal=current(subject);access.requireSession(principal,sessionId,PREPARATION_WRITE);
        var request=new Exclusion(id(input.nodeId()),text(input.reason(),4000),version(input.expectedVersion()));
        requireSessionNode(principal,sessionId,request.nodeId());
        return executeExclusion(principal,sessionId,request);
    }

    /** 구현 지점: LED 지원 확인·명령 영속 접수·전송·ACK 계약을 추가하고 readOnly 트랜잭션도 조정해야 합니다. */
    Identification executeIdentify(SignullPrincipal principal,long nodeId,UUID commandId) {throw pending("SENSOR-03");}
    /** 구현 지점: 잠금 후 재인가·버전 비교·세션 구성/기준선 무효화·점유 정책을 적용해야 합니다. */
    Changed executeReplacement(SignullPrincipal principal,long sessionId,Replacement input) {throw pending("SENSOR-04");}
    /** 구현 지점: 최소 센서 수·제외 정책·재준비/진행 중 허용 여부 결정 전까지 상태를 바꾸지 않습니다. */
    Changed executeExclusion(SignullPrincipal principal,long sessionId,Exclusion input) {throw pending("SENSOR-05");}

    private SignullPrincipal current(SignullPrincipal subject) {
        var principal=access.requireCapability(subject,PREPARATION_WRITE);auth.scope(principal);return principal;
    }
    private Long requireNode(SignullPrincipal principal,long nodeId) {
        var node=jdbc.sql("SELECT organization_id,exam_room_id FROM sensor_node WHERE sensor_node_id=:id").param("id",nodeId)
                .query((r,n)->new Node(r.getLong("organization_id"),r.getObject("exam_room_id",Long.class))).optional().orElseThrow(SensorOperationService::denied);
        if(node.organizationId()!=principal.organizationId()) throw denied();
        if(node.roomId()==null) {if(principal.type()!=SignullPrincipal.Type.ORG) throw denied();}
        else access.requireRoom(principal,node.roomId(),PREPARATION_WRITE);
        return node.roomId();
    }
    private void requireSessionNode(SignullPrincipal principal,long sessionId,long nodeId) {
        Long room=requireNode(principal,nodeId);
        long sessionRoom=jdbc.sql("SELECT exam_room_id FROM exam_room_session WHERE session_id=:id").param("id",sessionId).query(Long.class).single();
        if(!Objects.equals(room,sessionRoom)) throw denied();
    }
    private static AccessDeniedException denied() {return new AccessDeniedException("Sensor operation access denied");}
    private record Node(long organizationId,Long roomId) { }
}
