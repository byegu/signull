package com.signull.service.auth;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/** 시험 초대·개인 코드 수명과 시험별 누적 가입 한도를 환경별로 제한합니다.
 * @param invitationTtl 공용 초대 수명
 * @param credentialTtl 개인 코드 수명
 * @param maxRegistrations 시험별 해제자를 포함한 최대 등록 수
 */
@ConfigurationProperties("signull.proctor")
public record ExamProctorProperties(Duration invitationTtl, Duration credentialTtl, int maxRegistrations) {
    /** 잘못된 수명이나 한도로 인증 기능이 기동되지 않도록 설정 바인딩 시 검증합니다.
     * @param invitationTtl 공용 초대 수명
     * @param credentialTtl 개인 코드 수명
     * @param maxRegistrations 시험별 누적 등록 한도
     */
    public ExamProctorProperties {
        if (invitationTtl == null || invitationTtl.toSeconds() < 1 || credentialTtl == null
                || credentialTtl.toSeconds() < 1 || maxRegistrations < 1) {
            throw new IllegalArgumentException("Proctor durations and registration limit must be positive");
        }
    }
}
