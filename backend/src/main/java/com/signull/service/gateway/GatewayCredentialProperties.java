package com.signull.service.gateway;

import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Set;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/**
 * 현장 노트북 MQTT 계정 자동 발급(S15P31B104-207)의 브로커 관리 접속과 노트북에 알려 줄 공개 접속 설정입니다.
 * <p>관리자 비밀번호·공개 주소·환경 이름 중 하나라도 비어 있으면 기능이 꺼진 것으로 보고 발급은 503, 만료 정리는 하지 않습니다.
 * 관리자 비밀번호는 문자열 표현에 넣지 않습니다.
 * @param adminUrl dynamic security 관리 접속 주소. 내부망 평문 리스너({@code tcp://mosquitto:1883})만 씁니다
 * @param adminUsername dynamic security 관리자 이름
 * @param adminPassword 관리자 비밀번호, 비어 있으면 기능 꺼짐
 * @param publicHost 노트북이 접속할 브로커 주소, 비어 있으면 기능 꺼짐
 * @param publicPort 노트북이 접속할 브로커 포트
 * @param publicTls 노트북 접속에 TLS를 쓰는지. 서버 브로커는 8883 TLS만 엽니다
 * @param env 토픽 {@code signull/{env}/...}의 환경 이름({@code local}·{@code dev}·{@code prod}), 비어 있으면 기능 꺼짐
 * @param adminTimeout 관리 접속·요청 한 단계의 최대 대기 시간
 * @param sweepInterval 만료 계정 정리 주기
 */
@ConfigurationProperties("signull.gateway-credential")
record GatewayCredentialProperties(@DefaultValue("tcp://mosquitto:1883") String adminUrl,
        @DefaultValue("signull-api") String adminUsername, @DefaultValue("") String adminPassword,
        @DefaultValue("") String publicHost, @DefaultValue("8883") int publicPort, @DefaultValue("true") boolean publicTls,
        @DefaultValue("") String env, @DefaultValue("PT3S") Duration adminTimeout, @DefaultValue("PT60S") Duration sweepInterval) {
    private static final Set<String> ENVS=Set.of("local","dev","prod");

    GatewayCredentialProperties {
        adminUrl=adminUrl==null?"":adminUrl.trim();
        adminUsername=adminUsername==null?"":adminUsername.trim();
        adminPassword=adminPassword==null?"":adminPassword;
        publicHost=publicHost==null?"":publicHost.trim();
        env=env==null?"":env.trim();
        var uri=URI.create(adminUrl);
        if(!List.of("tcp","ssl").contains(uri.getScheme())||uri.getHost()==null||uri.getPort()<1||uri.getUserInfo()!=null)
            throw new IllegalStateException("Gateway credential admin URL must be tcp://host:port or ssl://host:port");
        if(adminUsername.isEmpty()||adminPassword.contains("\n")||adminPassword.contains("\r"))
            throw new IllegalStateException("Gateway credential admin account is invalid");
        if(!publicHost.isEmpty()&&!publicHost.matches("[A-Za-z0-9.-]{1,253}"))
            throw new IllegalStateException("Gateway credential public host must be a bare host name");
        if(publicPort<1||publicPort>65535)throw new IllegalStateException("Gateway credential public port is invalid");
        if(!env.isEmpty()&&!ENVS.contains(env))throw new IllegalStateException("SIGNULL_ENV must be local, dev or prod");
        for(var d:List.of(adminTimeout,sweepInterval))
            if(d==null||d.isNegative()||d.isZero())throw new IllegalStateException("Gateway credential durations must be positive");
    }

    /** 발급·정리에 필요한 값이 모두 있는지 확인합니다.
     * @return 관리자 비밀번호·공개 주소·환경 이름이 모두 있으면 true
     */
    boolean configured() { return !adminPassword.isBlank() && !publicHost.isEmpty() && !env.isEmpty(); }

    @Override public String toString() {
        return "GatewayCredentialProperties[adminUrl="+adminUrl+", adminUsername="+adminUsername+", adminPassword=REDACTED, publicHost="
                +publicHost+", publicPort="+publicPort+", publicTls="+publicTls+", env="+env+", adminTimeout="+adminTimeout+", sweepInterval="+sweepInterval+"]";
    }
}
