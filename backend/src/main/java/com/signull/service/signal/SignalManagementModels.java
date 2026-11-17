package com.signull.service.signal;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;
import java.time.Instant;

/** 수동 허용 기록 입력·응답입니다. 원시 관측이나 검증되지 않은 결과를 만들지 않습니다. */
final class SignalManagementModels {
    private SignalManagementModels() { }
    record Register(@NotNull JsonNode signalKey,@NotNull JsonNode signalType,@NotNull JsonNode label,@NotNull JsonNode reason) { }
    record Device(String allowedDeviceId,String sessionId,String scope,String signalKey,String signalType,String label,String reason,Instant registeredAt,Instant revokedAt) { }
    record Revoked(String allowedDeviceId,String sessionId,String scope,Instant revokedAt,int version) {
        static Revoked of(Device device,int version) {return new Revoked(device.allowedDeviceId(),device.sessionId(),device.scope(),device.revokedAt(),version);}
    }
    record Changed(String allowedDeviceId,String sessionId,String scope,String signalKey,String signalType,String label,String reason,Instant registeredAt,Instant revokedAt,int version) {
        static Changed of(Device device,int version) {
            return new Changed(device.allowedDeviceId(),device.sessionId(),device.scope(),device.signalKey(),device.signalType(),device.label(),device.reason(),device.registeredAt(),device.revokedAt(),version);
        }
    }
}
