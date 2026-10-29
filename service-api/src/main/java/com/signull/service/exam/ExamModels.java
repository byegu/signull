package com.signull.service.exam;

import com.fasterxml.jackson.databind.JsonNode;
import jakarta.validation.Valid;
import jakarta.validation.constraints.*;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;

/** 시험 API의 입출력 계약입니다. 기관·상태 값은 서버가 정합니다. */
final class ExamModels {
    private ExamModels() { }
    record Create(@NotBlank @Size(max=150) String name,@NotNull LocalDate examDate,
                  @NotEmpty List<@NotNull @Valid PeriodInput> periods) { }
    record PeriodInput(@NotNull @Min(1) Integer periodNo,@NotBlank @Size(max=100) String name,
                       @NotNull Instant scheduledStart,@NotNull Instant scheduledEnd) { }
    record Period(String periodId,int periodNo,String name,Instant scheduledStart,Instant scheduledEnd,String status,List<Session> sessions) { }
    record Session(String sessionId,String periodId,String roomId,String state,int version,
                   JsonNode readiness,JsonNode configSnapshot,JsonNode baseline,String analysisState) { }
    record Created(String examId,List<Period> periods) { }
    record Summary(String examId,String name,LocalDate examDate,String status) { }
    record Detail(String examId,String name,LocalDate examDate,String status,List<Period> periods) { }
}
