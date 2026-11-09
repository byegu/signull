package com.signull.service.auth;

import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.util.List;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 공개 감독관 등록·로그인과 기관의 시험별 초대·승인 경계를 연결합니다. 모든 응답은 저장 금지입니다. */
@RestController
@RequestMapping("/api/v1")
public class ExamProctorController {
    private final ExamProctorService service;
    ExamProctorController(ExamProctorService service) { this.service=service; }
    record RegisterInput(@NotBlank @Size(max=80) String invitationCode,@NotBlank @Size(max=60) String name) {
        @Override public String toString() { return "RegisterInput[REDACTED]"; }
    }
    record LoginInput(@NotBlank @Size(max=60) String name,@NotBlank @Size(max=80) String personalCode) {
        @Override public String toString() { return "LoginInput[REDACTED]"; }
    }
    record ApproveInput(@NotEmpty @Size(max=200) List<@NotBlank String> roomIds,@NotNull @Min(0) Integer expectedVersion) { }
    record VersionInput(@NotNull @Min(0) Integer expectedVersion) { }

    @PostMapping("/auth/proctor/register")
    ResponseEntity<ApiResponse<ExamProctorService.Registered>> register(@Valid @RequestBody RegisterInput input,HttpServletRequest request) {
        return response(201,service.register(input.invitationCode(),input.name()),request);
    }
    @PostMapping("/auth/proctor/login")
    ResponseEntity<ApiResponse<ExamProctorService.Login>> login(@Valid @RequestBody LoginInput input,HttpServletRequest request) {
        return response(200,service.login(input.name(),input.personalCode()),request);
    }
    @PostMapping("/exams/{examId}/invitations")
    ResponseEntity<ApiResponse<ExamProctorService.InvitationIssued>> issue(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId,HttpServletRequest request) {
        return response(201,service.issueInvitation(subject,ListQuery.id(examId)),request);
    }
    @GetMapping("/exams/{examId}/invitations")
    ResponseEntity<ApiResponse<ExamProctorService.InvitationStatus>> invitation(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId,HttpServletRequest request) {
        return response(200,service.invitation(subject,ListQuery.id(examId)),request);
    }
    @DeleteMapping("/exams/{examId}/invitations")
    ResponseEntity<Void> delete(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId) {
        service.revokeInvitation(subject,ListQuery.id(examId));
        return ResponseEntity.noContent().cacheControl(CacheControl.noStore()).build();
    }
    @GetMapping("/exams/{examId}/registrations")
    ResponseEntity<ApiResponse<CursorPage<ExamProctorService.Registration>>> registrations(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId,
            @RequestParam(required=false) String cursor,@RequestParam(required=false) Integer limit,HttpServletRequest request) {
        return response(200,service.registrations(subject,ListQuery.id(examId),ListQuery.parse(cursor,limit,"registrations")),request);
    }
    @PostMapping("/exams/{examId}/registrations/{operatorId}/approve")
    ResponseEntity<ApiResponse<ExamProctorService.Registration>> approve(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId,@PathVariable String operatorId,
            @Valid @RequestBody ApproveInput input,HttpServletRequest request) {
        return response(200,service.approve(subject,ListQuery.id(examId),ListQuery.id(operatorId),input.roomIds(),input.expectedVersion()),request);
    }
    @PostMapping("/exams/{examId}/registrations/{operatorId}/revoke")
    ResponseEntity<ApiResponse<ExamProctorService.Registration>> revoke(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId,@PathVariable String operatorId,
            @Valid @RequestBody VersionInput input,HttpServletRequest request) {
        return response(200,service.revoke(subject,ListQuery.id(examId),ListQuery.id(operatorId),input.expectedVersion()),request);
    }
    @PostMapping("/exams/{examId}/registrations/{operatorId}/personal-code")
    ResponseEntity<ApiResponse<ExamProctorService.PersonalCode>> rotate(@AuthenticationPrincipal SignullPrincipal subject,@PathVariable String examId,@PathVariable String operatorId,
            @Valid @RequestBody VersionInput input,HttpServletRequest request) {
        return response(200,service.rotate(subject,ListQuery.id(examId),ListQuery.id(operatorId),input.expectedVersion()),request);
    }
    private static <T> ResponseEntity<ApiResponse<T>> response(int status,T data,HttpServletRequest request) {
        return ResponseEntity.status(status).cacheControl(CacheControl.noStore()).body(ApiResponse.of(data,request));
    }
}
