package com.signull.service;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.autoconfigure.security.servlet.UserDetailsServiceAutoConfiguration;

/**
 * 기관·시험 운영을 담당하는 서비스 서버의 진입점입니다.
 * <p>인증 기능을 구현하기 전에는 자동 임시 사용자를 만들지 않으며,
 * 업무 경로의 공개 범위는 보안 설정에서 제한합니다.
 */
@SpringBootApplication(exclude = UserDetailsServiceAutoConfiguration.class)
public class SignullApplication {
    /**
     * Spring Boot 애플리케이션을 시작합니다.
     * @param args 프로필·포트 등 Spring Boot 실행 인자
     */
    public static void main(String[] args) {
        SpringApplication.run(SignullApplication.class, args);
    }
}
