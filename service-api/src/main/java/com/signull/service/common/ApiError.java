package com.signull.service.common;

import java.time.Instant;
import java.util.Map;
import jakarta.servlet.http.HttpServletRequest;

/**
 * API 명세의 오류와 요청 메타데이터를 함께 전달하는 공통 응답입니다.
 * <p>보안 필터와 MVC 예외 처리에서 같은 형식을 사용하며 내부 예외 원문은 포함하지 않습니다.
 * @param error 클라이언트가 분기할 코드와 안전하게 공개할 오류 정보
 * @param meta 요청 식별자와 서버 응답 시각
 */
public record ApiError(ErrorDetail error, Meta meta) {
    /**
     * 클라이언트에 공개하는 오류 정보입니다.
     * @param code 문구와 별도로 유지하는 오류 코드
     * @param message 사용자 안내 문구
     * @param details 경로 등 추가 오류 정보
     */
    public record ErrorDetail(String code, String message, Map<String, Object> details) { }
    /**
     * 서버에서 생성한 요청 식별자와 UTC 시각입니다.
     * @param requestId 응답 헤더와 동일한 요청 UUID
     * @param serverTime 응답 생성 시각
     */
    public record Meta(String requestId, Instant serverTime) { }

    /**
     * 현재 요청의 식별자를 보존하여 오류 응답을 만듭니다.
     * @param code 오류 코드
     * @param message 내부 세부 정보를 제외한 안내 문구
     * @param request 오류가 발생한 HTTP 요청
     * @return API 명세의 error·meta 형식 응답
     */
    public static ApiError of(String code, String message, HttpServletRequest request) {
        return new ApiError(new ErrorDetail(code, message, Map.of("path", request.getRequestURI())),
                new Meta(RequestIdFilter.requestId(request), Instant.now()));
    }
}
