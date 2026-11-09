package com.signull.service.sensor;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;
import java.util.List;
import java.util.UUID;

/** 센서 제어 입력과 후속 구현의 반환 틀입니다. 성공 DTO 세부 의미는 인수 문서의 미정 항목을 따릅니다. */
final class SensorOperationModels {
    private SensorOperationModels() { }
    record Identify(@NotNull JsonNode commandId) { }
    record Replace(@NotNull JsonNode oldNodeId,@NotNull JsonNode newNodeId,@NotNull JsonNode reason,@NotNull JsonNode expectedVersion) { }
    record Exclude(@NotNull JsonNode nodeId,@NotNull JsonNode reason,@NotNull JsonNode expectedVersion) { }
    record Replacement(long oldNodeId,long newNodeId,String reason,int expectedVersion) { }
    record Exclusion(long nodeId,String reason,int expectedVersion) { }
    record Identification(String nodeId,UUID commandId,String state) { }
    record Changed(String sessionId,int version,List<String> warnings,boolean requiresPreparation) { }
}
