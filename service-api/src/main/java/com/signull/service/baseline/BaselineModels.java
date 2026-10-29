package com.signull.service.baseline;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.NotNull;
import java.time.Instant;
import java.util.List;

/** 기준선 요청 접수와 미산출 결과를 분리하는 HTTP 모델입니다. 접수 정보는 실제 측정 결과가 아닙니다. */
final class BaselineModels {
    private BaselineModels() { }
    record Measure(@NotNull JsonNode phase,@NotNull JsonNode commandId,@NotNull JsonNode expectedVersion) { }
    record Accepted(String measurementId,String commandId,String phase,String status,String dispatchStatus,
                    Instant requestedAt,int version,int requestedLayoutVersion,boolean comparisonPerformed,String comparisonMeasurementId) { }
    record Phase(String phase,Accepted latestRequest) { }
    record View(String sessionId,int version,List<Phase> phases,JsonNode baseline,String resultStatus,
                JsonNode signals,Integer unresolvedCount,Integer configVersion,Boolean valid) { }
}
