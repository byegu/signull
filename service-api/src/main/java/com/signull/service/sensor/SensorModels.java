package com.signull.service.sensor;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.*;
import java.time.Instant;

/** 등록 수신 노드의 설치 초안 계약입니다. 관측 기기나 세션 확정 구성을 뜻하지 않습니다. */
final class SensorModels {
    private SensorModels() { }
    record Save(@NotNull JsonNode roomId,@NotBlank @Size(max=30) String label,@NotNull JsonNode placement) { }
    record View(String nodeId,String nodeUid,String label,String status,Instant heartbeatAt,Instant observedAt,
                Instant lastSeenAt,String roomId,JsonNode placement,JsonNode capabilities) { }
}
