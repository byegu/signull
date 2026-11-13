// node_wifi: ESP32-C5 고정 채널 Wi-Fi 관리 프레임 관측 (수신 전용).
// - 공유기에 연결하지 않는다(WIFI_MODE_NULL). 채널은 STOP 상태에서만 바꾼다(채널 변경 중 송신 보고 대비).
// - 관리 프레임(type 0)만 다룬다. 데이터·제어 프레임은 콜백에서 복사하지 않고 버린다.
// - 출력은 헤더 메타데이터뿐: 송신 주소 토큰, RSSI, 채널, 프레임 종류, 랜덤 주소 비트, (전역 주소면) OUI,
//   IE 구성 해시(IE 번호 순서만, 값은 제외 → SSID 원문은 해시에도 들어가지 않음).
// - TRAFFIC ON (0.2.0): 데이터·제어 프레임도 드라이버에서 받되 **집계만** 한다. 프레임을 복사하지 않고
//   주소도 읽지 않는다. Frame Control(종류·subtype·ToDS/FromDS)과 RSSI·길이만 보고 hb 카운터를 올린다.
//   → "이 채널에 지금 데이터 통신이 있는가, 얼마나 가까운(센 RSSI) 송신이 있는가"만 알 수 있고 누가 보냈는지는 모른다.
// - DSUM ON (0.3.0, docs/decisions G-19): 데이터 프레임의 송신 주소(Address 2)별로 DWIN ms 창 동안 수·바이트·RSSI·방향·
//   PHY 형식만 모아 창마다 `dsum` 줄(주소는 HMAC 토큰)로 낸다. 프레임 본문은 읽지도 복사하지도 않는다(A2 6바이트와 FC 만).
//   원본 주소는 RAM 표에만 있고 출력 직전 토큰화 후 지운다. 거르지 않고 모든 송신원을 내보낸다 — 안경 구분은 호스트가
//   config live.watch.wifi_tokens 와 대조해 표시한다(운영 조건: 실험실·대상 교실에 연구자 기기 외 기기 없음).
#include "sdkconfig.h"
#if CONFIG_AIGLASS_BLE_UPLINK
#include "ble_uplink.h"
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "aiglass_common.h"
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

static void dsum_add(const uint8_t *a2, int8_t rssi, int len, uint8_t st, uint8_t fc1, unsigned fmt)
{
    taskENTER_CRITICAL(&s_dmux);
    dsum_ent_t *t = s_dt[s_dcur];
    uint8_t *n = &s_dn[s_dcur];
    dsum_ent_t *e = NULL;
    for (int i = 0; i < *n; i++)
        if (!memcmp(t[i].addr, a2, 6)) { e = &t[i]; break; }
    if (!e && *n < DSUM_MAX) {
        e = &t[(*n)++];
        memset(e, 0, sizeof *e);
        memcpy(e->addr, a2, 6);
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
                     g_ag.observer_id, (unsigned long long)t, (unsigned)s_dwin_ms, s_channel, tok,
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
    if (!g_ag.started) return;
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
            dsum_add(&p->payload[10], (int8_t)p->rx_ctrl.rssi, len, (p->payload[0] >> 4) & 0xf, p->payload[1],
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

        // 802.11 Sequence Control(머리 22–23 바이트)의 상위 12 비트 = 일련번호. 내용이 아니라 머리 정보.
        // 같은 송신원의 공백으로 놓친 프레임 수를 센다(EXP-017, docs/planning/c5_ble_uplink.md).
        unsigned wseq = (unsigned)((r.buf[22] | r.buf[23] << 8) >> 4);
        memset(r.buf, 0, r.len);  // 프레임 내용은 여기서 폐기
        ag_emitf("{\"type\":\"obs\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"modality\":\"wifi\","
                 "\"device_token\":\"%s\",\"rssi_dbm\":%d,\"channel\":%u,\"wifi_frame_subtype\":\"%s\","
                 "\"wifi_oui\":\"%s\",\"wifi_mac_randomized\":%d,\"wifi_ie_signature\":\"%s\",\"wifi_seq\":%u}",
                 g_ag.observer_id, (unsigned long long)r.t_ms, tok, r.rssi,
                 r.channel ? r.channel : s_channel, kind, oui, randomized, sig, wseq);
        s_n_out++;
    }
}

// ---- 명령 ----
// CH <n>  (STOP 상태에서만), FILTER ALL | FILTER NOBEACON, TRAFFIC ON | TRAFFIC OFF,
// DSUM ON | DSUM OFF, DWIN <100..5000 ms>
static bool on_cmd(const char *cmd, const char *arg)
{
#if CONFIG_AIGLASS_BLE_UPLINK
    if (ble_uplink_cmd(cmd, arg)) return true;
#endif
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
    if (!strcmp(cmd, "CH")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        int ch = atoi(arg);
        if (ch < 1 || ch > 177) { ag_err(cmd, "invalid channel"); return true; }
        s_channel = (uint8_t)ch;
        ag_ack(cmd);
        return true;
    }
    if (!strcmp(cmd, "FILTER")) {
        if (g_ag.started) { ag_err(cmd, "stop first"); return true; }
        if (!strcasecmp(arg, "ALL")) s_drop_beacons = false;
        else if (!strcasecmp(arg, "NOBEACON")) s_drop_beacons = true;
        else { ag_err(cmd, "ALL or NOBEACON"); return true; }
        ag_ack(cmd);
        return true;
    }
    return false;
}

static bool needs_key(void) { return true; }

static bool on_start(void)
{
    // 채널 설정 후 수신 시작. 5 GHz 채널 수신 동작은 미확인 → 실패하면 err 로 보고.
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
    return esp_wifi_set_promiscuous(true) == ESP_OK;
}

static void on_stop(void) { esp_wifi_set_promiscuous(false); }

#if CONFIG_AIGLASS_BLE_UPLINK
// BLE 업링크 WIN 모드: 묶음을 보내는 동안 엿듣기를 잠깐 멈춘다(ble_uplink.c). 멈춘 시간은 upburst 줄·hb gap_ms 로 기록.
static volatile bool s_paused;
bool sniff_pause(void)
{
    if (!g_ag.started || s_paused) return false;
    if (esp_wifi_set_promiscuous(false) != ESP_OK) return false;
    s_paused = true;
    return true;
}
void sniff_resume(void)
{
    if (!s_paused) return;
    s_paused = false;
    if (g_ag.started) esp_wifi_set_promiscuous(true);  // 필터는 on_start 에서 설정한 그대로
}
#endif

static void status_json(char *buf, size_t n)
{
    snprintf(buf, n, "\"channel\":%u,\"filter\":\"%s\",\"n_rx\":%lu,\"n_nonmgmt\":%lu,\"n_out\":%lu,\"n_drop\":%lu,\"n_filtered\":%lu,\"q_free\":%u,\"traffic\":%s,"
             "\"dsum\":%s,\"dwin_ms\":%u,\"n_dsum_out\":%lu,\"n_dtab_full\":%lu",
             s_channel, s_drop_beacons ? "nobeacon" : "all", (unsigned long)s_n_rx, (unsigned long)s_n_nonmgmt,
             (unsigned long)s_n_out, (unsigned long)s_n_drop, (unsigned long)s_n_filtered,
             (unsigned)uxQueueSpacesAvailable(s_q), s_traffic ? "true" : "false",
             s_dsum ? "true" : "false", (unsigned)s_dwin_ms, (unsigned long)s_n_dsum_out, (unsigned long)s_n_dtab_full);
#if CONFIG_AIGLASS_BLE_UPLINK
    size_t u = strlen(buf);
    if (u < n) ble_uplink_status(buf + u, n - u);
#endif
    if (s_traffic) {
        // 별도 줄(hb 한 줄 512 B 한도 보호). 누적값 → 호스트가 줄 사이 차이로 초당 값을 만든다 (make live-traffic)
        ag_emitf("{\"type\":\"traffic\",\"observer_id\":\"%s\",\"t_dev_ms\":%llu,\"channel\":%u,"
                 "\"n_data\":%lu,\"n_qos\":%lu,\"n_nullfn\":%lu,\"n_ctrl\":%lu,\"data_bytes\":%llu,"
                 "\"n_dir\":[%lu,%lu,%lu,%lu],\"n_data_rssi\":[%lu,%lu,%lu,%lu],\"n_misc\":%lu,"
                 "\"n_misc_rssi\":[%lu,%lu,%lu,%lu],\"n_fmt\":[%lu,%lu,%lu,%lu,%lu,%lu,%lu,%lu]}",
                 g_ag.observer_id, (unsigned long long)ag_now_ms(), s_channel,
                 (unsigned long)s_n_data, (unsigned long)s_n_qos, (unsigned long)s_n_nullfn, (unsigned long)s_n_ctrl,
                 (unsigned long long)s_data_bytes,
                 (unsigned long)s_n_dir[0], (unsigned long)s_n_dir[1], (unsigned long)s_n_dir[2], (unsigned long)s_n_dir[3],
                 (unsigned long)s_n_data_rssi[0], (unsigned long)s_n_data_rssi[1], (unsigned long)s_n_data_rssi[2],
                 (unsigned long)s_n_data_rssi[3], (unsigned long)s_n_misc,
                 (unsigned long)s_n_misc_rssi[0], (unsigned long)s_n_misc_rssi[1], (unsigned long)s_n_misc_rssi[2],
                 (unsigned long)s_n_misc_rssi[3],
                 (unsigned long)s_n_fmt[0], (unsigned long)s_n_fmt[1], (unsigned long)s_n_fmt[2], (unsigned long)s_n_fmt[3],
                 (unsigned long)s_n_fmt[4], (unsigned long)s_n_fmt[5], (unsigned long)s_n_fmt[6], (unsigned long)s_n_fmt[7]);
    }
}

static const ag_hooks_t HOOKS = {
    .modality = "wifi",
    .on_cmd = on_cmd,
    .needs_key = needs_key,
    .on_start = on_start,
    .on_stop = on_stop,
    .status_json = status_json,
};

static void wifi_init_sniffer(void)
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
}

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    s_q = xQueueCreate(CONFIG_AIGLASS_QUEUE_LEN, sizeof(frame_rec_t));
    xTaskCreate(writer_task, "ag_writer", 6144, NULL, 4, NULL);
    xTaskCreate(dsum_task, "ag_dsum", 4096, NULL, 4, NULL);
    ag_init(CONFIG_AIGLASS_OBSERVER_ID, &HOOKS);
    wifi_init_sniffer();
#if CONFIG_AIGLASS_BLE_UPLINK
    ble_uplink_init();  // Wi-Fi 엿듣기 + BLE 업링크(G-29). Wi-Fi 로는 송신하지 않는다
#endif
}
