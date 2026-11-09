package com.signull.service.session;

import static com.signull.service.access.Permission.PREPARATION_WRITE;
import static com.signull.service.common.BoundaryInput.*;
import com.signull.service.access.AccessPolicy;
import com.signull.service.auth.*;
import java.util.UUID;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 사전 탐지 테스트의 인증·배정·입력을 검사하며 실교시 시작/종료 구현은 재사용하거나 우회 호출하지 않습니다. */
@Service
public class DetectionTestService {
    private final AccessPolicy access;
    private final AuthStore auth;
    DetectionTestService(AccessPolicy access,AuthStore auth) {this.access=access;this.auth=auth;}
    @Transactional(readOnly=true)
    DetectionTestModels.Accepted start(SignullPrincipal subject,long sessionId,DetectionTestModels.Command input) {
        var principal=authorize(subject,sessionId);return executeStart(principal,sessionId,command(input.commandId()));
    }
    @Transactional(readOnly=true)
    DetectionTestModels.Accepted stop(SignullPrincipal subject,long sessionId,DetectionTestModels.Command input) {
        var principal=authorize(subject,sessionId);return executeStop(principal,sessionId,command(input.commandId()));
    }
    /** 구현 지점: 테스트 상태 저장·실교시와 센서 점유 충돌·명령 접수/ACK·결과 분리를 먼저 결정합니다. */
    DetectionTestModels.Accepted executeStart(SignullPrincipal principal,long sessionId,UUID commandId) {throw pending("TEST-01");}
    /** 구현 지점: 테스트 명령에만 작용하는 중단 및 늦은 결과 처리가 필요합니다. */
    DetectionTestModels.Accepted executeStop(SignullPrincipal principal,long sessionId,UUID commandId) {throw pending("TEST-02");}
    private SignullPrincipal authorize(SignullPrincipal subject,long sessionId) {
        var principal=access.requireCapability(subject,PREPARATION_WRITE);auth.scope(principal);
        access.requireSession(principal,sessionId,PREPARATION_WRITE);return principal;
    }
}
