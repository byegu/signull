// 공통: USB Serial/JTAG 위 줄 단위 프로토콜, HMAC 토큰, 하트비트.
// 규칙: 원본 주소·페이로드·SSID·기기 이름은 절대 출력하지 않는다 (firmware/AGENTS.md).
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define AG_TOKEN_HEX_LEN 16  // tools/aiglass/anonymize.py TOKEN_HEX_LEN 과 같아야 한다
#define AG_LINE_MAX 512

typedef struct {
    char observer_id[32];
    bool started;
    bool key_set;
    uint8_t key[32];
} ag_state_t;

// 노드별 동작. 모든 콜백은 명령 태스크에서 호출된다.
typedef struct {
    const char *modality;                         // "ble" / "wifi"
    bool (*on_cmd)(const char *cmd, const char *arg);  // 처리했으면 true
    bool (*needs_key)(void);                      // START 에 키가 필요한가 (비컨 모드는 불필요)
    bool (*on_start)(void);
    void (*on_stop)(void);
    void (*status_json)(char *buf, size_t n);     // 하트비트에 붙일 JSON 조각 (앞에 쉼표 없이 "k":v,...)
} ag_hooks_t;

extern ag_state_t g_ag;

void ag_init(const char *default_observer_id, const ag_hooks_t *hooks);
void ag_emit_line(const char *line);
void ag_emitf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void ag_ack(const char *cmd);
void ag_err(const char *cmd, const char *msg);
uint64_t ag_now_ms(void);
void ag_hex(const uint8_t *in, size_t n, char *out);  // 소문자, out 크기 >= 2n+1
// device_token = HMAC-SHA256(실험 키, 소문자 hex 주소 12자) 앞 16자. 키가 없으면 false.
bool ag_token(const uint8_t addr[6], char out[AG_TOKEN_HEX_LEN + 1]);
// IE 번호 순서 같은 비식별 구성의 SHA-256 (키 없음). 앞 16자.
bool ag_sha256_hex16(const uint8_t *in, size_t n, char out[17]);

// 선택 기능(node_ble NET_UPLINK): 출력 줄을 네트워크로도 보내고, 네트워크에서 받은 명령을 처리한다.
// 네트워크 명령에서는 KEY/KEYCLEAR/KEYSAVE 를 거부한다(키는 USB 로 넣고 KEYSAVE 로 보드에 저장).
typedef void (*ag_sink_fn)(const char *line);     // 줄 끝 개행 없이 호출됨. 송신 잠금 안에서 호출되므로 막히면 안 됨
void ag_set_net_sink(ag_sink_fn fn);
uint32_t ag_usb_drops(void);  // USB 버퍼가 차서 통째로 빠진 줄 수
void ag_handle_line(char *line, bool remote);
bool ag_cmd_is_remote(void);                      // on_cmd 안에서: 지금 명령이 네트워크에서 왔는가
