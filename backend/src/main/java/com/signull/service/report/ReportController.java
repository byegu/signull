package com.signull.service.report;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.CursorPage;
import com.signull.service.common.ListQuery;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 종료 보고서 생성(REPORT-03)·목록(REPORT-01)·상세(REPORT-02)의 HTTP 경계입니다. 권한과 상태 검사는 {@link ReportService}가 합니다. */
@RestController @RequestMapping("/api/v1")
public class ReportController {
    private final ReportService service;
    ReportController(ReportService service) {this.service=service;}

    @PostMapping("/sessions/{sessionId}/reports")
    ResponseEntity<ApiResponse<ReportModels.Generated>> generate(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String sessionId,HttpServletRequest request) {
        return ResponseEntity.accepted().body(ApiResponse.of(service.generate(principal,ListQuery.id(sessionId)),request));
    }
    @GetMapping("/reports")
    ApiResponse<CursorPage<ReportModels.Row>> list(@AuthenticationPrincipal SignullPrincipal principal,
            @RequestParam(required=false) String examId,@RequestParam(required=false) String periodId,@RequestParam(required=false) String roomId,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return ApiResponse.of(service.list(principal,optional(examId),optional(periodId),optional(roomId),
                ListQuery.parse(cursor,limit,ReportService.RESOURCE)),request);
    }
    @GetMapping("/reports/{reportId}")
    ApiResponse<ReportModels.Detail> detail(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String reportId,HttpServletRequest request) {
        return ApiResponse.of(service.detail(principal,ListQuery.id(reportId)),request);
    }
    private static Long optional(String id) {return id==null ? null : ListQuery.id(id);}
}
