package com.signull.service.auth;

import java.nio.charset.StandardCharsets;
import org.springframework.security.authentication.BadCredentialsException;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;

/** 기관 비밀번호를 확인하고 ORG 토큰만 발급합니다. 담당자 자격 발급 경로는 제공하지 않습니다. */
@Service
public class OrganizationAuthService {
    private static final String DUMMY_HASH = "$2a$10$K/7JSns/jZpRYfhYwl8LDevOoODvQqgQe1/W13VxzgMEIZXytTL4q";
    private final AuthStore store;
    private final AccessTokenIssuer issuer;
    private final BCryptPasswordEncoder passwords = new BCryptPasswordEncoder();
    OrganizationAuthService(AuthStore store, AccessTokenIssuer issuer) {
        this.store=store; this.issuer=issuer;
    }
    record LoginResult(String accessToken, OrganizationIdentity principal) {
        @Override public String toString() { return "LoginResult[accessToken=REDACTED, principal="+principal+"]"; }
    }
    record OrganizationIdentity(SignullPrincipal.Type type, String organizationId) { }

    LoginResult login(String loginId, String password) {
        if (password.getBytes(StandardCharsets.UTF_8).length > 72)
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
        var account = store.credentials(loginId);
        boolean matches = passwords.matches(password,account.map(AuthStore.Credentials::passwordHash).orElse(DUMMY_HASH));
        if (!matches || account.isEmpty()) throw new BadCredentialsException("Invalid login credentials");
        var principal = store.resolve(SignullPrincipal.Type.ORG,account.get().id());
        String token = issuer.issue(principal, null, null);
        return new LoginResult(token,new OrganizationIdentity(SignullPrincipal.Type.ORG,Long.toString(principal.organizationId())));
    }
}
