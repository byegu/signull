package com.signull.service.auth;

import java.security.Principal;

/**
 * 서명 검증 후 현재 DB에서 읽은 인증 주체입니다. 클라이언트가 주장한 역할·기관을 보관하지 않습니다.
 * @param type 기관 계정과 시험 담당자의 구분
 * @param subjectId 해당 주체 테이블의 ID
 * @param organizationId 실제 소유 기관
 * @param examId 담당 시험, 기관 계정은 null
 * @param role 현재 DB 역할
 * @param displayName 현재 DB 표시명
 */
public record SignullPrincipal(Type type, long subjectId, long organizationId, Long examId,
                               Role role, String displayName) implements Principal {
    /** 자격을 조회할 테이블의 구분입니다. */
    public enum Type {
        /** 기관 계정. */ ORG,
        /** 시험 담당자. 접속 자격 발급 방식은 미정입니다. */ OPERATOR
    }
    /** 서버 계약의 역할이며 화면 한글 label과 구분합니다. */
    public enum Role {
        /** 기관 자원 관리. */ ORG,
        /** 배정 시험의 본부 운영. */ HQ,
        /** 배정 고사실 모니터링·전달. */ HALLWAY,
        /** 배정 고사실 사전 준비. */ PROCTOR,
        /** 승인 대기. 내 정보 외 업무 권한 없음. DB 역할로 저장하지 않음. */ PENDING_PROCTOR
    }
    @Override public String getName() { return type + ":" + subjectId; }
}
