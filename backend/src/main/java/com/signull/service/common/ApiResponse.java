package com.signull.service.common;

import jakarta.servlet.http.HttpServletRequest;
import java.time.Instant;

/** API 명세의 성공 envelope입니다. 파일과 204 응답에는 적용하지 않습니다.
 * @param data 기능별 응답
 * @param meta 요청 식별자와 서버 시각
 * @param <T> 응답 데이터 형식
 */
public record ApiResponse<T>(T data, ApiError.Meta meta) {
    /** 현재 요청의 메타데이터를 붙입니다.
     * @param data 기능 응답
     * @param request 현재 HTTP 요청
     * @param <T> 응답 데이터 형식
     * @return 공통 성공 응답
     */
    public static <T> ApiResponse<T> of(T data, HttpServletRequest request) {
        return new ApiResponse<>(data,new ApiError.Meta(RequestIdFilter.requestId(request), Instant.now()));
    }
}
