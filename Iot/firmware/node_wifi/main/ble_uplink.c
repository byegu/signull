// node_wifi BLE 업링크 (CONFIG_AIGLASS_BLE_UPLINK) — 결정 G-29 (2026-11-05).
//
// - 이 노드는 BLE 로 **송신한다**(연결 가능 광고 + 게이트웨이와의 연결). Wi-Fi 로는 송신하지 않는다(WIFI_MODE_NULL 엿듣기).
//   공존표(ESP32-C5): Sniffer RX × BLE 연결 = C1(불안정) → 엿듣기 손실을 실측으로 확인해야 한다.
// - 줄(obs, dsum, hb, hello …)을 모두 받아(ag_set_net_sink) 원문 버퍼에 쌓는다. 원문이 차면 바로 데이터그램으로 만들어
//   (deflate, defl_fixed) 송신 대기열에 넣고, 묶음 주기(UPBATCH, 기본 1 s)마다 대기열을 GATT 알림으로 보낸다.
// - 데이터그램 = node_ble UDP 와 같은 머리말(ver 1, flags b0 deflate, boot_id, seq, 줄 수, 원문 길이, observer_id) + 내용.
//   → 서버는 tools/aiglass/net_udp.parse 를 그대로 쓴다.
// - BLE 알림은 연결 안에서 순서대로 가지만 크기가 작다(MTU-3) → 스트림으로 보낸다: [0xA5 0x5A][길이 u16][데이터그램] 반복.
//   게이트웨이는 0xA5 0x5A 로 동기를 다시 잡는다(중간에 끊겨도 다음 묶음부터 복구).
// - 게이트웨이 → 보드 명령: CMD 특성에 쓰기(줄 단위 텍스트) → ag_handle_line(원격). 키·네트워크 설정은 원격으로 받지 않는다.
// - 원본 주소·이름은 출력하지 않는다(게이트웨이 쪽도 연결 핸들과 observer_id 로만 구분).
// - 0.5.0 (2026-11-05, docs/planning/c5_ble_uplink.md): 업링크 상태 UP OFF|ADV|IDLE|ON(같은 펌웨어로 기준선·조건 교대),
//   송신 방식 UPMODE AUTO|WIN(WIN = 묶음을 보내는 동안 엿듣기를 멈춤), 묶음마다 upburst 줄(시작·끝·멈춤 여부),
//   hb upm·upwin·gap_ms.
#include "ble_uplink.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "aiglass_common.h"
#include "defl_fixed.h"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

// 서비스·특성 UUID (이 연구실 전용, 임의 생성). node_gw/main/main.c 와 같아야 한다.
// 서비스 6a1e0001-5c2b-4f7e-9d3a-a1c3e5b7d901, DATA(알림) …0002, CMD(쓰기) …0003
#define AG_UUID(last) BLE_UUID128_INIT(0x01, 0xd9, 0xb7, 0xe5, 0xc3, 0xa1, 0x3a, 0x9d, 0x7e, 0x4f, 0x2b, 0x5c, last, 0x00, 0x1e, 0x6a)
static const ble_uuid128_t SVC_UUID = AG_UUID(0x01);
static const ble_uuid128_t DATA_UUID = AG_UUID(0x02);
static const ble_uuid128_t CMD_UUID = AG_UUID(0x03);

static uint8_t s_own_addr_type;
static uint16_t s_data_handle;
static volatile uint16_t s_conn = BLE_HS_CONN_HANDLE_NONE;
static volatile bool s_sub;  // 게이트웨이가 알림을 구독함
static volatile uint16_t s_mtu = 23;
static uint16_t s_batch_ms = CONFIG_AIGLASS_UP_BATCH_MS;
static bool s_z = true;
static uint32_t s_boot_id, s_seq;
static volatile uint32_t s_n_conn, s_n_disc, s_n_drop, s_n_dgram, s_n_retry, s_n_flush, s_b_raw, s_b_tx;
static volatile int s_last_disc_reason;
enum { UP_OFF = 0, UP_ADV, UP_IDLE, UP_ON };
static const char *const UP_NAME[] = {"off", "adv", "idle", "on"};
static volatile int s_up = UP_ON;     // 업링크 상태
static volatile bool s_win;           // UPMODE WIN
static volatile uint32_t s_gap_ms;    // WIN 에서 엿듣기를 멈춘 누적 ms
static volatile uint32_t s_tx_done;   // 알림 송신 완료(BLE_GAP_EVENT_NOTIFY_TX) 수

// 원문 2 × 4 KB + 대기열 16 KB (C5 는 RAM 여유가 C3 보다 크다)
#define STAGE_CAP 4096
#define STAGE_KICK (STAGE_CAP - 640)
#define Q_CAP 16384
#define DG_RAW_MAX DF_MAX_IN
#define DG_MAX (48 + DG_RAW_MAX)
static char s_stage[2][STAGE_CAP];
static size_t s_stage_n[2];
static uint16_t s_stage_lines[2];
static int s_cur;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static uint8_t s_q[Q_CAP];  // [A5 5A][len u16][데이터그램] 반복 (보낼 스트림 그대로)
static size_t s_q_n;
static TaskHandle_t s_flush_task;

static void advertise(void);

// ---- 줄 받기 (송신 잠금 안, 막히면 안 됨) ----
static void sink(const char *line)
{
    if (s_up != UP_ON || s_conn == BLE_HS_CONN_HANDLE_NONE || !s_sub) return;  // IDLE: 연결만 유지, 데이터 없음
    size_t n = strlen(line);
    bool kick = false;
    taskENTER_CRITICAL(&s_mux);
    size_t *len = &s_stage_n[s_cur];
    if (*len + n + 1 <= STAGE_CAP) {
        memcpy(&s_stage[s_cur][*len], line, n);
        s_stage[s_cur][*len + n] = '\n';
        *len += n + 1;
        s_stage_lines[s_cur]++;
        kick = *len >= STAGE_KICK;
    } else {
        s_n_drop++;
    }
    taskEXIT_CRITICAL(&s_mux);
    if (kick && s_flush_task) xTaskNotifyGive(s_flush_task);
}

// ---- 데이터그램 만들기 → 대기열 ----
static uint8_t s_dg[DG_MAX];

static size_t dg_header(uint8_t *h, uint8_t flags, uint16_t nlines, uint16_t raw_len)
{
    size_t oid_n = strnlen(g_ag.observer_id, 31);
    h[0] = 'A'; h[1] = 'G'; h[2] = 1; h[3] = flags;
    memcpy(h + 4, &s_boot_id, 4);
    memcpy(h + 8, &s_seq, 4);
    memcpy(h + 12, &nlines, 2);
    memcpy(h + 14, &raw_len, 2);
    h[16] = (uint8_t)oid_n;
    memcpy(h + 17, g_ag.observer_id, oid_n);
    return 17 + oid_n;
}

static void q_send(void);

static void q_put(const char *p, size_t len, uint16_t nlines)
{
    size_t hn = dg_header(s_dg, 0, nlines, (uint16_t)len);
    size_t body = s_z ? df_compress((const uint8_t *)p, len, s_dg + hn, DG_MAX - hn) : 0;
    if (body) s_dg[3] = 1;  // deflate
    else { memcpy(s_dg + hn, p, len); body = len; }  // 압축이 안 되면 원문
    size_t total = hn + body;
    s_seq++;
    if (s_q_n + 4 + total > Q_CAP) q_send();  // 대기열이 차면 먼저 보낸다
    if (s_q_n + 4 + total > Q_CAP) { s_n_drop += nlines; return; }
    uint16_t l = (uint16_t)total;
    s_q[s_q_n] = 0xA5; s_q[s_q_n + 1] = 0x5A;
    memcpy(s_q + s_q_n + 2, &l, 2);
    memcpy(s_q + s_q_n + 4, s_dg, total);
    s_q_n += 4 + total;
    s_n_dgram++;
    s_b_raw += len;
}

// 원문 버퍼(줄들)를 DG_RAW_MAX 이하 묶음으로 나눠 대기열로
static void stage_to_q(const char *buf, size_t n)
{
    size_t off = 0;
    while (off < n) {
        size_t end = off, last = off;
        uint16_t nl = 0;
        while (end < n) {
            const char *e = memchr(buf + end, '\n', n - end);
            size_t next = e ? (size_t)(e - buf) + 1 : n;
            if (next - off > DG_RAW_MAX && last > off) break;
            last = next; nl++; end = next;
        }
        if (last - off > DG_RAW_MAX) { s_n_drop++; off = last; continue; }  // 한 줄이 너무 김(없어야 함)
        q_put(buf + off, last - off, nl);
        off = last;
    }
}

// 대기열을 GATT 알림으로 보낸다. 알림 버퍼가 차면(ENOMEM) 잠깐 기다렸다 다시.
static void q_send(void)
{
    uint16_t conn = s_conn;
    size_t off = 0;
    uint64_t t0 = ag_now_ms();
    uint32_t done0 = s_tx_done, sent = 0;
    uint16_t itvl_ms = 0;
    struct ble_gap_conn_desc d;
    if (conn != BLE_HS_CONN_HANDLE_NONE && ble_gap_conn_find(conn, &d) == 0) itvl_ms = (uint16_t)(d.conn_itvl * 5 / 4);
    bool paused = s_win && s_q_n && conn != BLE_HS_CONN_HANDLE_NONE && s_sub && sniff_pause();
    while (off < s_q_n) {
        if (conn == BLE_HS_CONN_HANDLE_NONE || !s_sub) { break; }
        size_t chunk = s_mtu > 3 ? s_mtu - 3 : 20;
        if (chunk > 244) chunk = 244;
        if (chunk > s_q_n - off) chunk = s_q_n - off;
        int rc = -1;
        for (int tries = 0; tries < 200; tries++) {  // 최대 약 2 s
            struct os_mbuf *om = ble_hs_mbuf_from_flat(s_q + off, chunk);
            if (!om) { s_n_retry++; vTaskDelay(pdMS_TO_TICKS(10)); continue; }
            rc = ble_gatts_notify_custom(conn, s_data_handle, om);  // om 은 스택이 해제
            if (rc == 0) break;
            if (rc != BLE_HS_ENOMEM && rc != BLE_HS_EBUSY) break;
            s_n_retry++;
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        if (rc != 0) break;  // 끊김 등: 나머지는 버림(게이트웨이는 A5 5A 로 다시 동기)
        off += chunk;
        s_b_tx += chunk;
        sent++;
    }
    if (paused) {
        // 알림이 컨트롤러로 다 넘어갈 때까지(최대 1 s) 기다린 뒤 연결 간격 1회 + 5 ms 여유를 두고 다시 듣는다
        uint64_t lim = ag_now_ms() + 1000;
        while ((uint32_t)(s_tx_done - done0) < sent && ag_now_ms() < lim) vTaskDelay(pdMS_TO_TICKS(2));
        vTaskDelay(pdMS_TO_TICKS(itvl_ms + 5));
        sniff_resume();
    }
    uint64_t t1 = ag_now_ms();
    if (paused) s_gap_ms += (uint32_t)(t1 - t0);
    if (sent) {
        ag_emitf("{\"type\":\"upburst\",\"observer_id\":\"%s\",\"t_start_ms\":%llu,\"t_dev_ms\":%llu,\"dur_ms\":%lu,"
                 "\"bytes\":%u,\"chunks\":%lu,\"itvl_ms\":%u,\"paused\":%s}",
                 g_ag.observer_id, (unsigned long long)t0, (unsigned long long)t1, (unsigned long)(t1 - t0),
                 (unsigned)off, (unsigned long)sent, itvl_ms, paused ? "true" : "false");
    }
    if (off < s_q_n) {
        // 보내지 못한 데이터그램 수는 seq 공백으로 서버에 보인다. 줄 수는 알 수 없어 1 로 센다
        s_n_drop++;
    }
    s_q_n = 0;
    s_n_flush++;
}

static void flush_task(void *arg)
{
    TickType_t next = xTaskGetTickCount() + pdMS_TO_TICKS(s_batch_ms);
    for (;;) {
        TickType_t now = xTaskGetTickCount();
        TickType_t wait = (int32_t)(next - now) > 0 ? next - now : 0;
        ulTaskNotifyTake(pdTRUE, wait);
        taskENTER_CRITICAL(&s_mux);
        int b = s_cur;
        size_t n = s_stage_n[b];
        s_cur ^= 1;
        s_stage_n[s_cur] = 0;
        s_stage_lines[s_cur] = 0;
        taskEXIT_CRITICAL(&s_mux);
        if (n) stage_to_q(s_stage[b], n);
        if ((int32_t)(xTaskGetTickCount() - next) >= 0) {
            if (s_q_n) q_send();
            next = xTaskGetTickCount() + pdMS_TO_TICKS(s_batch_ms);
        }
    }
}

// ---- GATT ----
static int chr_access(uint16_t conn, uint16_t attr, struct ble_gatt_access_ctxt *ctxt, void *arg)
{
    if (ctxt->op == BLE_GATT_ACCESS_OP_WRITE_CHR) {  // CMD: 줄 단위 텍스트 명령
        char buf[200];
        uint16_t n = 0;
        if (ble_hs_mbuf_to_flat(ctxt->om, buf, sizeof buf - 1, &n) != 0) return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
        buf[n] = '\0';
        char *save = NULL;
        for (char *ln = strtok_r(buf, "\r\n", &save); ln; ln = strtok_r(NULL, "\r\n", &save)) {
            if (*ln) ag_handle_line(ln, true);
        }
        memset(buf, 0, sizeof buf);
        return 0;
    }
    if (ctxt->op == BLE_GATT_ACCESS_OP_READ_CHR) return 0;  // DATA 읽기: 빈 값
    return BLE_ATT_ERR_UNLIKELY;
}

static const struct ble_gatt_svc_def SVCS[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &SVC_UUID.u,
        .characteristics = (struct ble_gatt_chr_def[]){
            {.uuid = &DATA_UUID.u, .access_cb = chr_access, .flags = BLE_GATT_CHR_F_NOTIFY | BLE_GATT_CHR_F_READ,
             .val_handle = &s_data_handle},
            {.uuid = &CMD_UUID.u, .access_cb = chr_access, .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP},
            {0},
        },
    },
    {0},
};

static int gap_cb(struct ble_gap_event *ev, void *arg)
{
    switch (ev->type) {
    case BLE_GAP_EVENT_CONNECT:
        if (ev->connect.status == 0) {
            s_conn = ev->connect.conn_handle;
            s_n_conn++;
            if (s_up == UP_OFF || s_up == UP_ADV) ble_gap_terminate(s_conn, BLE_ERR_REM_USER_CONN_TERM);
        } else {
            advertise();
        }
        return 0;
    case BLE_GAP_EVENT_DISCONNECT:
        s_conn = BLE_HS_CONN_HANDLE_NONE;
        s_sub = false;
        s_mtu = 23;
        s_n_disc++;
        s_last_disc_reason = ev->disconnect.reason;
        advertise();
        return 0;
    case BLE_GAP_EVENT_SUBSCRIBE:
        if (ev->subscribe.attr_handle == s_data_handle) {
            s_sub = ev->subscribe.cur_notify;
            if (s_sub) {  // 게이트웨이·호스트가 펌웨어를 알게 hello 를 보낸다
                ag_emitf("{\"type\":\"hello\",\"fw\":\"%s\",\"observer_id\":\"%s\",\"modality\":\"wifi\",\"transport\":\"ble\","
                         "\"key_set\":%s}", CONFIG_AIGLASS_FW_NAME, g_ag.observer_id, g_ag.key_set ? "true" : "false");
            }
        }
        return 0;
    case BLE_GAP_EVENT_MTU:
        s_mtu = ev->mtu.value;
        return 0;
    case BLE_GAP_EVENT_NOTIFY_TX:
        if (!ev->notify_tx.indication) s_tx_done++;
        return 0;
    case BLE_GAP_EVENT_ADV_COMPLETE:
        advertise();
        return 0;
    default:
        return 0;
    }
}

static void advertise(void)
{
    if (s_conn != BLE_HS_CONN_HANDLE_NONE || s_up == UP_OFF) return;
    struct ble_hs_adv_fields f = {0};
    f.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    f.uuids128 = (ble_uuid128_t *)&SVC_UUID;
    f.num_uuids128 = 1;
    f.uuids128_is_complete = 1;
    if (ble_gap_adv_set_fields(&f) != 0) return;
    struct ble_gap_adv_params p = {.conn_mode = s_up == UP_ADV ? BLE_GAP_CONN_MODE_NON : BLE_GAP_CONN_MODE_UND,
                                   .disc_mode = BLE_GAP_DISC_MODE_GEN,
                                   .itvl_min = BLE_GAP_ADV_ITVL_MS(200), .itvl_max = BLE_GAP_ADV_ITVL_MS(250)};
    ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER, &p, gap_cb, NULL);
}

static void on_sync(void)
{
    ble_hs_util_ensure_addr(0);
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    advertise();
}

static void host_task(void *arg)
{
    nimble_port_run();
    nimble_port_freertos_deinit();
}

void ble_uplink_init(void)
{
    s_boot_id = esp_random();
    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = on_sync;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ble_svc_gap_device_name_set("AG");  // 짧은 공통 이름(보드 구분은 데이터그램의 observer_id)
    ESP_ERROR_CHECK(ble_gatts_count_cfg(SVCS));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(SVCS));
    ag_set_net_sink(sink);
    xTaskCreate(flush_task, "ag_upflush", 4096, NULL, 4, &s_flush_task);
    nimble_port_freertos_init(host_task);
}

// ---- 명령 (USB 전용, UPINFO 는 원격 허용) ----
bool ble_uplink_cmd(const char *cmd, const char *arg)
{
    bool ours = !strcmp(cmd, "UPBATCH") || !strcmp(cmd, "UPZ") || !strcmp(cmd, "UPINFO") || !strcmp(cmd, "UP") ||
                !strcmp(cmd, "UPMODE");
    if (!ours) return false;
    if (!strcmp(cmd, "UPINFO")) {
        int8_t rssi = 0;
        if (s_conn != BLE_HS_CONN_HANDLE_NONE) ble_gap_conn_rssi(s_conn, &rssi);
        ag_emitf("{\"type\":\"up\",\"transport\":\"ble\",\"up\":\"%s\",\"mode\":\"%s\",\"gap_ms\":%lu,\"conn\":%s,\"sub\":%s,\"mtu\":%u,\"rssi\":%d,\"batch_ms\":%u,\"z\":%s,"
                 "\"boot_id\":%lu,\"seq\":%lu,\"n_conn\":%lu,\"n_disc\":%lu,\"last_disc_reason\":%d,\"n_dgram\":%lu,"
                 "\"n_retry\":%lu,\"n_up_drop\":%lu,\"b_raw\":%lu,\"b_tx\":%lu}",
                 UP_NAME[s_up], s_win ? "win" : "auto", (unsigned long)s_gap_ms,
                 s_conn != BLE_HS_CONN_HANDLE_NONE ? "true" : "false", s_sub ? "true" : "false", s_mtu, rssi, s_batch_ms,
                 s_z ? "true" : "false", (unsigned long)s_boot_id, (unsigned long)s_seq, (unsigned long)s_n_conn,
                 (unsigned long)s_n_disc, s_last_disc_reason, (unsigned long)s_n_dgram, (unsigned long)s_n_retry,
                 (unsigned long)s_n_drop, (unsigned long)s_b_raw, (unsigned long)s_b_tx);
        return true;
    }
    if (ag_cmd_is_remote()) { ag_err(cmd, "USB only"); return true; }
    if (!strcmp(cmd, "UP")) {
        int u;
        if (!strcasecmp(arg, "OFF")) u = UP_OFF;
        else if (!strcasecmp(arg, "ADV")) u = UP_ADV;
        else if (!strcasecmp(arg, "IDLE")) u = UP_IDLE;
        else if (!strcasecmp(arg, "ON")) u = UP_ON;
        else { ag_err(cmd, "OFF, ADV, IDLE or ON"); return true; }
        s_up = u;
        ble_gap_adv_stop();
        if (s_conn != BLE_HS_CONN_HANDLE_NONE && (u == UP_OFF || u == UP_ADV))
            ble_gap_terminate(s_conn, BLE_ERR_REM_USER_CONN_TERM);  // 끊김 이벤트에서 새 상태로 광고(OFF 면 광고 안 함)
        else if (s_conn == BLE_HS_CONN_HANDLE_NONE)
            advertise();
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "UPMODE")) {
        if (!strcasecmp(arg, "AUTO")) s_win = false;
        else if (!strcasecmp(arg, "WIN")) s_win = true;
        else { ag_err(cmd, "AUTO or WIN"); return true; }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "UPBATCH")) {
        int ms = atoi(arg);
        if (ms < 100 || ms > 5000) { ag_err(cmd, "100..5000 ms"); return true; }
        s_batch_ms = (uint16_t)ms;
    } else {  // UPZ
        if (!strcasecmp(arg, "ON")) s_z = true;
        else if (!strcasecmp(arg, "OFF")) s_z = false;
        else { ag_err(cmd, "ON or OFF"); return true; }
    }
    ag_ack(cmd);
    return true;
}

void ble_uplink_status(char *buf, size_t n)
{
    snprintf(buf, n, ",\"up\":\"%s\",\"upm\":\"%s\",\"upwin\":%d,\"gap_ms\":%lu,\"n_dgram\":%lu,\"n_up_drop\":%lu,"
             "\"n_up_retry\":%lu,\"b_tx\":%lu",
             s_conn == BLE_HS_CONN_HANDLE_NONE ? "adv" : (s_sub ? "ble" : "conn"), UP_NAME[s_up], s_win ? 1 : 0,
             (unsigned long)s_gap_ms, (unsigned long)s_n_dgram, (unsigned long)s_n_drop, (unsigned long)s_n_retry,
             (unsigned long)s_b_tx);
}
