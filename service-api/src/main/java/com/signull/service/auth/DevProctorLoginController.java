package com.signull.service.auth;

import com.signull.service.common.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

/** 개발 서버의 테스트 감독관에게만 접근 토큰을 발급하는 임시 API입니다. */
@RestController
@ConditionalOnProperty(name = "signull.dev-proctor.enabled", havingValue = "true")
public class DevProctorLoginController {
    /** 컨트롤러·보안 설정·로그인 제한기가 공유하는 개발 전용 경로입니다. */
    public static final String LOGIN_PATH = "/api/v1/auth/dev/proctor/login";
    /** 개발자용 임시 가입 경로입니다. 로그인과 같은 시도 제한을 받습니다. */
    public static final String SIGNUP_PATH = "/api/v1/auth/dev/proctor/signup";
    private final DevProctorAuth auth;

    DevProctorLoginController(DevProctorAuth auth) {
        this.auth = auth;
    }

    @PostMapping(LOGIN_PATH)
    ResponseEntity<ApiResponse<Token>> login(@Valid @RequestBody Login input, HttpServletRequest request) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(new Token(auth.login(input.name(), input.accessCode())), request));
    }

    /** 테스트 감독관을 만들고 코드를 한 번만 돌려줍니다 (201). */
    @PostMapping(SIGNUP_PATH)
    ResponseEntity<ApiResponse<DevProctorAuth.Issued>> signup(@Valid @RequestBody Signup input, HttpServletRequest request) {
        return ResponseEntity.status(201).cacheControl(CacheControl.noStore())
                .body(ApiResponse.of(auth.signup(input.name(), input.room()), request));
    }

    record Signup(@NotBlank @Size(max = 60) String name, @NotBlank @Pattern(regexp = "[AB]") String room) { }

    record Login(@NotBlank @Size(max = 60) String name,
                 @NotBlank @Pattern(regexp = "(?i)[0-9a-f]{4}(?:[ ]?-[ ]?)?[0-9a-f]{4}") String accessCode) {
        @Override public String toString() { return "Login[REDACTED]"; }
    }

    record Token(String accessToken) {
        @Override public String toString() { return "Token[REDACTED]"; }
    }
}
