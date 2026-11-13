package com.signull.service.gateway;

import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;

/**
 * Docker 없이 직접 띄운 mosquitto 2.0.x 로 같은 시나리오를 확인합니다. {@code SIGNULL_TEST_MQTT_URL}(예: {@code tcp://127.0.0.1:1903})이
 * 있을 때만 실행합니다. 브로커 준비는 {@link GatewayCredentialBrokerScenarios}와 {@code src/test/resources/mosquitto/} 를 따릅니다.
 */
@EnabledIfEnvironmentVariable(named="SIGNULL_TEST_MQTT_URL",matches="(tcp|ssl)://.+")
class GatewayCredentialLocalBrokerTest extends GatewayCredentialBrokerScenarios {
    @Override String brokerUrl() { return System.getenv("SIGNULL_TEST_MQTT_URL"); }
}
