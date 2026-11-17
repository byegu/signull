package com.signull.service.exam;

import com.signull.service.session.SessionView;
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
    /** 교시와 범위 안의 세션입니다.
     * @param inProgress 교시나 그 교시의 어느 고사실 세션이라도 시작·진행·종료 중인지. 감독관에게는 진행 중 세션이 보이지 않아도 이 값으로 알 수 있습니다.
     *                   하나라도 참이면 같은 시험의 감독관 준비 쓰기가 막힙니다({@code AccessPolicy})
     */
    record Period(String periodId,int periodNo,String name,Instant scheduledStart,Instant scheduledEnd,String status,boolean inProgress,List<SessionView> sessions) { }
    record Created(String examId,List<Period> periods) { }
    record Summary(String examId,String name,LocalDate examDate,String status) { }
    record Detail(String examId,String name,LocalDate examDate,String status,List<Period> periods) { }
}
