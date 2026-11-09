package com.signull.service.auth;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

/** 운영 주입값과 개발 예시값을 분리하는 인증 설정입니다. 비밀키는 문자열 표현에도 노출하지 않습니다.
 * @param jwt 서명·대상·만료 설정
 * @param login 단일 서버의 로그인 시도 제한
 */
@Validated
@ConfigurationProperties("auth")
public record AuthProperties(@Valid @NotNull Jwt jwt, @Valid @NotNull Login login) {
    /** JWT 설정입니다. 운영 키와 만료시간은 배포 환경에서 지정해야 합니다.
     * @param secretBase64 Base64 서명키, dev에서 비어 있으면 매 기동 새 키 생성
     * @param issuer 발급자
     * @param audience 수신 대상
     * @param accessTokenTtl 접근 토큰 수명, 갱신 정책은 별도 미정
     */
    public record Jwt(String secretBase64, @NotBlank String issuer, @NotBlank String audience,
                      @NotNull Duration accessTokenTtl) {
        @Override public String toString() { return "Jwt[secretBase64=REDACTED, issuer=" + issuer + ", audience=" + audience + "]"; }
    }
    /** 환경별로 조정하는 단일 인스턴스 제한입니다.
     * @param maxAttempts IP별 구간 내 허용 시도 수
     * @param window 집계 시간 구간
     */
    public record Login(@Min(1) int maxAttempts, @NotNull Duration window) { }
}
