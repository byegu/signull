package com.signull.service.common;

import jakarta.servlet.http.HttpServletRequest;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.context.request.async.AsyncRequestNotUsableException;
import org.springframework.web.ErrorResponse;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.servlet.resource.NoResourceFoundException;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.access.AccessDeniedException;

/**
 * MVC 요청에서 발생한 예외를 공통 오류 응답으로 변환합니다.
 * <p>요청·참조 충돌과 내부 장애를 구분하고 프레임워크의 HTTP 오류 상태를 유지합니다.
 * 예상하지 못한 예외 원문은 요청 ID와 함께 서버 로그에만 남깁니다.
 */
@RestControllerAdvice
public class ApiExceptionHandler {
    private static final Logger log = LoggerFactory.getLogger(ApiExceptionHandler.class);

    @ExceptionHandler(ApiProblem.class)
    ResponseEntity<ApiError> business(ApiProblem exception,HttpServletRequest request) {
        var base=ApiError.of(exception.code(),exception.getMessage(),request);
        return ResponseEntity.status(exception.status()).body(new ApiError(
                new ApiError.ErrorDetail(exception.code(),exception.getMessage(),exception.details()),base.meta()));
    }

    @ExceptionHandler(AuthenticationException.class)
    ResponseEntity<ApiError> authentication(AuthenticationException exception, HttpServletRequest request) {
        return error(HttpStatus.UNAUTHORIZED,"AUTH_REQUIRED","인증 정보를 확인해 주세요.",request);
    }

    @ExceptionHandler(AccessDeniedException.class)
    ResponseEntity<ApiError> forbidden(AccessDeniedException exception, HttpServletRequest request) {
        return error(HttpStatus.FORBIDDEN,"ACCESS_DENIED","접근 권한이 없습니다.",request);
    }

    @ExceptionHandler({MethodArgumentNotValidException.class, HttpMessageNotReadableException.class,org.springframework.beans.TypeMismatchException.class})
    ResponseEntity<ApiError> invalidRequest(Exception exception, HttpServletRequest request) {
        return error(HttpStatus.BAD_REQUEST, "INVALID_REQUEST", "요청 내용을 확인해 주세요.", request);
    }

    @ExceptionHandler(DataIntegrityViolationException.class)
    ResponseEntity<ApiError> conflict(DataIntegrityViolationException exception, HttpServletRequest request) {
        return error(HttpStatus.CONFLICT, "DATA_CONFLICT", "데이터가 중복되거나 참조 조건을 만족하지 않습니다.", request);
    }

    @ExceptionHandler(NoResourceFoundException.class)
    ResponseEntity<ApiError> notFound(NoResourceFoundException exception, HttpServletRequest request) {
        return error(HttpStatus.NOT_FOUND, "RESOURCE_NOT_FOUND", "요청한 경로를 찾을 수 없습니다.", request);
    }

    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<ApiError> responseStatus(ResponseStatusException exception, HttpServletRequest request) {
        String code=exception.getStatusCode().value()==400 ? "INVALID_REQUEST" : "REQUEST_FAILED";
        return ResponseEntity.status(exception.getStatusCode()).body(ApiError.of(code, "요청을 처리할 수 없습니다.", request));
    }

    /**
     * 클라이언트가 연결을 끊어 더 쓸 수 없는 비동기 응답(SSE 등)입니다. 이미 {@code text/event-stream}으로 커밋된 응답에
     * 오류 본문을 쓰려 하면 변환기가 없어 경고만 남으므로, 본문 없이 처리를 끝냅니다(Spring 기본 처리와 같음).
     * @param exception 끊긴 연결 예외. 정상적인 연결 종료라 오류 로그를 남기지 않습니다
     */
    @ExceptionHandler(AsyncRequestNotUsableException.class)
    void clientGone(AsyncRequestNotUsableException exception) { }

    @ExceptionHandler(Exception.class)
    ResponseEntity<ApiError> unexpected(Exception exception, HttpServletRequest request) {
        if (exception instanceof ErrorResponse frameworkError) {
            return ResponseEntity.status(frameworkError.getStatusCode())
                    .headers(frameworkError.getHeaders())
                    .body(ApiError.of("REQUEST_FAILED", "요청 형식과 경로를 확인해 주세요.", request));
        }
        log.error("Unhandled request error [{}]: {} {}", RequestIdFilter.requestId(request), request.getMethod(), request.getRequestURI(), exception);
        return error(HttpStatus.INTERNAL_SERVER_ERROR, "INTERNAL_ERROR", "요청 처리 중 오류가 발생했습니다.", request);
    }

    private ResponseEntity<ApiError> error(HttpStatus status, String code, String message, HttpServletRequest request) {
        return ResponseEntity.status(status).body(ApiError.of(code, message, request));
    }
}
