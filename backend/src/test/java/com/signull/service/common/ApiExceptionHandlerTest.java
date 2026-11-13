package com.signull.service.common;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

class ApiExceptionHandlerTest {
    private MockMvc mvc;

    @BeforeEach
    void setUp() {
        mvc = MockMvcBuilders.standaloneSetup(new FixtureController())
                .setControllerAdvice(new ApiExceptionHandler()).build();
    }

    @Test
    void invalidBodyReturnsStableClientError() throws Exception {
        mvc.perform(post("/fixture").contentType(MediaType.APPLICATION_JSON).content("{\"name\":\"\"}"))
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.error.code").value("INVALID_REQUEST"))
                .andExpect(jsonPath("$.error.details.path").value("/fixture"))
                .andExpect(jsonPath("$.meta.requestId").isNotEmpty());
    }

    @Test
    void malformedJsonIsNotAnInternalError() throws Exception {
        mvc.perform(post("/fixture").contentType(MediaType.APPLICATION_JSON).content("{"))
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.error.code").value("INVALID_REQUEST"));
    }

    @Test
    void internalDetailsAreNotReturnedToClient() throws Exception {
        mvc.perform(get("/fixture/failure")).andExpect(status().isInternalServerError())
                .andExpect(jsonPath("$.error.code").value("INTERNAL_ERROR"))
                .andExpect(jsonPath("$.error.message").value("요청 처리 중 오류가 발생했습니다."));
    }

    @Test
    void unsupportedMethodKeepsItsClientErrorStatus() throws Exception {
        mvc.perform(get("/fixture")).andExpect(status().isMethodNotAllowed());
    }

    @Test
    void unsupportedContentTypeKeepsItsClientErrorStatus() throws Exception {
        mvc.perform(post("/fixture").contentType(MediaType.TEXT_PLAIN).content("text"))
                .andExpect(status().isUnsupportedMediaType());
    }

    @RestController
    static class FixtureController {
        @PostMapping("/fixture")
        void create(@Valid @RequestBody Input input) { }
        @GetMapping("/fixture/failure")
        void failure() { throw new IllegalStateException("do-not-expose-internal-details"); }
    }

    record Input(@NotBlank String name) { }
}
