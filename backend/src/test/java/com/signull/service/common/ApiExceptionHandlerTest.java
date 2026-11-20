package com.signull.service.common;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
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
import org.springframework.web.context.request.async.AsyncRequestNotUsableException;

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

    /** 끊긴 SSE 연결은 오류 본문(ApiError)을 쓰지 않습니다. text/event-stream 응답에 JSON 변환을 시도하던 경고를 막습니다. */
    @Test
    void brokenAsyncConnectionWritesNoBody() throws Exception {
        mvc.perform(get("/fixture/gone").accept(MediaType.TEXT_EVENT_STREAM))
                .andExpect(content().string(""));
    }

    @RestController
    static class FixtureController {
        @PostMapping("/fixture")
        void create(@Valid @RequestBody Input input) { }
        @GetMapping("/fixture/failure")
        void failure() { throw new IllegalStateException("do-not-expose-internal-details"); }
        @GetMapping("/fixture/gone")
        void gone() throws AsyncRequestNotUsableException { throw new AsyncRequestNotUsableException("broken pipe"); }
    }

    record Input(@NotBlank String name) { }
}
