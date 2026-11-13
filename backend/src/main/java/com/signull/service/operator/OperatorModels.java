package com.signull.service.operator;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.constraints.*;
import java.util.List;

/** 담당자 관리 DTO입니다. 인증 자격·정책 원문을 입력/출력 계약에 포함하지 않습니다. */
final class OperatorModels {
    private OperatorModels() { }
    enum Role { HQ,HALLWAY,PROCTOR }
    enum PolicyStatus { UNRESTRICTED,UNRESOLVED }
    record Create(@NotBlank @Size(max=60) String name,@NotNull Role role,@Size(max=150) String contact,
                  @NotNull JsonNode roomIds,JsonNode periodIds) { }
    record AssignmentInput(@NotNull JsonNode roomIds,JsonNode periodIds) { }
    record Created(String operatorId) { }
    record Assigned(String operatorId,List<String> roomIds,List<String> periodIds,PolicyStatus policyStatus) { }
    record View(String operatorId,String name,Role role,String contact,List<String> roomIds,List<String> periodIds,PolicyStatus policyStatus) { }
}
