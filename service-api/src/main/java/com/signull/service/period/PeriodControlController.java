package com.signull.service.period;
import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
/** 본부 교시 제어 경계입니다. 202는 영속 접수이며 실제 적용은 인증된 분석 결과로 확정합니다. */
@RestController @RequestMapping("/api/v1/periods/{periodId}")
public class PeriodControlController {
 private final PeriodControlService service;
 PeriodControlController(PeriodControlService service){this.service=service;}
 @PostMapping("/start")
 ResponseEntity<?> start(@AuthenticationPrincipal SignullPrincipal p,@PathVariable String periodId,@Valid @RequestBody PeriodControlModels.Start input,HttpServletRequest request){return ResponseEntity.accepted().body(ApiResponse.of(service.request(p,ListQuery.id(periodId),PeriodControlModels.Operation.START,input.commandId(),null),request));}
 @PostMapping("/stop")
 ResponseEntity<?> stop(@AuthenticationPrincipal SignullPrincipal p,@PathVariable String periodId,@Valid @RequestBody PeriodControlModels.Stop input,HttpServletRequest request){return ResponseEntity.accepted().body(ApiResponse.of(service.request(p,ListQuery.id(periodId),PeriodControlModels.Operation.STOP,input.commandId(),input.reason()),request));}
 @GetMapping("/commands/{commandId}")
 ApiResponse<?> status(@AuthenticationPrincipal SignullPrincipal p,@PathVariable String periodId,@PathVariable String commandId,HttpServletRequest request){return ApiResponse.of(service.status(p,ListQuery.id(periodId),commandId),request);}
 @PostMapping("/commands/{commandId}/retry")
 ResponseEntity<?> retry(@AuthenticationPrincipal SignullPrincipal p,@PathVariable String periodId,@PathVariable String commandId,HttpServletRequest request){return ResponseEntity.accepted().body(ApiResponse.of(service.retry(p,ListQuery.id(periodId),commandId),request));}
}
