package com.signull.service.control;

import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.common.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;

/**
 * 현장 수집기(노트북)가 센서 연결 상태를 올리는 경로입니다. 분석 서비스와 같은 전용 키로만 접근합니다.
 * <p>노트북은 서버 밖에 있어 nginx 가 여는 {@code /api/} 아래에 두지만, 사용자 JWT 체인이 아닌 내부 서비스 체인이 처리합니다.
 */
@RestController
class InternalSensorController {
    static final String HEARTBEATS="/api/v1/collector/sensor-heartbeats";
    /** 분석 서버가 MQTT 로 받은 게이트웨이 묶음을 넘기는 경로(S15P31B104-23). 서버 내부망 전용이라 /internal 아래에 둔다 */
    static final String BATCHES="/internal/v1/sensor-batches";
    private final SensorHeartbeatService service;private final SensorIngestService ingest;
    InternalSensorController(SensorHeartbeatService service,SensorIngestService ingest){this.service=service;this.ingest=ingest;}
    @PutMapping(HEARTBEATS)
    ResponseEntity<?> heartbeats(@RequestBody JsonNode body,HttpServletRequest request){
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(service.report(body),request));
    }
    @PutMapping(BATCHES)
    ResponseEntity<?> batches(@RequestBody JsonNode body,HttpServletRequest request){
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(ingest.ingest(body),request));
    }
}
