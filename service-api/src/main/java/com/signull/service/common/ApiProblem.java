package com.signull.service.common;

import java.util.Map;
import org.springframework.http.HttpStatus;

/** 검증·충돌의 안전한 업무 코드와 공개 가능한 추가 정보만 전달합니다. */
public final class ApiProblem extends RuntimeException {
    /** 예외 처리기에서 사용할 HTTP 상태입니다. */
    private final HttpStatus status;
    /** 문구와 분리된 클라이언트 분기 코드입니다. */
    private final String code;
    /** 비밀값을 포함하지 않는 공개 세부 정보입니다. */
    private final Map<String,Object> details;

    /** 업무 실패를 구성합니다.
     * @param status HTTP 상태
     * @param code 클라이언트 분기 코드
     * @param message 안전한 안내 문구
     * @param details 공개 가능한 세부 정보
     */
    public ApiProblem(HttpStatus status,String code,String message,Map<String,Object> details) {
        super(message); this.status=status; this.code=code; this.details=Map.copyOf(details);
    }
    /** HTTP 응답 상태를 제공합니다.
     * @return HTTP 상태
     */ public HttpStatus status() { return status; }
    /** 안내 문구와 별개인 실패 코드를 제공합니다.
     * @return 업무 코드
     */ public String code() { return code; }
    /** 오류 응답에 공개할 정보만 제공합니다.
     * @return 공개 세부 정보
     */ public Map<String,Object> details() { return details; }
    /** 공통 입력 검증 실패를 구성합니다.
     * @return 공통 입력 오류
     */
    public static ApiProblem invalid() { return new ApiProblem(HttpStatus.BAD_REQUEST,"INVALID_REQUEST","요청 내용을 확인해 주세요.",Map.of()); }
}
