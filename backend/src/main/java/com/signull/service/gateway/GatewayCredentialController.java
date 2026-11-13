package com.signull.service.gateway;

import com.signull.service.auth.SignullPrincipal;
import com.signull.service.common.ApiResponse;
import com.signull.service.common.ListQuery;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/**
 * 현장 노트북 프로그램이 감독관 로그인 토큰으로 센서 게이트웨이 MQTT 계정을 받는 경로입니다 (S15P31B104-207).
 * <p>응답에 비밀번호가 있으므로 캐시하지 않습니다. 권한·발급 규칙은 {@link GatewayCredentialService}가 맡습니다.
 */
@RestController
class GatewayCredentialController {
    static final String PATH="/api/v1/rooms/{roomId}/sensor-gateway-credentials";
    private final GatewayCredentialService service;
    GatewayCredentialController(GatewayCredentialService service) { this.service=service; }

    @PostMapping(PATH)
    ResponseEntity<?> issue(@AuthenticationPrincipal SignullPrincipal principal,@PathVariable String roomId,
                            @RequestBody IssueRequest body,HttpServletRequest request) {
        long room=ListQuery.id(roomId);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(service.issue(principal,room,body.deviceKey()),request));
    }

    /** 발급 요청 본문입니다.
     * @param deviceKey 노트북이 처음 한 번 만들어 보관하는 16자리 소문자 hex 기기 키
     */
    record IssueRequest(String deviceKey) { }
}
