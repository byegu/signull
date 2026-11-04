package com.signull.service.operator;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 시험 담당자의 등록·조회·고사실 배정 HTTP 경계입니다. 접속 자격을 발급하지 않습니다. */
@RestController @RequestMapping("/api/v1")
public class OperatorController {
    private final OperatorService service;
    OperatorController(OperatorService service) { this.service=service; }
    @GetMapping("/exams/{examId}/operators")
    ApiResponse<?> list(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String examId,
            @RequestParam(required=false) OperatorModels.Role role,@RequestParam(required=false) String cursor,
            @RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return ApiResponse.of(service.list(principal,ListQuery.id(examId),role,ListQuery.parse(cursor,limit,"operators")),request);
    }
    @PostMapping("/exams/{examId}/operators")
    ResponseEntity<?> create(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String examId,
            @Valid @RequestBody OperatorModels.Create input,HttpServletRequest request) {
        return ResponseEntity.status(201).body(ApiResponse.of(service.create(principal,ListQuery.id(examId),input),request));
    }
    @PutMapping("/operators/{operatorId}/rooms")
    ApiResponse<?> replace(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String operatorId,
            @Valid @RequestBody OperatorModels.AssignmentInput input,HttpServletRequest request) {
        return ApiResponse.of(service.replace(principal,ListQuery.id(operatorId),input),request);
    }
}
