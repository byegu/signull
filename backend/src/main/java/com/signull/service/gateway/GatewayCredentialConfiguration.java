package com.signull.service.gateway;

import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Configuration;
import org.springframework.scheduling.annotation.EnableScheduling;

/** 게이트웨이 계정 발급 설정을 등록하고 만료 정리 주기 작업을 켭니다. */
@Configuration @EnableScheduling @EnableConfigurationProperties(GatewayCredentialProperties.class)
class GatewayCredentialConfiguration { }
