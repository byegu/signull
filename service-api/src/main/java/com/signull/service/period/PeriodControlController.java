package com.signull.service.period;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ListQuery;
import jakarta.validation.Valid;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 본부 교시 제어의 입력 경계입니다. 현재는 검증 오류를 반환하며 접수 성공이나 실제 탐지 상태를 만들지 않습니다. */
@RestController @RequestMapping("/api/v1/periods/{periodId}")
public class PeriodControlController {
    private final PeriodControlService service;
    PeriodControlController(PeriodControlService service) {this.service=service;}
    @PostMapping("/start")
    void start(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String periodId,
            @Valid @RequestBody PeriodControlModels.Start input) {
        service.request(principal,ListQuery.id(periodId),PeriodControlModels.Operation.START,input.commandId(),null);
    }
    @PostMapping("/stop")
    void stop(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String periodId,
            @Valid @RequestBody PeriodControlModels.Stop input) {
        service.request(principal,ListQuery.id(periodId),PeriodControlModels.Operation.STOP,input.commandId(),input.reason());
    }
}
