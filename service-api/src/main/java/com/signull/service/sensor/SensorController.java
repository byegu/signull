package com.signull.service.sensor;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.*;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** 등록 센서 조회와 현재 설치 위치 저장 HTTP 경계입니다. 센서 등록·제외·제어는 제공하지 않습니다. */
@RestController @RequestMapping("/api/v1/sensors")
public class SensorController {
    private final SensorService service;
    SensorController(SensorService service) { this.service=service; }
    @GetMapping
    ApiResponse<?> list(@AuthenticationPrincipal SignullPrincipal principal,@RequestParam(required=false) String roomId,
            @RequestParam(required=false) String unassigned,@RequestParam(required=false) String cursor,
            @RequestParam(required=false) Integer limit,HttpServletRequest request) {
        if(unassigned!=null && !unassigned.equals("true") && !unassigned.equals("false")) throw ApiProblem.invalid();
        return ApiResponse.of(service.list(principal,roomId==null ? null : ListQuery.id(roomId),unassigned==null ? null : Boolean.valueOf(unassigned),
                ListQuery.parse(cursor,limit,"sensors")),request);
    }
    @PutMapping("/{nodeId}/placement")
    ApiResponse<?> save(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String nodeId,
            @Valid @RequestBody SensorModels.Save input,HttpServletRequest request) {
        return ApiResponse.of(service.save(principal,ListQuery.id(nodeId),input),request);
    }
}
