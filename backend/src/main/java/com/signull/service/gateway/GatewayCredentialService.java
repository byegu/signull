package com.signull.service.gateway;

import com.signull.service.access.AccessPolicy;
import com.signull.service.access.Permission;
import com.signull.service.auth.AuthProperties;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiProblem;
import com.signull.service.gateway.DynsecAdminClient.DynsecUnavailableException;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.ReentrantLock;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.security.access.AccessDeniedException;
import org.springframework.stereotype.Service;

/**
 * 배정 고사실이 있는 감독관의 현장 노트북에 센서 게이트웨이 MQTT 계정을 발급·갱신하고, 만료 계정을 끕니다 (S15P31B104-207).
 * <p>계정 원본은 mosquitto dynamic security이며 서버 DB에는 남기지 않습니다. 계정 이름은 감독관·기기 키로 정해지고
 * ({@code pr{담당자ID}-{기기 키 앞 8자리}}), 토픽 권한은 브로커 acl_file의 {@code %u} 규칙이 자기 gatewayId 토픽으로 제한합니다.
 * 만료는 로그인 토큰 수명({@code auth.jwt.access-token-ttl})과 같고 textname에 기록합니다.
 * <p>발급과 정리는 이 서버 안에서 하나씩만 실행해, 정리 작업이 방금 갱신한 계정을 옛 목록으로 끄지 않게 합니다.
 * 서버가 여러 대가 되면 이 직렬화가 서버 간에는 적용되지 않습니다.
 * 발급 비밀번호는 응답 본문 외에는 어디에도 남기지 않습니다.
 */
@Service
class GatewayCredentialService {
    private static final Logger log=LoggerFactory.getLogger(GatewayCredentialService.class);
    private static final Set<SignullPrincipal.Role> ISSUER_ROLES=Set.of(SignullPrincipal.Role.PROCTOR,SignullPrincipal.Role.HALLWAY);
    private static final SecureRandom RANDOM=new SecureRandom();
    private final AccessPolicy access;
    private final DynsecAdminClient broker;
    private final GatewayCredentialProperties properties;
    private final Duration ttl;
    private final Clock clock;
    private final ReentrantLock operations=new ReentrantLock(true);

    GatewayCredentialService(AccessPolicy access,DynsecAdminClient broker,GatewayCredentialProperties properties,AuthProperties auth,Clock clock) {
        this.access=access; this.broker=broker; this.properties=properties; this.ttl=auth.jwt().accessTokenTtl(); this.clock=clock;
    }

    /** 감독관·복도 담당자에게 그 고사실 노트북용 게이트웨이 계정을 발급하거나, 이미 있으면 비밀번호·만료를 새로 정합니다.
     * <p>비밀번호를 바꾸면 그 계정의 기존 MQTT 연결은 브로커가 끊습니다.
     * @param subject 인증 주체
     * @param roomId 대상 고사실
     * @param deviceKey 노트북 기기 키(16자리 소문자 hex)
     * @return 노트북이 접속에 쓸 정보와 새 비밀번호
     * @throws AccessDeniedException 감독관·복도 담당자가 아니거나 배정 고사실이 아님
     * @throws ApiProblem 기기 키 형식 오류(400) 또는 브로커 미설정·실패(503)
     */
    GatewayCredential issue(SignullPrincipal subject,long roomId,String deviceKey) {
        var current=access.requireCapability(subject,Permission.ROOM_READ);
        if(current.type()!=SignullPrincipal.Type.OPERATOR||!ISSUER_ROLES.contains(current.role()))
            throw new AccessDeniedException("Gateway credentials are issued to assigned proctors only");
        access.requireRoom(subject,roomId,Permission.ROOM_READ);
        if(deviceKey==null||!DynsecCommands.DEVICE_KEY.matcher(deviceKey).matches())throw ApiProblem.invalid();
        if(!properties.configured())throw unavailable();
        String gatewayId=DynsecCommands.gatewayId(current.subjectId(),deviceKey);
        String password=newPassword();
        Instant expiresAt=clock.instant().plus(ttl).truncatedTo(ChronoUnit.SECONDS);
        String textname=DynsecCommands.textname(expiresAt,roomId);
        lock();
        try {
            var created=broker.execute(List.of(DynsecCommands.createClient(gatewayId,password,textname))).get(0);
            String error=DynsecCommands.error(created);
            if(DynsecCommands.ALREADY_EXISTS.equals(error)) {
                for(var r:broker.execute(DynsecCommands.refreshClient(gatewayId,password,textname)))
                    if(DynsecCommands.error(r)!=null)throw new DynsecUnavailableException("refresh failed: "+r.path("command").asText()+" "+DynsecCommands.error(r));
            } else if(error!=null) throw new DynsecUnavailableException("create failed: "+error);
        } catch(DynsecUnavailableException e) {
            log.warn("Gateway credential issue failed gatewayId={} reason={}",gatewayId,e.getMessage());
            throw unavailable();
        } finally { operations.unlock(); }
        log.info("Gateway credential issued gatewayId={} roomId={} expiresAt={}",gatewayId,roomId,expiresAt);
        return new GatewayCredential(properties.publicHost(),properties.publicPort(),properties.publicTls(),properties.env(),
                gatewayId,gatewayId,password,expiresAt);
    }

    /** 만료된 자동 발급 계정을 끕니다. 이름 규칙에 맞지 않는 계정은 건드리지 않고, 설정이 비어 있으면 아무것도 하지 않습니다.
     * @return 끈 계정 수
     */
    int sweepExpired() {
        if(!properties.configured())return 0;
        try { lock(); } catch(ApiProblem busy) { return 0; }
        try {
            var expired=DynsecCommands.expiredAutoAccounts(broker.execute(List.of(DynsecCommands.listClients())).get(0),clock.instant());
            if(expired.isEmpty())return 0;
            var results=broker.execute(expired.stream().map(DynsecCommands::disableClient).toList());
            int disabled=0;
            for(int i=0;i<results.size();i++) {
                String error=DynsecCommands.error(results.get(i));
                if(error==null)disabled++;
                else log.warn("Gateway credential disable failed gatewayId={} error={}",expired.get(i),error);
            }
            if(disabled>0)log.info("Disabled {} expired gateway credential(s)",disabled);
            return disabled;
        } catch(DynsecUnavailableException e) {
            log.warn("Gateway credential sweep skipped reason={}",e.getMessage());
            return 0;
        } finally { operations.unlock(); }
    }

    @Scheduled(initialDelayString="${signull.gateway-credential.sweep-interval:PT60S}",fixedDelayString="${signull.gateway-credential.sweep-interval:PT60S}")
    void scheduledSweep() { sweepExpired(); }

    private void lock() {
        try {
            if(operations.tryLock(properties.adminTimeout().toMillis()*4,TimeUnit.MILLISECONDS))return;
        } catch(InterruptedException e) { Thread.currentThread().interrupt(); }
        throw unavailable();
    }

    private static String newPassword() {
        var b=new byte[32]; RANDOM.nextBytes(b);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(b);
    }

    private static ApiProblem unavailable() {
        return new ApiProblem(HttpStatus.SERVICE_UNAVAILABLE,"MQTT_CREDENTIAL_UNAVAILABLE","관측 전송 계정을 지금 발급할 수 없습니다. 잠시 후 다시 시도해 주세요.",Map.of());
    }

    /** 노트북에 돌려줄 접속 정보입니다. 문자열 표현에 비밀번호를 넣지 않습니다.
     * @param host 브로커 공개 주소
     * @param port 브로커 공개 포트
     * @param tls TLS 사용 여부
     * @param env 토픽의 환경 이름
     * @param gatewayId 게이트웨이 ID(토픽 경로)
     * @param username MQTT 사용자 이름, gatewayId와 같음
     * @param password 새 MQTT 비밀번호, 이 응답 외에는 저장하지 않음
     * @param expiresAt 계정 만료 시각
     */
    record GatewayCredential(String host,int port,boolean tls,String env,String gatewayId,String username,String password,Instant expiresAt) {
        @Override public String toString() {
            return "GatewayCredential[host="+host+", port="+port+", tls="+tls+", env="+env+", gatewayId="+gatewayId+", password=REDACTED, expiresAt="+expiresAt+"]";
        }
    }
}
