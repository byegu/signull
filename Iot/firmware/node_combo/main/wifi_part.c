// node_combo Wi-Fi 부분: node_wifi 0.3.0 main.c 에서 가져옴(관리 프레임 obs, TRAFFIC, DSUM). 바꾼 점:
// - 수신 on/off 는 main.c 의 슬롯 스케줄러가 wifi_listen() 으로 정한다(앱 TDM, docs/planning/sensor_node_comms.md §3).
// - CH 는 START 중에도 받는다: 다음 Wi-Fi 슬롯 시작 때 적용(G-24 제안: 스케줄러가 슬롯 경계에서 바꾸는 것은 허용).
// - DSUM 표 항목에 채널을 넣어 채널이 바뀐 창의 송신원을 섞지 않는다.
// - traffic 줄에 누적 Wi-Fi 수신 시간 wifi_listen_ms 를 넣는다(시분할 → 초당 값은 이 시간으로 나눠야 함).
// node_wifi 를 고치면 여기도 같이 고친다(firmware/README.md).
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "aiglass_common.h"
#include "parts.h"
#include "esp_event.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "soc/soc_caps.h"

#define FRAME_COPY_MAX 512  // IE 구성 해시용. 이보다 긴 프레임은 앞부분 IE 만 반영 (한계로 기록)

typedef struct {
    uint64_t t_ms;
    int8_t rssi;
    uint8_t channel;
    uint16_t len;
    uint8_t buf[FRAME_COPY_MAX];
} frame_rec_t;

static QueueHandle_t s_q;
static uint8_t s_channel = CONFIG_AIGLASS_DEFAULT_CHANNEL;
static volatile uint8_t s_ch_pending;      // 0 = 없음. START 중 CH → 다음 Wi-Fi 슬롯에서 적용
static volatile bool s_listen;             // promiscuous 켜짐
static volatile uint32_t s_slot_rx;        // 현재 슬롯에서 받은 프레임 수(관리+데이터+제어+MISC)
static volatile uint64_t s_listen_ms_total;
static bool s_drop_beacons;
static volatile uint32_t s_n_rx, s_n_nonmgmt, s_n_out, s_n_drop, s_n_filtered;

// TRAFFIC 집계 (주소·내용 없음). RSSI 구간: [0] >= -40, [1] -40..-55, [2] -55..-70, [3] < -70 dBm
static bool s_traffic;
static volatile uint32_t s_n_data, s_n_qos, s_n_nullfn, s_n_ctrl, s_n_dir[4], s_n_data_rssi[4];
// MISC: 드라이버가 디코드 못 한 MIMO 등(길이만, 내용 0 B). fmt: 데이터 프레임의 rx_ctrl.cur_bb_format 0..7
// (11B, 11G, HT, VHT, HE_SU, HE_MU, HE_ERSU, HE_TB — esp_wifi_he_types.h)
static volatile uint32_t s_n_misc, s_n_misc_rssi[4], s_n_fmt[8];
static volatile uint64_t s_data_bytes;

// DSUM: 송신원별 창 집계 (이중 버퍼, rx 콜백과 flush 태스크가 spinlock 으로 교대)
#define DSUM_MAX 16
typedef struct {
    uint8_t addr[6];
    uint8_t ch;
    uint16_t n, n_null, n_tods, n_fromds;
    uint32_t bytes;
    int32_t rssi_sum;
    int8_t rssi_max, rssi_min;
    uint8_t fmt_mask;  // bit = cur_bb_format
} dsum_ent_t;
static dsum_ent_t s_dt[2][DSUM_MAX];
static uint8_t s_dn[2];
static uint8_t s_dcur;
static portMUX_TYPE s_dmux = portMUX_INITIALIZER_UNLOCKED;
static bool s_dsum;
static uint16_t s_dwin_ms = 500;
static volatile uint32_t s_n_dtab_full, s_n_dsum_out;

static void dsum_add(const uint8_t *a2, uint8_t ch, int8_t rssi, int len, uint8_t st, uint8_t fc1, unsigned fmt)
{
    taskENTER_CRITICAL(&s_dmux);
    dsum_ent_t *t = s_dt[s_dcur];
    uint8_t *n = &s_dn[s_dcur];
    dsum_ent_t *e = NULL;
    for (int i = 0; i < *n; i++)
        if (t[i].ch == ch && !memcmp(t[i].addr, a2, 6)) { e = &t[i]; break; }
    if (!e && *n < DSUM_MAX) {
        e = &t[(*n)++];
        memset(e, 0, sizeof *e);
        memcpy(e->addr, a2, 6);
        e->ch = ch;
        e->rssi_max = -128;
        e->rssi_min = 127;
    }
    if (e) {
        if (e->n < UINT16_MAX) e->n++;
        if ((st & 0x4) && e->n_null < UINT16_MAX) e->n_null++;
        if ((fc1 & 0x1) && e->n_tods < UINT16_MAX) e->n_tods++;
        if ((fc1 & 0x2) && e->n_fromds < UINT16_MAX) e->n_fromds++;
        e->bytes += (uint32_t)len;
        e->rssi_sum += rssi;
        if (rssi > e->rssi_max) e->rssi_max = rssi;
        if (rssi < e->rssi_min) e->rssi_min = rssi;
        e->fmt_mask |= (uint8_t)(1u << (fmt & 0x7));
    } else {
        s_n_dtab_full++;
    }
    taskEXIT_CRITICAL(&s_dmux);
}

static void dsum_task(void *arg)
{
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(s_dwin_ms));
        taskENTER_CRITICAL(&s_dmux);
        uint8_t old = s_dcur;
        s_dcur ^= 1;
        s_dn[s_dcur] = 0;
        taskEXIT_CRITICAL(&s_dmux);
        uint8_t n = s_dn[old];
        uint64_t t = ag_now_ms();
        for (int i = 0; i < n; i++) {
            dsum_ent_t *e = &s_dt[old][i];
            char tok[AG_TOKEN_HEX_LEN + 1];
            bool ok = g_ag.started && s_dsum && ag_token(e->addr, tok);
            int randomized = (e->addr[0] & 0x02) ? 1 : 0;
            char oui[8] = "";
            if (!randomized && !(e->addr[0] & 0x01)) snprintf(oui, sizeof oui, "%02X%02X%02X", e->addr[0], e->addr[1], e->addr[2]);
            memset(e->addr, 0, 6);  // 원본 주소 폐기
            if (!ok) continue;
            int m10 = e->n ? (int)(e->rssi_sum * 10 / (int32_t)e->n) : 0;
            int am = m10 < 0 ? -m10 : m10;
            ag_emitf("{\"type\":\"dsum\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"win_ms\":%u,\"channel\":%u,"
                     "\"modality\":\"wifi\",\"device_token\":\"%s\",\"n\":%u,\"n_null\":%u,\"n_tods\":%u,\"n_fromds\":%u,"
                     "\"bytes\":%lu,\"rssi_mean\":%s%d.%d,\"rssi_max\":%d,\"rssi_min\":%d,\"fmt_mask\":%u,"
                     "\"wifi_oui\":\"%s\",\"wifi_mac_randomized\":%d}",
                     g_ag.observer_id, (unsigned long long)t, (unsigned)s_dwin_ms, e->ch, tok,
                     e->n, e->n_null, e->n_tods, e->n_fromds, (unsigned long)e->bytes,
                     m10 < 0 ? "-" : "", am / 10, am % 10, e->rssi_max, e->rssi_min, e->fmt_mask, oui, randomized);
            s_n_dsum_out++;
        }
    }
}

static int rssi_band(int8_t rssi) { return rssi >= -40 ? 0 : rssi >= -55 ? 1 : rssi >= -70 ? 2 : 3; }

static void count_nonmgmt(const uint8_t *fc, int8_t rssi, int len, unsigned fmt)
{
    uint8_t type = (fc[0] >> 2) & 0x3, st = (fc[0] >> 4) & 0xf;
    if (type == 1) { s_n_ctrl++; return; }
    if (type != 2) return;
    s_n_data++;
    s_data_bytes += (uint32_t)len;
    if (st & 0x8) s_n_qos++;                // QoS data 계열
    if (st & 0x4) s_n_nullfn++;             // Null / QoS Null (내용 없음, 전력 관리)
    s_n_dir[fc[1] & 0x3]++;                 // 0 IBSS·직접, 1 ToDS(→AP), 2 FromDS(AP→), 3 WDS/메시
    s_n_data_rssi[rssi_band(rssi)]++;
    s_n_fmt[fmt & 0x7]++;
}

static void rx_cb(void *buf, wifi_promiscuous_pkt_type_t type)
{
    if (!g_ag.started || !s_listen) return;
    s_slot_rx++;
    const wifi_promiscuous_pkt_t *p = (const wifi_promiscuous_pkt_t *)buf;
    if (type == WIFI_PKT_MISC) {  // TRAFFIC ON 일 때만 들어옴. 내용 없음
        s_n_misc++;
        s_n_misc_rssi[rssi_band((int8_t)p->rx_ctrl.rssi)]++;
        return;
    }
    int len = p->rx_ctrl.sig_len;
    if (len > 4) len -= 4;  // FCS 제외
    if (len < 24) return;
    // 드라이버의 type 표시는 신뢰하지 않고 Frame Control 로 직접 판정 (ESP32 포럼 보고, firmware/README.md)
    if (((p->payload[0] >> 2) & 0x3) != 0) {
        s_n_nonmgmt++;
        if (s_traffic) count_nonmgmt(p->payload, (int8_t)p->rx_ctrl.rssi, len, p->rx_ctrl.cur_bb_format);  // 앞 2바이트(FC)만 읽음
        if (s_dsum && ((p->payload[0] >> 2) & 0x3) == 2)  // 데이터 프레임: FC + Address 2(송신 주소)만 읽음
            dsum_add(&p->payload[10], p->rx_ctrl.channel ? (uint8_t)p->rx_ctrl.channel : s_channel, (int8_t)p->rx_ctrl.rssi, len, (p->payload[0] >> 4) & 0xf, p->payload[1],
                     p->rx_ctrl.cur_bb_format);
        return;
    }
    s_n_rx++;
    frame_rec_t r = {.t_ms = ag_now_ms(), .rssi = (int8_t)p->rx_ctrl.rssi, .channel = (uint8_t)p->rx_ctrl.channel};
    r.len = (uint16_t)(len > FRAME_COPY_MAX ? FRAME_COPY_MAX : len);
    memcpy(r.buf, p->payload, r.len);
    if (xQueueSend(s_q, &r, 0) != pdTRUE) s_n_drop++;
}

static const char *mgmt_name(uint8_t st)
{
    static const char *n[16] = {"assoc_req", "assoc_resp", "reassoc_req", "reassoc_resp", "probe_req",
                                "probe_resp", "timing_adv", "mgmt7", "beacon", "atim", "disassoc",
                                "auth", "deauth", "action", "action_noack", "mgmt15"};
    return n[st & 0xf];
}

// IE 시작 위치 (MAC 헤더 24바이트 + 고정 필드). IE 가 없는 종류는 -1.
static int ie_offset(uint8_t st)
{
    switch (st) {
    case 0: return 24 + 4;    // assoc_req: capability, listen interval
    case 1: case 3: return 24 + 6;  // (re)assoc_resp
    case 2: return 24 + 10;   // reassoc_req: + current AP
    case 4: return 24;        // probe_req
    case 5: case 8: return 24 + 12;  // probe_resp, beacon: timestamp, interval, capability
    default: return -1;
    }
}

// IE 번호 순서만 모아 해시: id, (id 255 → ext id), (id 221 → OUI 3바이트 + type). 값(SSID 등)은 넣지 않는다.
static void ie_signature(const frame_rec_t *r, int off, char out[17])
{
    uint8_t seq[160];
    size_t n = 0;
    int i = off;
    while (i + 2 <= r->len && n + 5 <= sizeof seq) {
        uint8_t id = r->buf[i], l = r->buf[i + 1];
        if (i + 2 + l > r->len) break;  // 잘린 IE
        seq[n++] = id;
        if (id == 255 && l >= 1) seq[n++] = r->buf[i + 2];
        if (id == 221 && l >= 4) { memcpy(&seq[n], &r->buf[i + 2], 4); n += 4; }
        i += 2 + l;
    }
    out[0] = '\0';
    if (n) ag_sha256_hex16(seq, n, out);
}

static void action_kind(const frame_rec_t *r, char *out, size_t n)
{
    if (r->len < 26) { snprintf(out, n, "action"); return; }
    uint8_t cat = r->buf[24], code = r->buf[25];
    if (cat == 4 && code == 9 && r->len >= 30) {
        // Public Action, Vendor Specific: OUI + OUI type (예: Wi-Fi Alliance 50-6F-9A, type 별 의미는 표준 원문 확인 필요)
        snprintf(out, n, "action:public:vendor:%02X%02X%02X:%02X", r->buf[26], r->buf[27], r->buf[28], r->buf[29]);
    } else if (cat == 127 && r->len >= 28) {
        snprintf(out, n, "action:vendor:%02X%02X%02X", r->buf[25], r->buf[26], r->buf[27]);
    } else {
        snprintf(out, n, "action:cat%u:code%u", cat, code);
    }
}

static void writer_task(void *arg)
{
    frame_rec_t r;
    for (;;) {
        if (xQueueReceive(s_q, &r, portMAX_DELAY) != pdTRUE) continue;
        uint8_t st = (r.buf[0] >> 4) & 0xf;
        if (s_drop_beacons && st == 8) { s_n_filtered++; memset(r.buf, 0, r.len); continue; }

        const uint8_t *a2 = &r.buf[10];  // 송신 주소(Address 2)
        char tok[AG_TOKEN_HEX_LEN + 1];
        if (!ag_token(a2, tok)) { s_n_drop++; memset(r.buf, 0, r.len); continue; }
        int randomized = (a2[0] & 0x02) ? 1 : 0;
        char oui[8] = "";
        if (!randomized && !(a2[0] & 0x01)) snprintf(oui, sizeof oui, "%02X%02X%02X", a2[0], a2[1], a2[2]);

        char kind[48];
        if (st == 13 || st == 14) action_kind(&r, kind, sizeof kind);
        else strlcpy(kind, mgmt_name(st), sizeof kind);

        char sig[17] = "";
        int off = ie_offset(st);
        if (off >= 0) ie_signature(&r, off, sig);

        memset(r.buf, 0, r.len);  // 프레임 내용은 여기서 폐기
        ag_emitf("{\"type\":\"obs\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"modality\":\"wifi\","
                 "\"device_token\":\"%s\",\"rssi_dbm\":%d,\"channel\":%u,\"wifi_frame_subtype\":\"%s\","
                 "\"wifi_oui\":\"%s\",\"wifi_mac_randomized\":%d,\"wifi_ie_signature\":\"%s\"}",
                 g_ag.observer_id, (unsigned long long)r.t_ms, tok, r.rssi,
                 r.channel ? r.channel : s_channel, kind, oui, randomized, sig);
        s_n_out++;
    }
}

// ---- 명령 ----
// CH <n>  (STOP 상태에서만), FILTER ALL | FILTER NOBEACON, TRAFFIC ON | TRAFFIC OFF,
// DSUM ON | DSUM OFF, DWIN <100..5000 ms>
bool wifi_cmd(const char *cmd, const char *arg)
{
    if (!strcmp(cmd, "DSUM") || !strcmp(cmd, "DWIN")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcmp(cmd, "DSUM")) {
            if (!strcasecmp(arg, "ON")) s_dsum = true;
            else if (!strcasecmp(arg, "OFF")) s_dsum = false;
            else { ag_err(cmd, "ON or OFF"); return true; }
        } else {
            int ms = atoi(arg);
            if (ms < 100 || ms > 5000) { ag_err(cmd, "100..5000"); return true; }
            s_dwin_ms = (uint16_t)ms;
        }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "TRAFFIC")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcasecmp(arg, "ON")) s_traffic = true;
        else if (!strcasecmp(arg, "OFF")) s_traffic = false;
        else { ag_err(cmd, "ON or OFF"); return true; }
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "CH")) {  // START 중이면 다음 Wi-Fi 슬롯 시작 때 적용
        int ch = atoi(arg);
        if (ch < 1 || ch > 177) { ag_err(cmd, "invalid channel"); return true; }
        if (g_ag.started) s_ch_pending = (uint8_t)ch;
        else s_channel = (uint8_t)ch;
        ag_ack(cmd);
        return true;
    }
    return false;
}

// FILTER ALL 은 main.c 가 BLE·Wi-Fi 양쪽에 나눠 준다. NOBEACON 은 Wi-Fi 만.
void wifi_filter(bool drop_beacons) { s_drop_beacons = drop_beacons; }

// START 때 한 번: 채널·필터 설정. 수신 켜기는 wifi_listen(true).
bool wifi_prepare(void)
{
    if (s_ch_pending) { s_channel = s_ch_pending; s_ch_pending = 0; }
    if (esp_wifi_set_channel(s_channel, WIFI_SECOND_CHAN_NONE) != ESP_OK) return false;
    wifi_promiscuous_filter_t flt = {.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT};
#if CONFIG_AIGLASS_ACCEPT_DATA_TYPE
    flt.filter_mask |= WIFI_PROMIS_FILTER_MASK_DATA;
#endif
    if (s_traffic) flt.filter_mask |= WIFI_PROMIS_FILTER_MASK_DATA | WIFI_PROMIS_FILTER_MASK_CTRL | WIFI_PROMIS_FILTER_MASK_MISC;
    if (s_dsum) flt.filter_mask |= WIFI_PROMIS_FILTER_MASK_DATA;
    taskENTER_CRITICAL(&s_dmux);
    s_dn[0] = s_dn[1] = 0;
    taskEXIT_CRITICAL(&s_dmux);
    if (esp_wifi_set_promiscuous_filter(&flt) != ESP_OK) return false;
    if (s_traffic) {
        wifi_promiscuous_filter_t cf = {.filter_mask = WIFI_PROMIS_CTRL_FILTER_MASK_ALL};
        if (esp_wifi_set_promiscuous_ctrl_filter(&cf) != ESP_OK) return false;
    }
    return true;
}

void wifi_apply_pending(void)
{
    uint8_t pc = s_ch_pending;
    if (!pc) return;
    s_ch_pending = 0;
    if (esp_wifi_set_channel(pc, WIFI_SECOND_CHAN_NONE) == ESP_OK) s_channel = pc;
    else ag_err("CH", "set channel failed");
}

// 슬롯 경계에서 호출. 켤 때 대기 중인 CH 를 적용한다. 반환: 켜기 성공 여부.
bool wifi_listen(bool on)
{
    if (on) {
        wifi_apply_pending();
        s_slot_rx = 0;
        if (esp_wifi_set_promiscuous(true) != ESP_OK) return false;
        s_listen = true;
        return true;
    }
    s_listen = false;
    esp_wifi_set_promiscuous(false);
    return true;
}

uint32_t wifi_take_slot_rx(void) { uint32_t n = s_slot_rx; s_slot_rx = 0; return n; }
uint8_t wifi_channel(void) { return s_channel; }
void wifi_add_listen_ms(uint32_t ms) { s_listen_ms_total += ms; }

void wifi_status(char *buf, size_t n)
{
    // hb 한 줄 512 B 를 BLE 와 나눠 쓰므로 짧게 (n_rx/n_out/n_drop 는 Wi-Fi 관리 프레임 기준, node_wifi 와 같은 이름)
    snprintf(buf, n, "\"channel\":%u,\"n_rx\":%lu,\"n_nonmgmt\":%lu,\"n_out\":%lu,\"n_drop\":%lu,\"q_free\":%u,"
             "\"traffic\":%s,\"dsum\":%s,\"dwin_ms\":%u,\"n_dsum_out\":%lu,\"n_dtab_full\":%lu,\"wifi_listen_ms\":%llu",
             s_channel, (unsigned long)s_n_rx, (unsigned long)s_n_nonmgmt,
             (unsigned long)s_n_out, (unsigned long)s_n_drop,
             (unsigned)uxQueueSpacesAvailable(s_q), s_traffic ? "true" : "false",
             s_dsum ? "true" : "false", (unsigned)s_dwin_ms, (unsigned long)s_n_dsum_out, (unsigned long)s_n_dtab_full,
             (unsigned long long)s_listen_ms_total);
    if (s_traffic) {
        // 별도 줄(hb 한 줄 512 B 한도 보호). 누적값 → 호스트가 줄 사이 차이로 초당 값을 만든다 (make live-traffic)
        ag_emitf("{\"type\":\"traffic\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"channel\":%u,"
                 "\"n_data\":%lu,\"n_qos\":%lu,\"n_nullfn\":%lu,\"n_ctrl\":%lu,\"data_bytes\":%llu,"
                 "\"n_dir\":[%lu,%lu,%lu,%lu],\"n_data_rssi\":[%lu,%lu,%lu,%lu],\"n_misc\":%lu,"
                 "\"n_misc_rssi\":[%lu,%lu,%lu,%lu],\"n_fmt\":[%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu],\"wifi_listen_ms\":%llu}",
                 g_ag.observer_id, (unsigned long long)ag_now_ms(), s_channel,
                 (unsigned long)s_n_data, (unsigned long)s_n_qos, (unsigned long)s_n_nullfn, (unsigned long)s_n_ctrl,
                 (unsigned long long)s_data_bytes,
                 (unsigned long)s_n_dir[0], (unsigned long)s_n_dir[1], (unsigned long)s_n_dir[2], (unsigned long)s_n_dir[3],
                 (unsigned long)s_n_data_rssi[0], (unsigned long)s_n_data_rssi[1], (unsigned long)s_n_data_rssi[2],
                 (unsigned long)s_n_data_rssi[3], (unsigned long)s_n_misc,
                 (unsigned long)s_n_misc_rssi[0], (unsigned long)s_n_misc_rssi[1], (unsigned long)s_n_misc_rssi[2],
                 (unsigned long)s_n_misc_rssi[3],
                 (unsigned long)s_n_fmt[0], (unsigned long)s_n_fmt[1], (unsigned long)s_n_fmt[2], (unsigned long)s_n_fmt[3],
                 (unsigned long)s_n_fmt[4], (unsigned long)s_n_fmt[5], (unsigned long)s_n_fmt[6], (unsigned long)s_n_fmt[7],
                 (unsigned long long)s_listen_ms_total);
    }
}

void wifi_init(void)
{
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_country_code(CONFIG_AIGLASS_COUNTRY_CODE, false));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_NULL));  // 연결·스캔 없음 → 송신 없음
    ESP_ERROR_CHECK(esp_wifi_start());
#if SOC_WIFI_SUPPORT_5G
    esp_wifi_set_band_mode(WIFI_BAND_MODE_AUTO);  // 2.4/5 GHz 채널 모두 허용 (동작 미확인)
#endif
    // 필터 마스크는 on_start 에서 설정 (ACCEPT_DATA_TYPE: 관리 프레임이 data 로 잘못 분류될 때 대비, TRAFFIC: 집계)
    ESP_ERROR_CHECK(esp_wifi_set_promiscuous_rx_cb(rx_cb));
    s_q = xQueueCreate(CONFIG_AIGLASS_WIFI_QUEUE_LEN, sizeof(frame_rec_t));
    xTaskCreate(writer_task, "ag_wwriter", 6144, NULL, 4, NULL);
    xTaskCreate(dsum_task, "ag_dsum", 4096, NULL, 4, NULL);
}

