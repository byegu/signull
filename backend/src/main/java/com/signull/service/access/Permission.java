package com.signull.service.access;

import static com.signull.service.auth.SignullPrincipal.Role.*;

import com.signull.service.auth.SignullPrincipal;
import java.util.Arrays;
import java.util.List;
import java.util.Set;

/** 역할의 기능 범위입니다. 이 허용 여부에 더해 DB 자원 범위를 반드시 검사해야 합니다. */
public enum Permission {
    /** 기관·담당자의 시험 정보 조회. */ EXAM_READ(ORG,HQ,HALLWAY,PROCTOR),
    /** 기관의 시험 생성·관리. */ EXAM_MANAGE(ORG),
    /** 기관의 교시별 세션 초안 생성. */ SESSION_CREATE(ORG),
    /** 실제 배정·준비 범위 내 세션 상세 조회. */ SESSION_READ(ORG,HQ,HALLWAY,PROCTOR),
    /** 기관 및 본부의 담당자 조회. */ OPERATOR_READ(ORG,HQ),
    /** 기관의 담당자 등록·배정. */ OPERATOR_MANAGE(ORG),
    /** 고사실 목록 조회. 실제 목록은 현재 범위로 필터링해야 합니다. */ ROOM_LIST(ORG,HQ,PROCTOR),
    /** 등록 수신 센서 조회. 기관 재고와 담당 고사실 범위를 추가 확인합니다. */ SENSOR_READ(ORG,HQ,PROCTOR),
    /** 배정 범위 내 고사실 상세 조회. */ ROOM_READ(ORG,HQ,HALLWAY,PROCTOR),
    /** 배치·수신 노드·기준선 사전 준비. */ PREPARATION_WRITE(ORG,HQ,PROCTOR),
    /** 기관 본부의 교시 시작·종료. 기존 HQ 담당자도 호환합니다. */ PERIOD_CONTROL(ORG,HQ),
    /** 기관 본부·복도의 실시간 모니터링. */ DASHBOARD_READ(ORG,HQ,HALLWAY),
    /** 기관 본부·복도·배정 감독관의 의심 사건 조회. */ EVENT_READ(ORG,HQ,HALLWAY,PROCTOR),
    /** 기관 본부·복도의 확인·전달·결과 기록, 배정 감독관의 사건 확인(PROCTOR_ACK만). */ ACTION_WRITE(ORG,HQ,HALLWAY,PROCTOR),
    /** 기관·본부·배정 복도의 종료 보고서 조회. */ REPORT_READ(ORG,HQ,HALLWAY),
    /** 기관 본부의 종료 보고서 생성·개정. 기존 HQ 담당자도 호환합니다. */ REPORT_CREATE(ORG,HQ);

    private final Set<SignullPrincipal.Role> roles;
    Permission(SignullPrincipal.Role... roles) { this.roles=Set.of(roles); }
    /** 역할이 기능을 가질 수 있는지 확인합니다.
     * @param role 현재 DB 역할
     * @return 역할의 기능 허용 여부, 자원 범위 검증 결과는 아님
     */
    public boolean allows(SignullPrincipal.Role role) { return roles.contains(role); }
    /** 화면에 전달할 역할별 기능 코드를 반환합니다.
     * @param role 현재 역할
     * @return 자원별 추가 검증이 필요한 기능 코드 목록
     */
    public static List<String> namesFor(SignullPrincipal.Role role) {
        return Arrays.stream(values()).filter(permission -> permission.allows(role)).map(Enum::name).toList();
    }
}
