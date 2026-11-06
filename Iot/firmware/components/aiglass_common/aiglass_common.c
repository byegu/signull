#include "aiglass_common.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "driver/usb_serial_jtag.h"
#include "driver/usb_serial_jtag_vfs.h"
#include "esp_idf_version.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "mbedtls/md.h"
#include "nvs.h"

ag_state_t g_ag;
static const ag_hooks_t *s_hooks;
static SemaphoreHandle_t s_tx_lock;
static SemaphoreHandle_t s_cmd_lock;  // USB·네트워크 명령을 한 번에 하나씩
static ag_sink_fn s_net_sink;         // 선택: 줄을 네트워크로도 보냄 (node_ble NET_UPLINK)
static volatile uint32_t s_sync_n;   // SYNC 받은 횟수
// 보드 태그: 칩 고유 MAC 을 SHA-256("aiglass-hw-v1"+MAC) 앞 4바이트로 바꾼 8 hex. MAC 원문은 내보내지 않는다.
// 같은 ID 가 두 보드에 들어갔는지, NVS 를 지워 ID 를 잃은 보드가 어느 것인지 가린다(make board-id, devices/boards.csv).
static char s_hw[9] = "00000000";
static volatile uint32_t s_usb_drop;  // USB 버퍼가 차서 통째로 빠진 줄 수 (NET_UPLINK 빌드는 0 대기라 생길 수 있음)
static volatile bool s_cmd_remote;    // 지금 처리 중인 명령이 네트워크에서 왔는가

#define AG_NVS_NS "aiglass"

uint64_t ag_now_ms(void) { return (uint64_t)(esp_timer_get_time() / 1000); }

void ag_hex(const uint8_t *in, size_t n, char *out)
{
    static const char d[] = "0123456789abcdef";
    for (size_t i = 0; i < n; i++) {
        out[2 * i] = d[in[i] >> 4];
        out[2 * i + 1] = d[in[i] & 0xf];
    }
    out[2 * n] = '\0';
}

void ag_emit_line(const char *line)
{
    // 네트워크 전송(NET_UPLINK)이 켜진 빌드는 USB 를 기다리지 않는다(0 대기, 버퍼가 차면 USB 쪽만 버림).
    // USB 를 읽는 호스트가 없으면(배터리 동작) 줄마다 50 ms×2 를 기다려 출력이 약 10 줄/s 로 막히고,
    // 잠금을 오래 쥐어 hb 작업이 굶었다(EXP-014 사전 점검, 2026-11-04).
    // 드라이버 쓰기는 "전부 또는 없음"이다. 본문과 "\n" 을 따로 쓰면 0 대기에서 본문만 들어가고 "\n" 이 빠져
    // 다음 줄과 붙는다(2026-11-04 확인: USB 로 854 줄 중 446 줄 파싱 실패). → 한 번에 써서 줄이 통째로 들어가거나 빠지게 한다.
    TickType_t usb_wait = s_net_sink ? 0 : pdMS_TO_TICKS(50);
    static char nl_buf[AG_LINE_MAX * 2 + 2];  // s_tx_lock 안에서만 씀
    size_t n = strlen(line);
    xSemaphoreTake(s_tx_lock, portMAX_DELAY);
    if (n + 1 <= sizeof nl_buf) {
        memcpy(nl_buf, line, n);
        nl_buf[n] = '\n';
        if (usb_serial_jtag_write_bytes(nl_buf, n + 1, usb_wait) <= 0) s_usb_drop++;
    } else {  // 긴 줄(node_gw 의 데이터그램 줄 등): USB 버퍼(4 KB)보다 클 수 있어 1 KB 씩 나눠 쓴다
        size_t off = 0;
        bool ok = true;
        while (ok && off < n) {
            size_t c = n - off < 1024 ? n - off : 1024;
            ok = usb_serial_jtag_write_bytes(line + off, c, usb_wait ? usb_wait : 0) > 0;
            off += c;
        }
        if (!ok) s_usb_drop++;
        usb_serial_jtag_write_bytes("\n", 1, usb_wait);  // 잘린 줄이어도 끝을 맺어 다음 줄을 지킨다
    }
    if (s_net_sink) s_net_sink(line);
    xSemaphoreGive(s_tx_lock);
}

void ag_emitf(const char *fmt, ...)
{
    char buf[AG_LINE_MAX];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    ag_emit_line(buf);
}

void ag_ack(const char *cmd) { ag_emitf("{\"type\":\"ack\",\"cmd\":\"%s\"}", cmd); }
void ag_err(const char *cmd, const char *msg) { ag_emitf("{\"type\":\"err\",\"cmd\":\"%s\",\"msg\":\"%s\"}", cmd, msg); }

static bool hmac16(const uint8_t *key, size_t key_len, const uint8_t addr[6], char out[17])
{
    char msg[13];
    uint8_t mac[32];
    ag_hex(addr, 6, msg);
    if (mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), key, key_len,
                        (const unsigned char *)msg, 12, mac) != 0) {
        return false;
    }
    ag_hex(mac, AG_TOKEN_HEX_LEN / 2, out);
    return true;
}

bool ag_token(const uint8_t addr[6], char out[AG_TOKEN_HEX_LEN + 1])
{
    return g_ag.key_set && hmac16(g_ag.key, sizeof g_ag.key, addr, out);
}

bool ag_sha256_hex16(const uint8_t *in, size_t n, char out[17])
{
    uint8_t h[32];
    if (mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), in, n, h) != 0) {
        return false;
    }
    ag_hex(h, 8, out);
    return true;
}

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    c = (char)tolower((unsigned char)c);
    return (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1;
}

static bool valid_id(const char *s)
{
    size_t n = strlen(s);
    if (n == 0 || n >= sizeof g_ag.observer_id) return false;
    for (; *s; s++) {
        if (!isalnum((unsigned char)*s) && *s != '-' && *s != '_') return false;
    }
    return true;
}

void ag_set_net_sink(ag_sink_fn fn) { s_net_sink = fn; }
uint32_t ag_usb_drops(void) { return s_usb_drop; }
bool ag_cmd_is_remote(void) { return s_cmd_remote; }

// KEYSAVE 로 저장한 실험 키를 부팅 때 읽는다(단독 동작: 키를 네트워크로 보내지 않기 위해).
static void load_saved_key(void)
{
    nvs_handle_t h;
    if (nvs_open(AG_NVS_NS, NVS_READONLY, &h) != ESP_OK) return;
    size_t n = sizeof g_ag.key;
    if (nvs_get_blob(h, "key", g_ag.key, &n) == ESP_OK && n == sizeof g_ag.key) g_ag.key_set = true;
    nvs_close(h);
}

// IDSAVE 로 저장한 observer_id 를 부팅 때 읽는다(단독 동작: 호스트가 포트 하나로 여러 보드를 받을 때 보드가 자기 ID 를 안다).
static void load_saved_id(void)
{
    nvs_handle_t h;
    if (nvs_open(AG_NVS_NS, NVS_READONLY, &h) != ESP_OK) return;
    char id[sizeof g_ag.observer_id];
    size_t n = sizeof id;
    if (nvs_get_str(h, "id", id, &n) == ESP_OK && valid_id(id)) strlcpy(g_ag.observer_id, id, sizeof g_ag.observer_id);
    nvs_close(h);
}

static bool save_id(void)
{
    nvs_handle_t h;
    if (nvs_open(AG_NVS_NS, NVS_READWRITE, &h) != ESP_OK) return false;
    esp_err_t e = nvs_set_str(h, "id", g_ag.observer_id);
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e == ESP_OK;
}

static bool save_key(bool erase)
{
    nvs_handle_t h;
    if (nvs_open(AG_NVS_NS, NVS_READWRITE, &h) != ESP_OK) return false;
    esp_err_t e = erase ? nvs_erase_key(h, "key") : nvs_set_blob(h, "key", g_ag.key, sizeof g_ag.key);
    if (erase && e == ESP_ERR_NVS_NOT_FOUND) e = ESP_OK;
    if (e == ESP_OK) e = nvs_commit(h);
    nvs_close(h);
    return e == ESP_OK;
}

// 네트워크로 받은 명령 중 막는 것: 키 관련(키는 USB 로만), 노드별 USB 전용 명령(on_cmd 가 ag_cmd_is_remote 로 판단)
static bool remote_forbidden(const char *cmd)
{
    return !strcmp(cmd, "KEY") || !strcmp(cmd, "KEYCLEAR") || !strcmp(cmd, "KEYSAVE") || !strcmp(cmd, "IDSAVE");
}

static void handle_line(char *line)
{
    char *arg = line;
    while (*arg && !isspace((unsigned char)*arg)) arg++;
    if (*arg) *arg++ = '\0';
    while (isspace((unsigned char)*arg)) arg++;
    for (char *p = line; *p; p++) *p = (char)toupper((unsigned char)*p);
    const char *cmd = line;
    if (cmd[0] == '\0') return;
    if (s_cmd_remote && remote_forbidden(cmd)) { ag_err(cmd, "USB only"); memset(arg, 0, strlen(arg)); return; }

    if (!strcmp(cmd, "SYNC")) {
        // SYNC <t_ref_ms> [src] — 기준 쪽(노트북·게이트웨이)의 보낸 시각. 받은 순간의 기기 시각을 붙여 sync 줄로 답한다.
        // 두 시각이 줄 안에 함께 있으므로 답이 늦게(묶음 전송) 도착해도 된다. 오프셋 = min(t_dev − t_ref) 를 호스트가 추정
        // (전달 지연 ≥ 0 → 가장 작은 값이 실제 오프셋에 가장 가깝다). docs/planning/c5_ble_uplink.md, tools/aiglass/timesync.py
        uint64_t now = ag_now_ms();
        unsigned long long tref = 0;
        char src[16] = "";
        if (sscanf(arg, "%llu %15s", &tref, src) < 1) { ag_err(cmd, "SYNC <t_ref_ms> [src]"); return; }
        for (char *p = src; *p; p++)
            if (!isalnum((unsigned char)*p) && *p != '_' && *p != '-') *p = '_';
        s_sync_n++;
        ag_emitf("{\"type\":\"sync\",\"observer_id\":\"%s\",\"t_ref_ms\":%llu,\"t_dev_ms\":%llu,\"src\":\"%s\",\"n\":%lu}",
                 g_ag.observer_id, tref, (unsigned long long)now, src[0] ? src : "host", (unsigned long)s_sync_n);
        return;
    }
    if (!strcmp(cmd, "PING")) {
        ag_emitf("{\"type\":\"pong\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"started\":%s,\"key_set\":%s,\"hw\":\"%s\",\"chip\":\"%s\",\"fw\":\"%s\"}",
                 g_ag.observer_id, (unsigned long long)ag_now_ms(),
                 g_ag.started ? "true" : "false", g_ag.key_set ? "true" : "false", s_hw, CONFIG_IDF_TARGET,
                 CONFIG_AIGLASS_FW_NAME);
    } else if (!strcmp(cmd, "ID")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return; }
        if (!valid_id(arg)) { ag_err(cmd, "invalid id"); return; }
        strcpy(g_ag.observer_id, arg);
        ag_ack(cmd);
    } else if (!strcmp(cmd, "IDSAVE")) {  // 지금 ID 를 NVS 에 저장 → 부팅 때 기본값 대신 사용
        if (!save_id()) { ag_err(cmd, "nvs"); return; }
        ag_ack(cmd);
    } else if (!strcmp(cmd, "KEY")) {
        // 키는 실험별(~/.config/aiglass/keys/<EXP>.key)과 같은 32바이트 hex. RAM 에만 두고 되울리지 않는다.
        if (g_ag.started) { ag_err(cmd, "stop first"); return; }
        if (strlen(arg) != 64) { ag_err(cmd, "need 64 hex chars"); return; }
        uint8_t k[32];
        for (int i = 0; i < 32; i++) {
            int hi = hexval(arg[2 * i]), lo = hexval(arg[2 * i + 1]);
            if (hi < 0 || lo < 0) { ag_err(cmd, "not hex"); return; }
            k[i] = (uint8_t)(hi << 4 | lo);
        }
        memcpy(g_ag.key, k, sizeof k);
        memset(k, 0, sizeof k);
        memset(arg, 0, strlen(arg));
        g_ag.key_set = true;
        ag_ack(cmd);
    } else if (!strcmp(cmd, "KEYCLEAR")) {  // RAM 과 저장된 키 모두 지움
        if (g_ag.started) { ag_err(cmd, "stop first"); return; }
        memset(g_ag.key, 0, sizeof g_ag.key);
        g_ag.key_set = false;
        if (!save_key(true)) { ag_err(cmd, "nvs"); return; }
        ag_ack(cmd);
    } else if (!strcmp(cmd, "KEYSAVE")) {  // 지금 RAM 의 키를 플래시(NVS)에 저장 → 부팅 때 자동으로 읽음
        if (!g_ag.key_set) { ag_err(cmd, "KEY first"); return; }
        if (!save_key(false)) { ag_err(cmd, "nvs"); return; }
        ag_ack(cmd);
    } else if (!strcmp(cmd, "SELFTEST")) {
        // 테스트 벡터: 키 = 00..1f, 주소 aa:bb:cc:dd:ee:ff → 29b21ed3e2545eab (anonymize.py 로 계산)
        uint8_t k[32];
        const uint8_t a[6] = {0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff};
        char t[17] = "";
        for (int i = 0; i < 32; i++) k[i] = (uint8_t)i;
        hmac16(k, sizeof k, a, t);
        ag_emitf("{\"type\":\"selftest\",\"token\":\"%s\",\"expected\":\"29b21ed3e2545eab\",\"ok\":%s}",
                 t, strcmp(t, "29b21ed3e2545eab") ? "false" : "true");
    } else if (!strcmp(cmd, "START")) {
        if (g_ag.started) { ag_ack(cmd); return; }
        if (s_hooks->needs_key() && !g_ag.key_set) { ag_err(cmd, "KEY required"); return; }
        if (!s_hooks->on_start()) { ag_err(cmd, "start failed"); return; }
        g_ag.started = true;
        ag_ack(cmd);
    } else if (!strcmp(cmd, "STOP")) {
        if (g_ag.started) s_hooks->on_stop();
        g_ag.started = false;
        ag_ack(cmd);
    } else if (!s_hooks->on_cmd || !s_hooks->on_cmd(cmd, arg)) {
        ag_err(cmd, "unknown command");
    }
}

void ag_handle_line(char *line, bool remote)
{
    xSemaphoreTake(s_cmd_lock, portMAX_DELAY);
    s_cmd_remote = remote;
    handle_line(line);
    s_cmd_remote = false;
    xSemaphoreGive(s_cmd_lock);
}

static void cmd_task(void *arg)
{
    char line[160];
    size_t len = 0;
    uint8_t c;
    for (;;) {
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) <= 0) continue;
        if (c == '\r') continue;
        if (c == '\n') {
            line[len] = '\0';
            ag_handle_line(line, false);
            memset(line, 0, sizeof line);  // KEY 줄 잔여물 제거
            len = 0;
        } else if (len < sizeof line - 1) {
            line[len++] = (char)c;
        }
    }
}

static void hb_task(void *arg)
{
    char extra[384];  // node_combo 는 Wi-Fi·BLE·슬롯 상태를 함께 붙인다(hb 전체 512 B 이내)
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(CONFIG_AIGLASS_HEARTBEAT_MS));
        extra[0] = '\0';
        if (s_hooks->status_json) s_hooks->status_json(extra, sizeof extra);
        ag_emitf("{\"type\":\"hb\",\"observer_id\":\"%s\",\"modality\":\"%s\",\"t_dev_ms\":%llu,"
                 "\"started\":%s,\"key_set\":%s%s%s}",
                 g_ag.observer_id, s_hooks->modality, (unsigned long long)ag_now_ms(),
                 g_ag.started ? "true" : "false", g_ag.key_set ? "true" : "false",
                 extra[0] ? "," : "", extra);
    }
}

void ag_init(const char *default_observer_id, const ag_hooks_t *hooks)
{
    s_hooks = hooks;
    strlcpy(g_ag.observer_id, default_observer_id, sizeof g_ag.observer_id);
    s_tx_lock = xSemaphoreCreateMutex();
    s_cmd_lock = xSemaphoreCreateMutex();
    load_saved_key();  // nvs_flash_init 은 각 노드 app_main 이 ag_init 전에 한다
    load_saved_id();
    {
        uint8_t mac[6], h[32];
        static const char salt[] = "aiglass-hw-v1";
        if (esp_efuse_mac_get_default(mac) == ESP_OK) {
            uint8_t in[sizeof salt - 1 + 6];
            memcpy(in, salt, sizeof salt - 1);
            memcpy(in + sizeof salt - 1, mac, 6);
            if (mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), in, sizeof in, h) == 0) ag_hex(h, 4, s_hw);
            memset(mac, 0, sizeof mac);
            memset(in, 0, sizeof in);
        }
    }

    usb_serial_jtag_driver_config_t cfg = USB_SERIAL_JTAG_DRIVER_CONFIG_DEFAULT();
    cfg.rx_buffer_size = 1024;
    cfg.tx_buffer_size = 4096;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&cfg));
    usb_serial_jtag_vfs_use_driver();  // ESP_LOG/printf 도 같은 드라이버로 (로그 줄은 호스트가 무시)

    xTaskCreate(cmd_task, "ag_cmd", 4096, NULL, 5, NULL);
    xTaskCreate(hb_task, "ag_hb", 4096, NULL, 3, NULL);
    ag_emitf("{\"type\":\"hello\",\"fw\":\"%s\",\"observer_id\":\"%s\",\"modality\":\"%s\",\"idf\":\"%s\",\"hw\":\"%s\",\"chip\":\"%s\"}",
             CONFIG_AIGLASS_FW_NAME, g_ag.observer_id, hooks->modality, esp_get_idf_version(), s_hw, CONFIG_IDF_TARGET);
}
