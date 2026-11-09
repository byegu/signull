package com.signull.service.control;
import com.fasterxml.jackson.databind.JsonNode;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
/** 사용자 JWT와 분리된 분석 서비스 전용 계약입니다. 비밀키는 별도 보안 체인에서 검증합니다. */
@RestController @RequestMapping("/internal/v1/sessions/{sessionId}")
class InternalControlController {
    private final PreparationEvidenceService preparation;private final LifecycleService lifecycle;
    InternalControlController(PreparationEvidenceService preparation,LifecycleService lifecycle){this.preparation=preparation;this.lifecycle=lifecycle;}
    @GetMapping("/preparation-context")
    ResponseEntity<?> context(@PathVariable String sessionId,HttpServletRequest request){return response(preparation.context(ListQuery.id(sessionId)),request);}
    @PutMapping("/preparation-evidence")
    ResponseEntity<?> evidence(@PathVariable String sessionId,@RequestBody JsonNode body,HttpServletRequest request){object(body);return response(preparation.evidence(ListQuery.id(sessionId),body),request);}
    @PutMapping("/commands/{commandId}/result")
    ResponseEntity<?> result(@PathVariable String sessionId,@PathVariable String commandId,@RequestBody JsonNode body,HttpServletRequest request){object(body);return response(lifecycle.result(ListQuery.id(sessionId),commandId,body),request);}
    private void object(JsonNode n){if(n==null||!n.isObject())throw ApiProblem.invalid();}
    private ResponseEntity<?> response(JsonNode data,HttpServletRequest request){return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(ApiResponse.of(data,request));}
}
