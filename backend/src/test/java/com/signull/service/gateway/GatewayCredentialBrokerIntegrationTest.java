package com.signull.service.gateway;

import java.nio.file.Path;
import org.junit.jupiter.api.Tag;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.utility.MountableFile;

/**
 * 공식 eclipse-mosquitto:2 이미지에서 dynamic security 계정 발급·갱신·만료 정리를 확인합니다 (S15P31B104-207).
 * <p>ACL 은 서버와 같은 {@code infra/mosquitto/acl.server} 를 그대로 씁니다. dynsec 파일·비밀번호 파일의 비밀번호는 시험 전용입니다.
 */
@Tag("integration") @Testcontainers
class GatewayCredentialBrokerIntegrationTest extends GatewayCredentialBrokerScenarios {
    @Container static final GenericContainer<?> MQ=new GenericContainer<>("eclipse-mosquitto:2")
        .withCopyFileToContainer(MountableFile.forClasspathResource("mosquitto/mosquitto.conf",0644),"/mosquitto/config/mosquitto.conf")
        .withCopyFileToContainer(MountableFile.forHostPath(Path.of("..","infra","mosquitto","acl.server"),0644),"/mosquitto/config/acl")
        .withCopyFileToContainer(MountableFile.forClasspathResource("mosquitto/passwd",0644),"/mosquitto/config/passwd")
        // 브로커가 이 파일을 고쳐 쓰므로 쓰기 가능하게 복사한다
        .withCopyFileToContainer(MountableFile.forClasspathResource("mosquitto/dynamic-security.json",0666),"/mosquitto/data/dynamic-security.json")
        .withExposedPorts(1883)
        .waitingFor(Wait.forLogMessage(".*mosquitto version .* running.*",1));

    @Override String brokerUrl() { return "tcp://"+MQ.getHost()+":"+MQ.getMappedPort(1883); }
}
