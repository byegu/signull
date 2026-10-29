package com.signull.service.exam;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import java.time.LocalDate;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 시험 생성·목록·상세 HTTP 경계입니다. 기관 ID·상태·담당자를 입력에서 받지 않습니다. */
@RestController @RequestMapping("/api/v1/exams")
public class ExamController {
    private final ExamService service;
    ExamController(ExamService service) { this.service=service; }
    @PostMapping
    ResponseEntity<?> create(@AuthenticationPrincipal SignullPrincipal principal,@Valid @RequestBody ExamModels.Create input,HttpServletRequest request) {
        var result=service.create(principal,input);
        return ResponseEntity.created(URI.create("/api/v1/exams/"+result.examId())).body(ApiResponse.of(result,request));
    }
    @GetMapping
    ApiResponse<?> list(@AuthenticationPrincipal SignullPrincipal principal,@RequestParam(required=false) String status,
            @RequestParam(required=false) @DateTimeFormat(iso=DateTimeFormat.ISO.DATE) LocalDate date,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return ApiResponse.of(service.list(principal,status,date,ListQuery.parse(cursor,limit,"exams")),request);
    }
    @GetMapping("/{examId}")
    ApiResponse<?> detail(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String examId,HttpServletRequest request) {
        return ApiResponse.of(service.detail(principal,ListQuery.id(examId)),request);
    }
}
